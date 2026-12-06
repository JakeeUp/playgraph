"""Phones, fold cover screens, unfolded foldables, dual screens and phones held
sideways. The header keeps one row, nothing runs off the side, short landscape
screens keep their height for content and nothing useful sits under a hinge."""
import pytest

HEADER = """() => {
    const items = [...document.querySelectorAll('.topbar-inner > *')].filter(e => e.offsetWidth);
    const tops = new Set(items.map(e => Math.round(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2)));
    return {rows: Math.max(...tops) - Math.min(...tops) < 12 ? 1 : 2,
            fits: document.documentElement.scrollWidth <= innerWidth,
            sticky: getComputedStyle(document.querySelector('.topbar')).position};
}"""


@pytest.mark.parametrize("width,height", [(280, 653), (344, 882), (360, 780), (390, 844), (540, 720),
                                          (673, 841), (900, 800), (1040, 800), (1114, 705)])
def test_the_header_keeps_one_row_on_every_screen(app, width, height):
    page = app.open("#view=feed")
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(150)
    assert page.evaluate(HEADER) == {"rows": 1, "fits": True, "sticky": "sticky"}
    # Every control keeps its full size. Fold covers drop the header Sign out.
    assert page.locator("#accessibility-open").bounding_box()["width"] >= 40
    assert page.locator(".topbar .signout").is_visible() == (width > 352)


@pytest.mark.parametrize("width,height", [(844, 390), (882, 344), (667, 375)])
def test_sideways_phones_let_the_header_scroll_away(app, width, height):
    page = app.open("#view=library")
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(150)
    layout = page.evaluate(HEADER)
    assert layout == {"rows": 1, "fits": True, "sticky": "relative"}
    tabbar = page.locator(".tabbar")
    if width <= 860:
        assert tabbar.bounding_box()["height"] <= 46


def test_the_search_icon_opens_on_unfolded_foldables(app):
    page = app.open("#view=library")
    page.set_viewport_size({"width": 900, "height": 800})
    search = page.locator(".topbar .search")
    assert search.bounding_box()["width"] <= 46
    page.locator("#search").focus()
    page.wait_for_function("() => document.querySelector('.topbar .search').getBoundingClientRect().width > 600")
    page.keyboard.press("Escape")
    page.locator("#search").blur()
    page.wait_for_function("() => document.querySelector('.topbar .search').getBoundingClientRect().width < 46")


def test_dual_screens_keep_the_hinge_clear(app):
    page = app.open("#view=feed")
    hinge = {"width": 1114, "height": 705, "deviceScaleFactor": 1, "mobile": False,
             "displayFeature": {"orientation": "vertical", "offset": 540, "maskLength": 34}}
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setDeviceMetricsOverride", hinge)
    page.wait_for_function("() => matchMedia('(horizontal-viewport-segments:2)').matches")
    boxes = page.evaluate("""() => {
        const box = e => { const b = e.getBoundingClientRect(); return [b.left, b.right]; };
        return {main: box(document.querySelector('.feed-main')), rail: box(document.querySelector('.feed-rail')),
                header: [...document.querySelectorAll('.topbar-inner > *')].filter(e => e.offsetWidth).map(box)};
    }""")
    clear = lambda left, right: right <= 540 or left >= 574
    assert boxes["main"][1] <= 540 and boxes["rail"][0] >= 574
    assert all(clear(*box) for box in boxes["header"]), boxes["header"]
    page.evaluate("location.hash = '#view=library'")
    page.locator("#games .game-card button").first.click()
    dialog = page.locator("#game-dialog")
    dialog.wait_for(state="visible")
    page.wait_for_timeout(400)
    left, right = page.evaluate("(() => { const b = document.querySelector('#game-dialog').getBoundingClientRect(); return [b.left, b.right]; })()")
    assert left >= 574 and right <= 1114
    title = page.locator("#detail-title")
    assert title.bounding_box()["width"] > 300
