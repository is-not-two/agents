"""Real API/PostgreSQL policy administration checks in the disposable native probe."""
import copy
import hashlib
import secrets
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg2


def run_policy_admin_cases(client, tokens, moderator_token, admin, transaction, policy_path):
    """Switch only the disposable probe to managed rules; never touch running config."""
    prefix = '/api/community/'
    endpoint = prefix + 'admin/content-policy'
    with client(tokens[1]) as member, client(moderator_token) as moderator, client(None) as guest:
        assert guest.get(endpoint).status_code == 401
        assert member.get(endpoint).status_code == 403
        current = moderator.get(endpoint)
        assert current.status_code == 200, current.text
        first = current.json()['item']
        assert first['source'] == 'file' and first['revision'] == 0
        value = copy.deepcopy(first['policy'])
        value['version'] += '.managed'
        value['rules'].append({'id':'managed-marker','action':'block','mode':'phrase','terms':['POLICY_ADMIN_ONLY_MARKER']})
        command = {'request_id':str(uuid4()),'expected_revision':0,'expected_digest':first['digest'],
                   'policy':value,'reason':'controlled managed-policy publication'}
        assert member.post(endpoint,json=command).status_code == 403
        assert moderator.post(endpoint,json=command,headers={'Origin':'https://wrong.test'}).status_code == 403
        invalid = {**command,'policy':{**value,'rules':[{'id':'invalid','action':'allow','mode':'phrase','terms':['x']}]}}
        assert moderator.post(endpoint,json=invalid).status_code == 422
        preview = moderator.post(endpoint+'/preview',json={'policy':value,'sample':'POLICY_ADMIN_ONLY_MARKER'})
        assert preview.status_code == 200 and preview.json()['action'] == 'block', preview.text
        assert admin('SELECT count(*) FROM community.content_policy_versions')[0][0] == 0
        assert member.post(endpoint+'/preview',json={'policy':value,'sample':'x'}).status_code == 403
        same_version = {**command,'policy':{**value,'version':first['policy']['version']}}
        assert moderator.post(endpoint,json=same_version).status_code == 422
        assert moderator.post(endpoint,json={**command,'expected_digest':'0'*64}).status_code == 409
        assert admin('SELECT count(*) FROM community.content_policy_versions')[0][0] == 0
        published = moderator.post(endpoint,json=command)
        assert published.status_code == 200, published.text
        revision = published.json()['item']['revision']
        assert admin('SELECT count(*) FROM community.content_policy_versions')[0][0] == 2
        assert moderator.post(endpoint,json=command).json()['item']['replayed'] is True
        original_file = policy_path.read_bytes()
        try:
            policy_path.write_text('{',encoding='utf-8')
            assert moderator.post(endpoint,json=command).json()['item']['replayed'] is True
            assert moderator.get(endpoint).json()['item']['source'] == 'database'
        finally:
            policy_path.write_bytes(original_file)
        assert moderator.post(endpoint,json={**command,'reason':'changed'}).status_code == 409
        blocked = member.post(prefix+'questions',json={'request_id':str(uuid4()),'body':'POLICY_ADMIN_ONLY_MARKER'})
        assert blocked.status_code == 422, blocked.text
        visible = moderator.get(endpoint).json()['item']
        assert visible['revision'] == revision and visible['policy'] == value and visible['source'] == 'database'
        assert moderator.get(endpoint+'?revision=9999999').status_code == 404
        history = moderator.get(endpoint+'/history').json()['items']
        assert len(history) == 2 and history[-1]['version'] == first['policy']['version']
        archived = moderator.get(endpoint+'?revision='+str(history[-1]['revision'])).json()['item']
        assert archived['digest'] == first['digest'] and archived['policy'] == first['policy']

        # Real competing HTTP transactions; a stale administrator must not overwrite the winner.
        second_id,second_token = str(uuid4()),secrets.token_urlsafe(32)
        admin("INSERT INTO community.members(id,subject,display_name,role) VALUES(%s,%s,%s,'moderator')",
              (second_id,'probe-policy:'+second_id,'Independent policy reviewer'))
        admin("INSERT INTO community.sessions(token_digest,member_id,expires_at) VALUES(%s,%s,now()+interval '5 minutes')",
              (hashlib.sha256(second_token.encode()).digest(),second_id))
        def update_one(values):
            suffix,token = values
            data = {**command,'request_id':str(uuid4()),'expected_revision':revision,'expected_digest':visible['digest'],
                    'policy':{**value,'version':value['version']+suffix}}
            with client(token) as own:
                result = own.post(endpoint,json=data)
                assert result.status_code in (200,409), result.text
                return result.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(update_one, [('.race-a',moderator_token),('.race-b',second_token)]))
        assert sorted(outcomes) == [200,409], outcomes

        # Restore content by creating a new immutable revision, not by deleting history.
        current = moderator.get(endpoint).json()['item']
        restored = {**first['policy'],'version':first['policy']['version']+'.restored'}
        restore = {**command,'request_id':str(uuid4()),'expected_revision':current['revision'],
                   'expected_digest':current['digest'],'policy':restored,'reason':'restore baseline rules as new revision'}
        assert moderator.post(endpoint,json=restore).status_code == 200
        allowed = member.post(prefix+'questions',json={'request_id':str(uuid4()),'body':'POLICY_ADMIN_ONLY_MARKER'})
        assert allowed.status_code == 201, allowed.text
        current = moderator.get(endpoint).json()['item']
        reuse = {**restore,'request_id':str(uuid4()),'expected_revision':current['revision'],
                 'expected_digest':current['digest'],'policy':value}
        assert moderator.post(endpoint,json=reuse).status_code == 409
        assert moderator.post(endpoint,json=command).json()['item']['current_revision'] == current['revision']
        # More than one page: the omitted look-ahead item must appear on the next page.
        for i in range(19):
            current = moderator.get(endpoint).json()['item']
            data = {**restore,'request_id':str(uuid4()),'expected_revision':current['revision'],
                    'expected_digest':current['digest'],'policy':{**restored,'version':restored['version']+'.p'+str(i)}}
            response = moderator.post(endpoint,json=data)
            assert response.status_code == 200,response.text
        first_page = moderator.get(endpoint+'/history').json()
        second_page = moderator.get(endpoint+'/history?before='+str(first_page['next'])).json()
        actual = [item['revision'] for page in [first_page,second_page] for item in page['items']]
        expected = [row[0] for row in admin('SELECT revision FROM community.content_policy_versions ORDER BY revision DESC')]
        assert actual == expected,(actual,expected)
        try:
            with transaction() as cur:
                cur.execute('SELECT * FROM community.content_policy_versions')
        except (psycopg2.Error, RuntimeError) as exc:
            assert (getattr(exc,'pgcode',None) or getattr(exc.__cause__,'pgcode',None)) == '42501'
        else:
            raise AssertionError('raw policy history exposed to application role')
    return {'policy_admin_http_pg':'passed','file_import_exact_digest':True,'invalid_rules_no_write':True,
            'moderator_and_origin_only':True,'preview_does_not_publish':True,'publish_immediately_effective':True,
            'competing_publications_one_200_one_409':True,'same_request_replay_no_duplicate':True,
            'restore_is_new_version':True,'version_reuse_rejected':True,'raw_tables_denied':True,
            'committed_bootstrap_replay_without_file':True,'history_no_skipped_lookahead':True}
