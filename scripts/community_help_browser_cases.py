"""Actual Edge recruitment/selection/confirmation, called with live test sessions."""
from playwright.sync_api import expect


def run_help_ui(author,helper,reviewer,guest,login,output):
    """Only temporary fixtures; returned truth values require actual UI operations."""
    login(helper,"other_again")
    author.get_by_role("link",name="侠道帖",exact=True).click()
    author.get_by_role("link",name="发起免费协作",exact=True).click()
    title="请排查通知模板的长地址分页问题"
    private="PRIVATE_HELP_CONTEXT_UI_71829"
    author.get_by_label("需要什么帮助？",exact=True).fill(title)
    author.get_by_label("公开说明",exact=True).fill("已有两条脱敏记录和模板。地点很长时多出空白页，希望定位原因并提供修改步骤。")
    author.get_by_label("问题类别",exact=True).fill("文档处理")
    author.get_by_label("补充背景（私有，可选）",exact=True).fill(private)
    author.get_by_role("button",name="保存为草稿",exact=True).click()
    expect(author.get_by_role("heading",name=title,exact=True)).to_be_visible()
    request_url=author.url
    author.get_by_role("link",name="修改需求内容",exact=True).click()
    expect(author.get_by_label("补充背景（私有，可选）",exact=True)).to_have_value(private)
    author.get_by_label("公开说明",exact=True).fill("出售银行卡")
    author.get_by_role("button",name="保存需求修改",exact=True).click()
    expect(author.get_by_role("alert")).to_contain_text("不允许发布")
    expect(author.get_by_label("公开说明",exact=True)).to_have_value("出售银行卡")
    author.get_by_label("公开说明",exact=True).fill("已有两条脱敏记录和模板。请检查长地址、分页设置，并提供能复用的修改步骤。")
    author.get_by_role("button",name="保存需求修改",exact=True).click()
    expect(author.get_by_role("heading",name=title,exact=True)).to_be_visible()
    guest.goto(request_url)
    expect(guest.get_by_role("alert")).to_contain_text("不存在")
    author.get_by_label("我已确认公开说明不含隐私，并同意公开招募",exact=True).check()
    author.get_by_role("button",name="提交需求审核",exact=True).click()
    expect(author.get_by_text("需求已提交，审核通过后公开招募。目前仅你能查看。",exact=True)).to_be_visible()
    reviewer.get_by_role("link",name="侠道帖",exact=True).click()
    reviewer.get_by_role("link",name="需求复核",exact=True).click()
    row=reviewer.locator("form").filter(has=reviewer.get_by_role("heading",name=title,exact=True))
    expect(row).to_be_visible()
    expect(reviewer.locator("body")).not_to_contain_text(private)
    row.get_by_label("复核结果").select_option("true")
    row.get_by_label("复核理由").fill("已核对脱敏公开说明。")
    row.get_by_role("button",name="提交需求复核",exact=True).click()
    expect(reviewer.get_by_role("status").filter(has_text="操作已确认")).to_be_visible()
    guest.reload();expect(guest.get_by_role("heading",name=title,exact=True)).to_be_visible()
    expect(guest.locator("body")).not_to_contain_text(private)
    helper.goto(request_url)
    expect(helper.locator("body")).not_to_contain_text(private)
    helper.get_by_label("你会怎样帮助？",exact=True).fill("先核对段落分页选项，再逐条预览合并结果。")
    helper.get_by_label("需要哪些条件、预计怎样安排？",exact=True).fill("需要两条脱敏记录；提供操作指导。")
    helper.get_by_role("button",name="申请提供帮助",exact=True).click()
    expect(helper.get_by_role("heading",name="我的申请",exact=True)).to_be_visible()
    author.get_by_role("button",name="刷新当前页面",exact=True).click()
    author.get_by_role("button",name="选择并填写约定",exact=True).click()
    author.get_by_label("交付内容",exact=True).fill("定位分页原因，并提供修改步骤。")
    author.get_by_label("怎样算完成",exact=True).fill("两条记录各一页，长地址无截断。")
    author.get_by_label("不包含哪些工作",exact=True).fill("不包含发送通知和真实名单处理。")
    author.get_by_label("我确认这份约定。帮助者确认同一份内容后才开始",exact=True).check()
    lost=[]
    def drop_selection(route):
        if route.request.method!="POST" or lost:return route.continue_()
        response=route.fetch();assert response.status==201
        lost.append(response.json()["id"]);route.abort("failed")
    author.route("**/api/community/help-requests/*/selection",drop_selection)
    author.get_by_role("button",name="确认约定并邀请选定帮助者",exact=True).click()
    expect(author.get_by_role("button",name="重试确认原操作",exact=True)).to_be_visible()
    expect(author.get_by_label("交付内容",exact=True)).to_be_disabled()
    author.get_by_role("button",name="重试确认原操作",exact=True).click()
    expect(author.get_by_role("heading",name="双方确认的约定",exact=True)).to_be_visible()
    assert lost[0] in author.url
    author.unroute("**/api/community/help-requests/*/selection",drop_selection)
    case_url=author.url
    expect(author.get_by_role("button",name="确认该约定并开始免费协作",exact=True)).to_have_count(0)
    helper.get_by_role("button",name="刷新当前页面",exact=True).click()
    helper.get_by_role("link",name="进入我的协作",exact=True).click()
    expect(helper.locator("body")).not_to_contain_text(private)
    reviewer.goto(case_url)
    expect(reviewer.get_by_role("alert")).to_contain_text("不存在")
    expect(reviewer.locator("body")).not_to_contain_text(private)
    helper.on("dialog",lambda dialog:dialog.accept())
    helper.get_by_role("button",name="确认该约定并开始免费协作",exact=True).click()
    expect(helper.get_by_text("私有补充背景",exact=True)).to_be_visible()
    helper.get_by_text("私有补充背景",exact=True).click()
    expect(helper.get_by_text(private,exact=True)).to_be_visible()
    expect(helper.locator("body")).to_contain_text(private)
    expect(helper.locator("body")).to_contain_text("已确认 2 / 2")
    for width in (1440,390):
        helper.set_viewport_size({"width":width,"height":1050})
        helper.screenshot(path=str(output/f"help-case-{width}.png"),full_page=True)
        assert helper.evaluate("document.documentElement.scrollWidth<=innerWidth"),f"help overflow {width}"
    from community_help_work_browser import run_work_ui
    work_result=run_work_ui(author,helper,output)
    helper.get_by_role("link",name="← 我的协作",exact=True).click()
    expect(helper.get_by_role("link",name=title,exact=True)).to_have_count(1)
    author.get_by_role("button",name="刷新协作",exact=True).click()
    expect(author.locator("body")).to_contain_text("已验收")
    return {"help_ui_draft_edit_block_retains_input":True,"help_ui_draft_publish_review_apply_select_confirm":True,"help_private_context_not_public_or_moderator":True,
            "help_selection_lost_response_same_case":True,"help_helper_confirm_before_private_context":True,
            "help_my_participation_scoped":True,"help_case_widths":[1440,390],**work_result}
