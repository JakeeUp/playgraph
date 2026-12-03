"""Account-only players track games without creating platform evidence."""
import pytest

from app.models import Game, GameStatus, LinkedAccount, Platform, PlaytimeSnapshot, Review
from tests.test_accounts import accounts  # noqa: F401


def sign_in(a):
    assert a.login().status_code == 204
    session = a.client.get("/auth/session").json()
    assert session["has_steam"] is False
    assert session["has_psn"] is False
    return session, {"Origin": "http://localhost:8000", "X-CSRF-Token": session["csrf_token"]}


@pytest.mark.parametrize("status", ["want_to_play", "playing", "completed", "paused", "dropped"])
def test_account_only_tracking_and_review_survive_sign_in(accounts, status):
    a = accounts
    a.db.add(Game(id=1, steam_appid=10, name="Tracked game"))
    a.db.commit()
    session, headers = sign_in(a)
    assert a.db.query(LinkedAccount).count() == 0
    response = a.client.put("/me/games/1/status", json={"status": status}, headers=headers)
    assert response.status_code == 200
    response = a.client.post("/games/1/reviews", headers=headers, json={
        "rating": 4, "body": "Played without a connected platform.",
        "verified_playtime_minutes": 999999, "verified_achievement_pct": 100,
        "verified_source": "steam", "author_badge": 5000, "user_id": 999,
    })
    assert response.status_code == 201
    review = response.json()
    assert review["user_id"] == session["user"]["id"]
    for key in ("verified_playtime_minutes", "verified_achievement_pct", "verified_source", "author_badge"):
        assert review[key] is None
    assert a.db.query(PlaytimeSnapshot).count() == 0
    assert a.client.get("/me/library").json() == []
    assert a.client.get("/me/genres").json() == []
    assert a.client.post("/auth/logout", headers=headers).status_code == 204
    a.status["state"] = "active"
    assert a.login().status_code == 204
    statuses = a.client.get("/me/statuses").json()
    assert [(row["game"]["id"], row["status"]) for row in statuses] == [(1, status)]
    assert a.client.get("/me/games/1/review").json()["id"] == review["id"]


def test_link_and_provider_sync_do_not_rewrite_an_existing_manual_review(accounts):
    a = accounts
    a.db.add_all([Game(id=1, steam_appid=10, name="Before sync"),
                  Game(id=2, steam_appid=20, name="After sync")])
    a.db.commit()
    session, headers = sign_in(a)
    user_id = session["user"]["id"]
    assert a.client.put("/me/games/1/status", json={"status": "completed"}, headers=headers).status_code == 200
    manual = a.client.post("/games/1/reviews", json={"rating": 4}, headers=headers).json()
    # A verified link alone supplies no game hours.
    a.db.add(LinkedAccount(user_id=user_id, platform=Platform.steam, platform_user_id="synthetic-steam"))
    a.db.commit()
    assert a.client.get("/me/games/1/review").json()["verified_playtime_minutes"] is None
    a.db.add_all([PlaytimeSnapshot(user_id=user_id, game_id=game_id, playtime_minutes=120,
                                  achievements_unlocked=1, achievements_total=2)
                  for game_id in (1, 2)])
    a.db.commit()
    edited = a.client.patch(f"/reviews/{manual['id']}", json={"rating": 4.5}, headers=headers)
    assert edited.status_code == 200
    assert edited.json()["verified_playtime_minutes"] is None
    assert edited.json()["verified_source"] is None
    verified = a.client.post("/games/2/reviews", json={"rating": 5}, headers=headers)
    assert verified.status_code == 201
    assert verified.json()["verified_playtime_minutes"] == 120
    assert verified.json()["verified_source"] == "steam"
    assert a.db.query(GameStatus).filter_by(user_id=user_id, game_id=1).one().status == "completed"
    assert a.db.query(Review).count() == 2


def test_manual_status_and_review_are_isolated_between_accounts(accounts):
    a = accounts
    a.db.add(Game(id=1, steam_appid=10, name="Private tracking"))
    a.db.commit()
    _, headers = sign_in(a)
    assert a.client.put("/me/games/1/status", json={"status": "playing"}, headers=headers).status_code == 200
    assert a.client.post("/games/1/reviews", json={"rating": 3}, headers=headers).status_code == 201
    assert a.client.post("/auth/logout", headers=headers).status_code == 204
    a.status["state"] = "active"
    assert a.login("two").status_code == 204
    assert a.client.get("/me/statuses").json() == []
    assert a.client.get("/me/games/1/review").json() is None
