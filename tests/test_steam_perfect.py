"""The graded case on a profile: shown games whose newest Steam sync has every
achievement unlocked, while Steam is linked. Nothing else from the private
library is exposed."""
from datetime import timedelta

from app.models import Favorite, Game, GameStatus, LinkedAccount, Platform, PlaytimeSnapshot, User, utcnow
from tests.test_social import ALICE, BOB, api, store, who  # noqa: F401  (fixtures)


def snap(game_id, unlocked, total, source="steam", ago=0, user_id=ALICE):
    return PlaytimeSnapshot(user_id=user_id, game_id=game_id, source=source, playtime_minutes=600,
                            achievements_unlocked=unlocked, achievements_total=total,
                            captured_at=utcnow() - timedelta(hours=ago))


def setup(db, *snapshots, linked=True):
    db.add_all([Game(id=3, steam_appid=30, name="Glass Tower", genres="Puzzle"),
                Game(id=4, steam_appid=40, name="Hidden Gem", genres="Puzzle")])
    db.flush()
    db.add_all([Favorite(user_id=ALICE, game_id=1, position=1), Favorite(user_id=ALICE, game_id=2, position=2),
                GameStatus(user_id=ALICE, game_id=3, status="completed", updated_at=utcnow())])
    if linked:
        db.add(LinkedAccount(user_id=ALICE, platform=Platform.steam, platform_user_id="76561197960287930"))
    db.add_all(snapshots)
    db.commit()


def perfect(api, viewer=None):
    response = api.get(f"/users/{ALICE}", headers=who(api, viewer) if viewer else None)
    assert response.status_code == 200
    return response.json().get("steam_perfect")


def test_favorites_and_shelves_finished_on_steam_get_the_case(api, db):
    setup(db, snap(1, 44, 44), snap(2, 10, 44), snap(3, 20, 20))
    assert perfect(api) == [1, 3]
    assert perfect(api, BOB) == [1, 3]
    assert perfect(api, ALICE) == [1, 3]


def test_only_the_newest_steam_sync_counts(api, db):
    # 100% last month, then the game added achievements and the newest sync is short.
    setup(db, snap(1, 44, 44, ago=720), snap(1, 44, 50), snap(2, 10, 44, ago=24), snap(2, 44, 44))
    assert perfect(api) == [2]


def test_playstation_and_games_without_achievements_do_not_count(api, db):
    setup(db, snap(1, 52, 52, source="psn"), snap(2, 0, 0), snap(3, None, None))
    assert perfect(api) == []


def test_unlinking_steam_removes_the_case(api, db):
    setup(db, snap(1, 44, 44), linked=False)
    assert perfect(api) == []


def test_a_perfect_game_that_is_not_shown_stays_private(api, db):
    setup(db, snap(4, 30, 30), snap(1, 44, 44))
    assert perfect(api) == [1]


def test_another_players_snapshots_never_count(api, db):
    setup(db, snap(1, 44, 44, user_id=BOB))
    assert perfect(api) == []


def test_a_private_profile_shows_nothing_to_others(api, db):
    setup(db, snap(1, 44, 44))
    db.get(User, ALICE).profile_visibility = "private"
    db.commit()
    assert api.get(f"/users/{ALICE}").status_code == 404
    assert perfect(api, ALICE) == [1]
