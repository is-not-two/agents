from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import json

root=Path(__file__).resolve().parent
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1440,"height":1050})
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto((root/"index.html").as_uri())
    expect(page.get_by_role("heading",name="把卡住的问题，往前推一步。")).to_be_visible()
    page.screenshot(path=str(root/"community-desktop.png"),full_page=True)
    page.get_by_role("button",name="＋ 提个问题",exact=True).click()
    page.get_by_label("你的问题",exact=True).fill("我想检查长地址是否会被截断。")
    page.get_by_role("button",name="发送问题",exact=True).click()
    expect(page.get_by_role("heading",name="我想检查长地址是否会被截断。")).to_be_visible()
    page.goto((root/"index.html").as_uri()+"#bounties")
    page.get_by_role("link",name="请帮我排查批量通知里的分页错位，并教会我下次怎么改",exact=True).click()
    page.get_by_role("button",name="选择并确认范围").first.click()
    page.get_by_role("button",name="查看双方确认后的演示").click()
    page.locator("#toast").wait_for(state="hidden")
    expect(page.get_by_role("heading",name="这次，我们约定解决什么")).to_be_visible()
    page.screenshot(path=str(root/"collaboration-desktop.png"),full_page=True)
    page.set_viewport_size({"width":390,"height":900})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),"mobile overflow"
    page.screenshot(path=str(root/"collaboration-mobile.png"),full_page=True)
    page.on("dialog",lambda dialog:dialog.accept())
    page.get_by_role("button",name="核对完成，确认验收").click()
    expect(page.get_by_role("heading",name="把经验留给下一位用户？")).to_be_visible()
    assert not errors,errors
    browser.close()
print(json.dumps({"prototype":"passed","js_errors":errors,"mobile_overflow":False,"real_backend":False}))
