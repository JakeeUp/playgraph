"""Slow responses must show the selected page, not an empty shelf or a boot screen."""
import json

import pytest
from playwright.sync_api import expect


def hold_requests(tab, paths, fail_once=None):
    def delayed(route):
        response = route.fetch()
        route.fulfill(response=response, body=response.text() + """
          const loadingFetch = window.fetch;
          const heldPaths = new Set(PATHS);
          const waiting = new Map();
          window.loadingRequests = [];
          let failPath = FAIL_PATH;
          window.releaseLoading = path => {
            heldPaths.delete(path);
            for (const resolve of waiting.get(path) || []) resolve();
          };
          window.fetch = async (input, init) => {
            const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
            window.loadingRequests.push(path);
            if (heldPaths.has(path)) await new Promise(resolve => {
              if (!waiting.has(path)) waiting.set(path, []);
              waiting.get(path).push(resolve);
            });
            if (path === failPath) {
              failPath = null;
              return new Response(JSON.stringify({detail: 'Temporarily unavailable'}), {status: 503});
            }
            return loadingFetch(input, init);
          };
        """.replace("PATHS", json.dumps(paths)).replace("FAIL_PATH", json.dumps(fail_once)))

    tab.context.route("**/assets/demo-api.js", delayed)


def test_startup_checks_the_session_while_settings_are_still_loading(app):
    hold_requests(app, ["/auth/config"])
    page = app.page
    page.goto(app.site + "/index.html", wait_until="domcontentloaded")
    page.wait_for_function("loadingRequests.includes('/auth/config') && loadingRequests.includes('/auth/session')")
    expect(page.locator("#page-loading")).to_be_visible()
    page.evaluate("releaseLoading('/auth/config')")
    expect(page.locator("#games .game-card").first).to_be_visible()
    expect(page.locator("#page-loading")).to_be_hidden()


@pytest.mark.parametrize("fragment,path,region,label", [
    ("#view=library", "/me/library", "#games", "Loading your library"),
    ("#view=software", "/me/library", "#games", "Loading your library"),
    ("#view=stats", "/me/library", "#games", "Loading your playtime"),
    ("#view=feed", "/me/feed", "#feed-items", "Loading reviews"),
    ("#view=news", "/news", "#news-items", "Loading headlines"),
    ("#view=explore", "/explore", "#trend-games", "Loading trending games"),
    ("#view=notifications", "/me/notifications", "#notification-items", "Loading notifications"),
    ("#view=replay", "/me/replay", "#replay", "Loading your year"),
    ("#user=1", "/users/1", "#profile", "Loading profile"),
])
def test_each_page_exposes_its_own_loading_state(app, fragment, path, region, label):
    hold_requests(app, [path])
    page = app.open(fragment)
    root = page.locator(region)
    expect(root.get_by_role("status")).to_be_visible()
    expect(root.get_by_role("status")).to_contain_text(label)
    expect(page.locator("#welcome")).to_be_hidden()
    expect(page.locator("#games")).not_to_contain_text("No games yet")
    page.evaluate("path => releaseLoading(path)", path)
    expect(root.locator(".loading-state")).to_have_count(0)


@pytest.mark.parametrize("viewport", ["app", "phone"])
def test_leaving_and_returning_to_a_pending_library_keeps_its_loader(request, viewport):
    tab = request.getfixturevalue(viewport)
    hold_requests(tab, ["/me/library"])
    page = tab.open()
    expect(page.locator("#games").get_by_role("status")).to_contain_text("Loading your library")
    assert page.locator("#games > .loading-state").bounding_box()["width"] == pytest.approx(
        page.locator("#games").bounding_box()["width"], abs=1)
    page.locator("[data-view=feed]:visible").first.click()
    expect(page.locator("#feed-items .post").first).to_be_visible()
    page.locator("[data-view=library]:visible").first.click()
    expect(page.locator("#games").get_by_role("status")).to_contain_text("Loading your library")
    expect(page.locator("#games")).not_to_contain_text("No games yet")
    page.evaluate("releaseLoading('/me/library')")
    expect(page.locator("#games .game-card").first).to_be_visible()
    expect(page.locator("#games")).not_to_have_attribute("aria-busy", "true")


def test_a_direct_review_page_does_not_wait_for_the_library(app):
    hold_requests(app, ["/me/library"])
    page = app.open("#view=feed")
    expect(page.locator("#feed-items .post").first).to_be_visible()
    page.evaluate("releaseLoading('/me/library')")


def test_notification_failure_replaces_the_spinner_and_retry_recovers(app):
    hold_requests(app, [], fail_once="/me/notifications")
    page = app.open("#view=notifications")
    root = page.locator("#notification-items")
    expect(root.get_by_role("alert")).to_contain_text("Could not load notifications")
    expect(root.locator(".loading-state")).to_have_count(0)
    expect(root).not_to_have_attribute("aria-busy", "true")
    root.get_by_role("button", name="Try again").click()
    expect(root.locator(".notification-row").first).to_be_visible()
    expect(page.locator("#notifications-more")).to_be_enabled()


def test_a_game_waits_for_play_data_instead_of_claiming_it_is_missing(app):
    hold_requests(app, ["/me/library"])
    page = app.open("#view=feed")
    page.locator("#feed-items .post .post-media").first.click()
    dialog = page.locator("#game-dialog")
    expect(dialog.get_by_role("status")).to_contain_text("Loading your game data")
    expect(dialog).not_to_contain_text("Not in your Steam library")
    page.evaluate("releaseLoading('/me/library')")
    expect(dialog.locator("#detail-title")).to_be_visible()
    expect(dialog.locator(".loading-state")).to_have_count(0)


def test_pending_game_data_cannot_reopen_the_dialog_after_sign_out(app):
    hold_requests(app, ["/me/library"])
    page = app.open("#view=feed")
    page.locator("#feed-items .post .post-media").first.click()
    dialog = page.locator("#game-dialog")
    expect(dialog.get_by_role("status")).to_contain_text("Loading your game data")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.locator(".account-manage")).to_have_count(0)
    page.evaluate("releaseLoading('/me/library')")
    expect(dialog).to_be_hidden()
    expect(dialog.locator("#detail-title")).to_have_count(0)
    expect(page.locator("#games .game-meta").first).not_to_contain_text(" h")
