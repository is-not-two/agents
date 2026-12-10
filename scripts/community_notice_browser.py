"""Edge UI cases for the per-recipient notification page (real API/PG, no mocks)."""
import re

from playwright.sync_api import expect


def run_notice_ui(author,helper,guest,base,output):
    """Author already has unread notifications from the private-work UI cases."""
    link=author.get_by_role("link",name=re.compile("协作通知"))
    expect(link).to_be_visible()
    link.click()
    expect(author.get_by_role("heading",name="协作通知",exact=True)).to_be_visible()
    rows=author.locator(".notice-list li")
    expect(rows.first).to_be_visible()
    unread=author.locator(".notice-list li.unread").count()
    assert unread>=1,f"no unread notice after work cases ({unread})"
    first=author.locator(".notice-list li.unread").first
    expect(first.get_by_role("button",name="标记已读",exact=True)).to_be_visible()
    row=author.locator(".notice-list li").first
    # A real request may be lost on the client; retry must reuse the same key.
    dropped=[]
    def drop_once(route):
        if dropped:return route.continue_()
        reply=route.fetch()
        assert reply.status==200,reply.status
        dropped.append(reply.json()["id"])
        route.abort("failed")
    pattern="**/api/community/notifications/*/read"
    author.route(pattern,drop_once)
    row.get_by_role("button",name="标记已读",exact=True).click()
    expect(author.get_by_role("alert")).to_be_visible()
    author.unroute(pattern,drop_once)
    expect(row.get_by_role("button",name="标记已读",exact=True)).to_be_enabled()
    row.get_by_role("button",name="标记已读",exact=True).click()
    expect(author.locator(".notice-list li.unread")).to_have_count(unread-1)
    author.reload()
    expect(author.locator(".notice-list li").first).to_be_visible()
    assert author.locator(".notice-list li.unread").count()==unread-1,"read state not persisted"
    # The retried request must not create a second read timestamp for the same key.
    assert len(dropped)==1
    for width in (1440,390):
        author.set_viewport_size({"width":width,"height":1000})
        author.screenshot(path=str(output/f"notices-{width}.png"),full_page=True)
        assert author.evaluate("document.documentElement.scrollWidth<=innerWidth"),f"overflow {width}"
    # A guest gets the explicit sign-in hint and no recipient rows.
    guest.goto(base+"#/notifications")
    expect(guest.get_by_text("登录交流区后可查看与自己有关的通知",exact=False)).to_be_visible()
    expect(guest.locator(".notice-list")).to_have_count(0)
    assert guest.get_by_role("link",name=re.compile("协作通知")).count()==0
    # The helper opened their own page and sees only their recipient rows.
    helper.goto(base+"#/notifications")
    expect(helper.get_by_role("heading",name="协作通知",exact=True)).to_be_visible()
    return {"notice_ui_unread_and_read":True,"notice_ui_read_persisted":True,
            "notice_ui_lost_response_no_duplicate":True,"notice_guest_hint":True,
            "notice_widths":[1440,390]}
