"""Support request -> independent approval -> scoped private work through real Vue/API/PG."""
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect


def run_support_access_ui(support, approver, member, guest, base, fixtures, output: Path):
    origin=base.split('/community.html')[0]
    portal=base+'#/support/access'
    cases=fixtures['cases']
    recipient=support.context.request.get(origin+'/api/community/session').json()['member']
    def button(page,name):return page.get_by_role('button',name=name,exact=True)
    def row(page,case):return page.locator('.support-row[data-case-id="'+case+'"]')
    def tab(page,name):
        button(page,name).click()
        expect(button(page,'刷新队列')).to_be_enabled()
        button(page,'刷新队列').click()
        expect(button(page,'刷新队列')).to_be_enabled()
    def post(page,path,payload):
        return page.context.request.post(origin+'/api/community/'+path,data=payload,headers={'Origin':origin})

    support.goto(portal)
    expect(support.get_by_role('heading',name='支持授权',level=1,exact=True)).to_be_visible()
    expect(row(support,cases['read_files'])).to_be_visible()
    text=support.locator('body').inner_text()
    assert 'PRIVATE_WORK_CONTEXT' not in text and 'PRIVATE_UI_DISPUTE_CONTEXT' not in text
    member.goto(portal)
    expect(member.get_by_text('只有社区管理员可以使用支持授权管理。',exact=True)).to_be_visible()
    assert member.context.request.get(origin+'/api/community/support/disputes').status==403
    guest.goto(portal)
    expect(guest.get_by_text('只有社区管理员可以使用支持授权管理。',exact=True)).to_be_visible()
    assert guest.context.request.get(origin+'/api/community/support/disputes').status==401

    def request(case,scope='read',drop=False):
        tab(support,'待介入争议')
        row(support,case).get_by_role('button',name='申请介入',exact=True).click()
        support.get_by_label('希望申请的范围',exact=True).select_option(scope)
        support.get_by_label('申请原因',exact=True).fill('核对这次协作的交付与约定，仅限所申请范围。')
        dropped=[]
        def drop_once(route):
            if route.request.method!='POST' or dropped:return route.continue_()
            result=route.fetch();assert result.status==200
            dropped.append(result.json()['id']);route.abort('failed')
        if drop:support.route('**/api/community/support/access-requests',drop_once)
        support.once('dialog',lambda dialog:dialog.accept())
        button(support,'提交介入申请').click()
        if drop:
            expect(button(support,'重试确认上次操作')).to_be_visible()
            expect(support.get_by_label('申请原因',exact=True)).to_be_disabled()
            button(support,'重试确认上次操作').click()
            support.unroute('**/api/community/support/access-requests',drop_once)
        expect(support.locator('.support-editor')).to_have_count(0)
        tab(support,'待审批申请')
        own=row(support,case)
        expect(own).to_contain_text('等待独立审批')
        expect(own.get_by_role('button',name='核对并审批',exact=True)).to_have_count(0)
        request_id=own.get_attribute('data-record-id')
        if drop:assert request_id==dropped[0]
        return request_id

    def pick_approval(case):
        tab(approver,'待审批申请')
        row(approver,case).get_by_role('button',name='核对并审批',exact=True).click()
        expect(row(approver,case).locator('.support-recipient')).to_contain_text(recipient['display_name'])
        expect(row(approver,case).locator('.support-recipient')).to_contain_text(recipient['member_id'])
        expect(button(approver,'批准所选权限')).to_be_disabled()
        expect(approver.get_by_label('单独允许下载本协作附件',exact=True)).not_to_be_checked()
        expect(approver.get_by_label('额外允许处置争议（恢复或结束协作）',exact=True)).not_to_be_checked()
        approver.get_by_label('审批依据',exact=True).fill('已核对申请原因，按最小范围限时授权。')

    def approve(case,files=False,resolve=False,drop=False):
        pick_approval(case)
        approver.get_by_label('允许查看本协作的私有内容',exact=True).check()
        if files:approver.get_by_label('单独允许下载本协作附件',exact=True).check()
        if resolve:approver.get_by_label('额外允许处置争议（恢复或结束协作）',exact=True).check()
        dropped=[]
        def drop_once(route):
            if route.request.method!='POST' or dropped:return route.continue_()
            result=route.fetch();assert result.status==200
            dropped.append(result.json()['grant_id']);route.abort('failed')
        if drop:approver.route('**/api/community/support/access-requests/*/decisions',drop_once)
        def confirm(dialog):
            assert recipient['display_name'] in dialog.message and recipient['member_id'] in dialog.message
            dialog.accept()
        approver.once('dialog',confirm)
        button(approver,'批准所选权限').click()
        if drop:
            expect(button(approver,'重试确认上次操作')).to_be_visible()
            button(approver,'重试确认上次操作').click()
            approver.unroute('**/api/community/support/access-requests/*/decisions',drop_once)
        expect(approver.locator('.support-editor')).to_have_count(0)
        expect(row(approver,case)).to_have_count(0)

    request_id=request(cases['read_files'],drop=True)
    denial=post(support,'support/access-requests/'+request_id+'/decisions',{'request_id':str(uuid4()),'expected_version':3,'approve':True,'permission':'resolve_files','reason':'self approval must fail'})
    assert denial.status==403
    approver.goto(portal)
    approve(cases['read_files'],drop=True)
    tab(support,'我的有效授权')
    expect(row(support,cases['expired'])).to_have_count(0)
    assert support.context.request.get(origin+'/api/community/cases/'+cases['expired']).status==404
    expect(row(support,cases['read_files'])).to_contain_text('只读私有内容（无处置、无文件下载）')
    row(support,cases['read_files']).get_by_role('link',name='进入授权协作',exact=True).click()
    doc=support.locator('.file-list li').filter(has_text='scope.txt')
    expect(doc).to_be_visible();expect(doc.get_by_role('button',name='下载',exact=True)).to_be_disabled()
    expect(support.get_by_role('heading',name='本协作的授权处置',exact=True)).to_have_count(0)
    support.get_by_text('私有补充背景',exact=True).click()
    expect(support.get_by_text('PRIVATE_WORK_CONTEXT',exact=True)).to_be_visible()
    support.get_by_role('link',name='← 返回支持授权',exact=True).click()

    request(cases['read_files'],'files')
    approve(cases['read_files'],files=True)
    tab(support,'我的有效授权')
    row(support,cases['read_files']).filter(has_text='读取与附件下载（无处置）').get_by_role('link',name='进入授权协作',exact=True).click()
    doc=support.locator('.file-list li').filter(has_text='scope.txt')
    with support.expect_download() as downloaded:
        doc.get_by_role('button',name='下载',exact=True).click()
    assert downloaded.value.suggested_filename=='scope.txt'
    assert downloaded.value.path().read_bytes()==b'UI support scope fixture'
    expect(support.get_by_role('heading',name='本协作的授权处置',exact=True)).to_have_count(0)
    support.get_by_role('link',name='← 返回支持授权',exact=True).click()

    # A completed decision must not be overwritten by a still-open stale form.
    request_id=request(cases['reject_resolve'])
    pick_approval(cases['reject_resolve'])
    done=post(approver,'support/access-requests/'+request_id+'/decisions',{'request_id':str(uuid4()),'expected_version':3,'approve':False,'permission':'read','reason':'competing rejection fixture'})
    assert done.status==200
    approver.once('dialog',lambda dialog:dialog.accept())
    button(approver,'拒绝申请').click()
    expect(approver.locator('.error')).to_contain_text('先刷新列表并重新选择记录')
    expect(approver.get_by_label('审批依据',exact=True)).to_have_value('已核对申请原因，按最小范围限时授权。')
    approver.once('dialog',lambda dialog:dialog.accept());button(approver,'收起填写').click()
    request(cases['reject_resolve'])
    pick_approval(cases['reject_resolve'])
    approver.once('dialog',lambda dialog:dialog.accept());button(approver,'拒绝申请').click()
    expect(approver.locator('.support-editor')).to_have_count(0)
    tab(support,'我的有效授权');expect(row(support,cases['reject_resolve'])).to_have_count(0)
    request(cases['reject_resolve'],'resolve')
    approve(cases['reject_resolve'],resolve=True)
    tab(support,'我的有效授权')
    row(support,cases['reject_resolve']).get_by_role('link',name='进入授权协作',exact=True).click()
    expect(support.get_by_role('heading',name='本协作的授权处置',exact=True)).to_be_visible()
    expect(support.locator('.file-list li').filter(has_text='scope.txt').get_by_role('button',name='下载',exact=True)).to_be_disabled()
    support.get_by_label('处置依据',exact=True).fill('已核对双方约定，恢复协作并要求重新交付。')
    support.once('dialog',lambda dialog:dialog.accept());button(support,'确认并记录处置').click()
    expect(support.get_by_role('heading',name='本协作的授权处置',exact=True)).to_have_count(0)
    expect(support.get_by_role('status').filter(has_text='操作已确认，当前状态：协作中')).to_be_visible()
    assert support.context.request.get(origin+'/api/community/cases/'+cases['reject_resolve']).json()['item']['state']=='active'
    support.get_by_role('link',name='← 返回支持授权',exact=True).click()
    request(cases['read_files'],'resolve_files')
    approve(cases['read_files'],files=True,resolve=True)
    tab(support,'我的有效授权')
    expect(row(support,cases['read_files']).filter(has_text='读取、处置争议与附件下载')).to_have_count(1)
    for width in (1440,390):
        support.set_viewport_size({'width':width,'height':1050})
        assert support.evaluate('document.documentElement.scrollWidth<=innerWidth')
        support.screenshot(path=str(output/f'support-access-{width}.png'),full_page=True)
    support.set_viewport_size({'width':1440,'height':1050})
    tab(support,'待介入争议')
    row(support,cases['read_files']).get_by_role('button',name='申请介入',exact=True).click()
    support.get_by_label('申请原因',exact=True).fill('PRIVATE_SUPPORT_DRAFT_SHOULD_CLEAR')
    support.once('dialog',lambda dialog:dialog.dismiss())
    support.get_by_role('link',name='浏览技巧',exact=False).click()
    expect(support.get_by_label('申请原因',exact=True)).to_have_value('PRIVATE_SUPPORT_DRAFT_SHOULD_CLEAR')
    cookies=[cookie for cookie in member.context.cookies() if cookie['name']=='__Secure-community_session']
    assert len(cookies)==1
    support.context.add_cookies(cookies)
    support.once('dialog',lambda dialog:dialog.accept())
    with support.expect_response(lambda response:response.request.method=='POST' and response.url.endswith('/support/access-requests')) as changed:
        button(support,'提交介入申请').click()
    assert changed.value.status==409
    expect(support.get_by_text('只有社区管理员可以使用支持授权管理。',exact=True)).to_be_visible()
    expect(support.locator('.support-row')).to_have_count(0)
    expect(support.get_by_label('申请原因',exact=True)).to_have_count(0)
    assert 'PRIVATE_SUPPORT_DRAFT_SHOULD_CLEAR' not in support.locator('body').inner_text()
    return {'support_ui_request_approval_flow':True,'support_ui_recipient_identity_explicit':True,'support_ui_self_approval_hidden_and_403':True,
            'support_ui_request_and_decision_lost_response_once':True,'support_ui_read_no_download_or_resolution':True,
            'support_ui_files_independent_download':True,'support_ui_resolve_independent_no_download':True,
            'support_ui_combined_permissions_explicit':True,'support_ui_reject_and_stale_conflict_retains_draft':True,
            'support_ui_expired_grant_absent_and_case_404':True,'support_ui_private_context_not_in_queue':True,
            'support_ui_leave_cancel_retains_draft':True,'support_ui_identity_change_clears_private_draft':True,
            'support_ui_member_and_guest_denied':True,'support_ui_widths':[1440,390]}
