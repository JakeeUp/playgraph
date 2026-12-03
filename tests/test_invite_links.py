"""One-time beta invite links: a valid link lets exactly one new account in."""
import pytest

from app import invites
from app.config import settings
from app.models import AuthIdentity, LinkedAccount
from tests.test_accounts import accounts  # noqa: F401  (fixture)
from tests.test_beta_invites import steam_login
from tests.test_security import client, verification  # noqa: F401  (fixtures)

FRIEND = "76561198000000003"
SECOND = "76561198000000004"


@pytest.fixture
def beta(monkeypatch):
    monkeypatch.setattr(settings, "beta_invite_only", True)
    monkeypatch.setattr(settings, "beta_steam_ids", "")
    monkeypatch.setattr(settings, "beta_emails", "")


def test_genuine_link_parses_and_tampering_fails():
    token = invites.make_invite(days=3, now=1_000_000)
    expires, nonce = invites.parse_invite(token, now=1_000_000)
    assert expires == 1_000_000 + 3 * 86400 and nonce
    head, mid, sig = token.split(".")
    assert invites.parse_invite(f"{int(head) + 1}.{mid}.{sig}", now=1_000_000) is None
    assert invites.parse_invite(f"{head}.{mid}x.{sig}", now=1_000_000) is None
    assert invites.parse_invite(f"{head}.{mid}.{sig[:-1]}A", now=1_000_000) is None
    assert invites.parse_invite("not-a-token") is None
    assert invites.parse_invite(token, now=expires) is None  # expired


def test_days_are_bounded():
    with pytest.raises(ValueError):
        invites.make_invite(days=0)
    with pytest.raises(ValueError):
        invites.make_invite(days=invites.MAX_DAYS + 1)


def test_link_uses_the_canonical_origin(monkeypatch):
    monkeypatch.setattr(settings, "app_base_url", "https://playgraph.games")
    assert invites.link("abc") == "https://playgraph.games/auth/invite/abc"


def test_invite_link_lets_one_new_steam_user_join(client, verification, db, beta):
    opened = client.get(f"/auth/invite/{invites.make_invite()}", follow_redirects=False)
    assert opened.status_code == 303 and opened.headers["location"] == "/app?invite=1"
    assert invites.cookie_name() in opened.headers["set-cookie"]
    assert "httponly" in opened.headers["set-cookie"].lower()

    assert steam_login(client, FRIEND).status_code == 200
    assert db.query(LinkedAccount).filter_by(platform_user_id=FRIEND).count() == 1

    # The same browser cannot use the spent invite for a second new account.
    response = steam_login(client, SECOND)
    assert response.status_code == 403
    assert db.query(LinkedAccount).filter_by(platform_user_id=SECOND).count() == 0


def test_without_an_invite_sign_up_is_still_refused(client, verification, db, beta):
    assert steam_login(client, FRIEND).status_code == 403


def test_bad_link_sets_no_cookie(client, beta):
    opened = client.get("/auth/invite/123.forged.signature", follow_redirects=False)
    assert opened.status_code == 303 and opened.headers["location"] == "/app?invite=invalid"
    assert "set-cookie" not in opened.headers


def test_invite_link_works_for_playgraph_sign_in_once(accounts, beta):  # noqa: F811
    token = invites.make_invite()
    accounts.client.get(f"/auth/invite/{token}", follow_redirects=False)
    assert accounts.login("one").status_code == 204
    assert accounts.db.query(AuthIdentity).count() == 1
    # A fresh browser holding the same, now spent, invite cannot sign up again.
    accounts.client.cookies.clear()
    accounts.client.cookies.set(invites.cookie_name(), token)
    assert accounts.login("two").status_code == 403
    assert accounts.db.query(AuthIdentity).count() == 1


def test_cli_prints_links(capsys, monkeypatch):
    monkeypatch.setattr(settings, "app_base_url", "https://playgraph.games")
    invites.main(["create", "--days", "7", "--count", "2"])
    lines = capsys.readouterr().out.split()
    assert len(lines) == 2 and lines[0] != lines[1]
    assert all(line.startswith("https://playgraph.games/auth/invite/") for line in lines)
