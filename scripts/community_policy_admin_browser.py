"""Actual compiled Vue/Edge policy management checks; business API responses are real."""
from uuid import uuid4

from playwright.sync_api import expect


def run_policy_admin_ui(reviewer, guest, base, output):
    reviewer.goto(base+'#/admin/content-policy')
    expect(reviewer.get_by_role('heading',name='关键词规则',exact=True,level=1)).to_be_visible()
    expect(reviewer.get_by_label('新版本号',exact=True)).not_to_have_value('')
    original = reviewer.get_by_label('新版本号',exact=True).input_value()
    version = original+'.ui'
    reviewer.get_by_label('新版本号',exact=True).fill(version)
    reviewer.get_by_role('button',name='添加规则',exact=True).click()
    rule = reviewer.locator('.policy-rule').last
    rule.get_by_label('规则标识',exact=True).fill('ui-marker')
    rule.get_by_label('处理方式',exact=True).select_option('block')
    rule.get_by_label('关键词（每行一个，最多16个）',exact=True).fill('UI_POLICY_MARKER')
    reviewer.get_by_label('本次修改原因',exact=True).fill('实际页面发布与丢响应重试验收')
    reviewer.get_by_label('测试文字',exact=True).fill('UI_POLICY_MARKER')
    reviewer.get_by_role('button',name='测试草稿规则',exact=True).click()
    expect(reviewer.locator('p[role=status] strong')).to_have_text('阻止发布')
    dropped = []

    def drop_once(route):
        if route.request.method != 'POST' or dropped:
            return route.continue_()
        response = route.fetch()
        assert response.status == 200
        dropped.append(response.json()['item']['revision'])
        route.abort('failed')
    reviewer.route('**/api/community/admin/content-policy',drop_once)
    reviewer.once('dialog',lambda dialog:dialog.accept())
    reviewer.get_by_role('button',name='确认并发布新版本',exact=True).click()
    expect(reviewer.get_by_role('button',name='重试本次发布',exact=True)).to_be_visible()
    expect(reviewer.get_by_label('新版本号',exact=True)).to_be_disabled()
    expect(reviewer.get_by_label('新版本号',exact=True)).to_have_value(version)
    reviewer.get_by_role('button',name='重试本次发布',exact=True).click()
    expect(reviewer.get_by_text('已确认上次发布结果，没有重复发布。当前生效版本已重新读取。',exact=True)).to_be_visible()
    reviewer.unroute('**/api/community/admin/content-policy',drop_once)
    expect(reviewer.locator('.policy-history li').filter(has_text=version)).to_have_count(1)
    response = reviewer.context.request.post(base.split('/community.html')[0]+'/api/community/questions',
        data={'request_id':str(uuid4()),'body':'UI_POLICY_MARKER'},headers={'Origin':base.split('/community.html')[0]})
    assert response.status == 422

    # An independent server publication makes the open editor stale.
    current = reviewer.context.request.get(base.split('/community.html')[0]+'/api/community/admin/content-policy').json()['item']
    payload = {'request_id':str(uuid4()),'expected_revision':current['revision'],
               'expected_digest':current['digest'],'policy':{**current['policy'],'version':version+'.other'},'reason':'concurrent editor fixture'}
    response = reviewer.context.request.post(base.split('/community.html')[0]+'/api/community/admin/content-policy',data=payload,
                                             headers={'Origin':base.split('/community.html')[0]})
    assert response.status == 200,response.text()
    reviewer.get_by_label('新版本号',exact=True).fill(version+'.draft')
    reviewer.get_by_label('本次修改原因',exact=True).fill('保留冲突草稿')
    reviewer.once('dialog',lambda dialog:dialog.accept())
    reviewer.get_by_role('button',name='确认并发布新版本',exact=True).click()
    expect(reviewer.locator('.error')).to_be_visible()
    expect(reviewer.get_by_label('新版本号',exact=True)).to_have_value(version+'.draft')
    reviewer.once('dialog',lambda dialog:dialog.accept())
    reviewer.get_by_role('button',name='重新读取当前版本',exact=True).click()
    expect(reviewer.get_by_label('新版本号',exact=True)).to_have_value(version+'.other')
    for width in (1440,390):
        reviewer.set_viewport_size({'width':width,'height':1050})
        reviewer.screenshot(path=str(output/f'policy-admin-{width}.png'),full_page=True)
        assert reviewer.evaluate('document.documentElement.scrollWidth<=innerWidth'),f'policy overflow {width}'
    reviewer.set_viewport_size({'width':1440,'height':1050})
    reviewer.locator('.policy-history li').last.get_by_role('button',name='查看版本',exact=True).click()
    reviewer.get_by_role('button',name='用此版本起草（不发布）',exact=True).click()
    expect(reviewer.get_by_text('已载入草稿，尚未发布；请检查并使用新的版本号。',exact=True)).to_be_visible()
    reviewer.once('dialog',lambda dialog:dialog.dismiss())
    reviewer.get_by_role('link',name='浏览技巧',exact=False).click()
    expect(reviewer.get_by_role('heading',name='关键词规则',exact=True,level=1)).to_be_visible()
    reviewer.get_by_role('button',name='退出',exact=True).click()
    expect(reviewer.locator('.policy-history')).to_have_count(0)
    expect(reviewer.get_by_label('新版本号',exact=True)).to_have_count(0)
    guest.goto(base+'#/admin/content-policy')
    expect(guest.get_by_text('只有社区管理员可以读取、测试或发布规则。',exact=True)).to_be_visible()
    return {'policy_ui_edit_preview_publish':True,'policy_ui_lost_response_replays_once':True,
            'policy_ui_stale_conflict_preserves_draft':True,'policy_ui_history_drafts_not_publishes':True,
            'policy_ui_leave_cancel_retains_draft':True,'policy_ui_logout_clears_private_state':True,
            'policy_ui_guest_denied':True,'policy_ui_widths':[1440,390]}
