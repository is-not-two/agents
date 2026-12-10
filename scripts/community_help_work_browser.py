"""Real Edge text-delivery/revision/acceptance flow, no business response stubs."""
from playwright.sync_api import expect


def run_work_ui(author,helper,output):
    """Continue from a bilateral confirmed case; preserve other form drafts."""
    expect(helper.get_by_role("heading",name="提交本次交付",exact=True)).to_be_visible()
    message="已用两条脱敏样例核对，交付说明还需一起检查。"
    helper.get_by_label("给对方的消息",exact=True).fill(message)
    first_body="第1版：检查段落分页选项，分别预览两条脱敏记录。"
    helper.get_by_label("交付内容与核对说明",exact=True).fill(first_body)
    lost=[]
    def drop_delivery(route):
        if route.request.method!="POST" or lost:return route.continue_()
        response=route.fetch();assert response.status==201
        lost.append(response.json()["delivery_id"]);route.abort("failed")
    helper.route("**/api/community/cases/*/deliveries",drop_delivery)
    helper.get_by_role("button",name="提交新版本交付",exact=True).click()
    expect(helper.get_by_role("button",name="重试确认原操作",exact=True)).to_be_visible()
    expect(helper.get_by_label("交付内容与核对说明",exact=True)).to_have_value(first_body)
    expect(helper.get_by_label("交付内容与核对说明",exact=True)).to_be_disabled()
    helper.get_by_role("button",name="重试确认原操作",exact=True).click()
    expect(helper.get_by_role("heading",name="第 1 版交付",exact=True)).to_be_visible()
    expect(helper.get_by_label("给对方的消息",exact=True)).to_have_value(message)
    helper.unroute("**/api/community/cases/*/deliveries",drop_delivery)
    helper.get_by_role("button",name="发送协作消息",exact=True).click()
    expect(helper.locator(".message-row").filter(has_text=message)).to_have_count(1)
    expect(helper.get_by_label("给对方的消息",exact=True)).to_have_value("")
    author.get_by_role("button",name="刷新协作",exact=True).click()
    expect(author.locator(".message-row").filter(has_text=message)).to_have_count(1)
    author.get_by_label("我已按约定核对当前第 1 版，确认结果可用",exact=True).check()
    author.get_by_text("还需要约定内的修改",exact=True).click()
    author.get_by_label("哪里未达到约定？",exact=True).fill("长地址仍有截断，请补充换行和导出核对步骤。")
    author.get_by_label("本次修改没有扩大已确认的范围",exact=True).check()
    author.get_by_role("button",name="提交本版修改意见",exact=True).click()
    expect(author.locator(".case-heading")).to_contain_text("协作中")
    helper.get_by_role("button",name="刷新协作",exact=True).click()
    helper.get_by_label("交付内容与核对说明",exact=True).fill("第2版：补充长地址换行与导出预览步骤，两条记录各一页且无截断。")
    helper.get_by_role("button",name="提交新版本交付",exact=True).click()
    expect(helper.get_by_role("heading",name="第 2 版交付",exact=True)).to_be_visible()
    author.get_by_role("button",name="刷新协作",exact=True).click()
    expect(author.get_by_label("我已按约定核对当前第 2 版，确认结果可用",exact=True)).not_to_be_checked()
    author.get_by_label("我已按约定核对当前第 2 版，确认结果可用",exact=True).check()
    dropped=[]
    def drop_acceptance(route):
        if route.request.method!="POST" or dropped:return route.continue_()
        response=route.fetch();assert response.status==200
        dropped.append(response.json());route.abort("failed")
    author.route("**/api/community/cases/*/acceptance",drop_acceptance)
    author.get_by_role("button",name="确认验收当前交付",exact=True).click()
    expect(author.get_by_role("button",name="重试确认原操作",exact=True)).to_be_visible()
    author.get_by_role("button",name="重试确认原操作",exact=True).click()
    expect(author.get_by_role("status").filter(has_text="已验收第 2 版交付")).to_be_visible()
    assert len(dropped)==1
    author.unroute("**/api/community/cases/*/acceptance",drop_acceptance)
    author.get_by_text("查看历史交付（不覆盖旧版本）",exact=True).click()
    expect(author.locator(".delivery-row").filter(has_text=first_body)).to_be_visible()
    expect(author.get_by_role("button",name="发送协作消息",exact=True)).to_have_count(0)
    helper.get_by_role("button",name="刷新协作",exact=True).click()
    expect(helper.get_by_role("button",name="提交新版本交付",exact=True)).to_have_count(0)
    for width in (1440,390):
        author.set_viewport_size({"width":width,"height":1050})
        author.screenshot(path=str(output/f"help-work-accepted-{width}.png"),full_page=True)
        assert author.evaluate("document.documentElement.scrollWidth<=innerWidth"),f"work overflow {width}"
    return {"work_ui_message_delivery_revision_acceptance":True,"work_delivery_lost_response_same_snapshot":True,
            "work_acceptance_lost_response_replayed":True,"work_other_draft_preserved":True,
            "work_new_delivery_requires_new_verification":True,"work_terminal_read_only":True}
