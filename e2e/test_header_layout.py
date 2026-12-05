"""Desktop header keeps the Journal masthead and links together, search on the right."""
import pytest
from playwright.sync_api import expect


@pytest.mark.parametrize("width", [1280, 1440, 1920])
def test_desktop_header_uses_available_width_without_overlap(app, width):
    page = app.open()
    page.set_viewport_size({"width": width, "height": 900})
    expect(page.locator(".topnav")).to_be_visible()
    bounds = page.locator(".topbar-inner").evaluate("""header => {
        const rect = header.getBoundingClientRect();
        return {
            width: rect.width,
            available: header.parentElement.getBoundingClientRect().width,
            brandLeft: header.querySelector('.brand').getBoundingClientRect().left,
            brandRight: header.querySelector('.brand').getBoundingClientRect().right,
            issueLeft: header.querySelector('.masthead-issue').getBoundingClientRect().left,
            issueRight: header.querySelector('.masthead-issue').getBoundingClientRect().right,
            navLeft: header.querySelector('.topnav').getBoundingClientRect().left,
            navRight: header.querySelector('.topnav').getBoundingClientRect().right,
            searchWidth: header.querySelector('.search').getBoundingClientRect().width,
            searchLeft: header.querySelector('.search').getBoundingClientRect().left,
            placeholderFits: (() => {
                const input = header.querySelector('#search');
                input.placeholder = 'Search reviews by game';
                return input.scrollWidth <= input.clientWidth + 1;
            })(),
            nav: [...header.querySelectorAll('.topnav .nav-item')]
                .map(e => e.getBoundingClientRect()).map(r => ({top: r.top, bottom: r.bottom})),
            children: [...header.children].map(e => e.getBoundingClientRect())
                .filter(r => r.width && r.height)
                .map(r => ({left: r.left, right: r.right, top: r.top, bottom: r.bottom})),
        };
    }""")
    assert bounds["width"] == bounds["available"]
    assert width - 24 <= bounds["width"] <= width
    assert bounds["brandLeft"] == 32
    assert 0 <= bounds["issueLeft"] - bounds["brandRight"] < 32
    assert 0 <= bounds["navLeft"] - bounds["issueRight"] < 80
    assert bounds["searchLeft"] - bounds["navRight"] > bounds["navLeft"] - bounds["issueRight"]
    assert bounds["placeholderFits"]
    assert bounds["searchWidth"] <= 320
    assert bounds["searchLeft"] + bounds["searchWidth"] / 2 > bounds["available"] / 2
    children = bounds["children"]
    assert all(0 <= child["left"] < child["right"] <= width for child in children)
    assert max(child["top"] for child in children) < min(child["bottom"] for child in children)
    assert all(left["right"] <= right["left"] for left, right in zip(children, children[1:]))
    assert max(item["top"] for item in bounds["nav"]) < min(item["bottom"] for item in bounds["nav"])
