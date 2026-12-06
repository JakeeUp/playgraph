"""The graded case: games finished to 100% on Steam stand in clear acrylic under
a gold label, on the library shelf, the favorites and the room shelves."""
import pytest
from playwright.sync_api import expect

PERFECT = ["METAL GEAR SOLID 3: Snake Eater - Master Collection Version", "METAL GEAR RISING: REVENGEANCE"]


def graded_names(page, scope):
    return page.locator(f"{scope} .graded").evaluate_all(
        "covers => covers.map(c => c.closest('button').querySelector('.game-name').textContent)")


@pytest.mark.parametrize("width", [1440, 390])
def test_the_library_grades_only_steam_games_at_100_percent(app, width):
    page = app.open("#view=library")
    page.set_viewport_size({"width": width, "height": 900})
    expect(page.locator("#games .graded")).to_have_count(2)
    assert sorted(graded_names(page, "#games")) == sorted(PERFECT)
    card = page.locator("#games .game-card").filter(has=page.locator(".graded")).first
    expect(card.get_by_role("button")).to_contain_text("Steam verified, 100% achievements")
    # The case replaces the small gold tag, and its label is not clipped.
    expect(card.locator(".cover-badge")).to_have_count(0)
    label = card.locator(".grade-label")
    expect(label).to_contain_text("100%")
    box, grid = label.bounding_box(), page.locator("#games").bounding_box()
    assert box["y"] >= grid["y"] and box["height"] >= 18
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # List rows keep small thumbnails without the label.
    page.get_by_role("button", name="List", exact=True).click()
    expect(page.locator("#games .grade-label").first).to_be_hidden()


def test_favorites_and_room_shelves_show_the_case(app):
    page = app.open("#view=library")
    card = page.locator("#games .game-card").filter(has_text=PERFECT[1]).first
    card.locator("button").first.click()
    page.locator("#game-status").select_option("completed")
    page.keyboard.press("Escape")
    page.evaluate("location.hash = '#user=1'")
    expect(page.locator(".favorite-row .graded")).to_have_count(1)
    favorite = page.locator(".favorite").filter(has=page.locator(".graded"))
    expect(favorite.locator(".favorite-name")).to_have_text(PERFECT[0])
    expect(favorite.get_by_role("button")).to_contain_text("Steam verified, 100% achievements")
    shelf = page.locator(".room-shelf").filter(has=page.get_by_role("heading", name="Completed"))
    expect(shelf.locator(".graded")).to_have_count(1)
    expect(shelf.get_by_role("button", name=PERFECT[1])).to_contain_text("Steam verified")


def test_the_foil_stays_still_with_reduced_motion(app):
    page = app.open("#view=library")
    page.emulate_media(reduced_motion="reduce")
    card = page.locator("#games .game-card").filter(has=page.locator(".graded")).first
    card.locator("button").first.hover()
    assert card.locator(".grade-label").evaluate("el => getComputedStyle(el).animationName") == "none"


@pytest.mark.parametrize("width", [548, 390, 1440])
def test_top_pick_label_clears_the_tilted_case(app, width):
    page = app.open("#user=1")
    page.set_viewport_size({"width": width, "height": 900})
    page.wait_for_selector(".favorite-open")
    # One plain favorite, the case that clipped the label: drop the others.
    page.evaluate("() => { document.querySelectorAll('.favorite').forEach((item, i) => { if (i) item.remove(); }); }")
    crown = page.locator(".crown").bounding_box()
    case = page.locator(".favorite-open .cover").first.bounding_box()
    assert crown["y"] + crown["height"] + 8 <= case["y"], (crown, case)
