import pytest


@pytest.mark.parametrize("width", [320, 390, 1440])
def test_favorites_cases_layout_and_reduced_motion(app, width):
    page = app.open("#user=1")
    page.set_viewport_size({"width": width, "height": 900})
    page.wait_for_selector(".favorite-open")
    layout = page.evaluate("""() => {
        const row = document.querySelector('.favorite-row');
        const names = [...row.querySelectorAll('.favorite-name')];
        return {columns: getComputedStyle(row).gridTemplateColumns.split(' ').length,
            fits: document.documentElement.scrollWidth <= innerWidth,
            namesFit: names.every(n => n.scrollWidth <= n.clientWidth + 1)};
    }""")
    assert layout == {"columns": 2 if width < 641 else 4, "fits": True, "namesFit": True}
    case = page.locator('.favorite-open .cover').first
    assert case.evaluate("el => getComputedStyle(el).transformStyle") == "preserve-3d"
    assert case.evaluate("el => getComputedStyle(el, '::before').width") == "10px"
    assert case.evaluate("el => getComputedStyle(el, '::after').height") == "10px"
    assert page.locator('.favorite-open').first.evaluate(
        "el => getComputedStyle(el, '::after').content") == "none"
    page.emulate_media(reduced_motion="reduce")
    assert page.locator('.favorite-open .cover').first.evaluate(
        "el => getComputedStyle(el).transform") == "none"
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("document.documentElement.setAttribute('data-reduced-motion', '')")
    assert page.locator('.favorite-open .cover').first.evaluate(
        "el => getComputedStyle(el).transform") == "none"
    page.locator('.favorite-open').first.focus()
    assert page.locator('.favorite-open').first.evaluate(
        "el => getComputedStyle(el).outlineStyle") != "none"
