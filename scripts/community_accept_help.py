"""Logged-in Edge help chain on deployed 8771, reusing the same UI cases."""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0,str(Path(__file__).parent))
from community_help_browser_cases import run_help_ui

BASE="https://1.12.68.155:8771/static/vue/community.html"
OUT=Path("output/community-development/acceptance-8771");OUT.mkdir(parents=True,exist_ok=True)
TOKENS={k:os.environ["ACC_"+k.upper()] for k in ("author","helper","helper_again","moderator")}
TOKENS["other_again"]=TOKENS["helper_again"]
errors=[]
with sync_playwright() as p:
    browser=p.chromium.launch(channel="msedge",headless=True)
    contexts=[]
    def page():
        ctx=browser.new_context(ignore_https_errors=True,viewport={"width":1440,"height":1050})
        contexts.append(ctx);pg=ctx.new_page();pg.set_default_timeout(25000)
        pg.on("pageerror",lambda e:errors.append(str(e)))
        return pg
    def login(pg,kind):
        pg.goto(BASE+"#/questions",wait_until="networkidle")
        if pg.get_by_role("button",name="退出",exact=True).count():
            pg.get_by_role("button",name="退出",exact=True).click()
            expect(pg.get_by_text("用邀请登录",exact=True)).to_be_visible()
        pg.get_by_text("用邀请登录",exact=True).click()
        pg.get_by_label("一次性邀请凭据").fill(TOKENS[kind])
        pg.get_by_role("button",name="登录交流区",exact=True).click()
        expect(pg.get_by_role("button",name="退出",exact=True)).to_be_visible()
    author=page();login(author,"author");author.on("dialog",lambda dialog:dialog.accept())
    helper=page();login(helper,"helper")
    reviewer=page();login(reviewer,"moderator")
    guest=page()
    result=run_help_ui(author,helper,reviewer,guest,login,OUT)
    author.get_by_role("button",name="刷新协作",exact=True).click()
    expect(author.locator("body")).to_contain_text("已验收")
    # notices: both parties notified, read persists after reload
    author.get_by_role("link",name=__import__("re").compile("协作通知")).click()
    expect(author.get_by_role("heading",name="协作通知",exact=True)).to_be_visible()
    rows=author.locator(".notice-list li")
    expect(rows.first).to_be_visible()
    unread=author.locator(".notice-list li.unread").count();assert unread>=1,unread
    row=author.locator(".notice-list li").first
    row.get_by_role("button",name="标记已读",exact=True).click()
    expect(author.locator(".notice-list li.unread")).to_have_count(unread-1)
    author.reload();expect(rows.first).to_be_visible()
    assert author.locator(".notice-list li.unread").count()==unread-1
    for width in (1440,390):
        author.set_viewport_size({"width":width,"height":1000})
        author.screenshot(path=str(OUT/f"notices-{width}.png"),full_page=True)
        assert author.evaluate("document.documentElement.scrollWidth<=innerWidth"),f"overflow {width}"
    helper.goto(BASE+"#/notifications")
    expect(helper.get_by_role("heading",name="协作通知",exact=True)).to_be_visible()
    for ctx in contexts:ctx.close()
    browser.close()
print(json.dumps({"help_chain_logged_in":"passed","notice_unread_and_read":True,"notice_read_persisted":True,
  "js_errors":errors,**{k:True for k in result}},ensure_ascii=False))
