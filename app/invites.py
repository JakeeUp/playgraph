"""One-time invite links for the private beta.

The owner makes a link on the server:

    python -m app.invites create --days 7

and sends it to a friend. Opening the link stores the invite in an HttpOnly
cookie and goes to /app. When that browser then creates a NEW account (Steam or
PlayGraph sign-in), the invite counts in place of the BETA_STEAM_IDS /
BETA_EMAILS lists, and is spent so it works for exactly one new account.

Links are signed with a key derived from JWT_SECRET, so they need no database
table. Spent invites are remembered in Redis until they expire. Existing users
never need an invite, and nothing here changes the invite lists themselves.
"""
import argparse
import base64
import html
import hashlib
import hmac
import re
import secrets
import time

from fastapi import Request

from app.config import settings
from app.security import redis_call, secure_cookies, state_key

MAX_DAYS = 30


def cookie_name() -> str:
    return "__Host-playgraph-invite" if secure_cookies() else "playgraph-invite"


def _key() -> bytes:
    return hashlib.sha256(b"playgraph-invite-v1|" + settings.jwt_secret.get_secret_value().encode()).digest()


def _sign(expires: int, nonce: str) -> str:
    mac = hmac.new(_key(), f"{expires}.{nonce}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def make_invite(days: int = 7, now: float | None = None) -> str:
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f"days must be between 1 and {MAX_DAYS}")
    expires = int((now if now is not None else time.time()) + days * 86400)
    nonce = secrets.token_urlsafe(16)
    return f"{expires}.{nonce}.{_sign(expires, nonce)}"


def parse_invite(token: str, now: float | None = None) -> tuple[int, str] | None:
    """(expires, nonce) for a genuine, unexpired invite; None for anything else."""
    if not isinstance(token, str) or len(token) > 200:
        return None
    parts = token.split(".")
    if len(parts) != 3 or not parts[0].isdigit() or not parts[1]:
        return None
    expires, nonce, sig = int(parts[0]), parts[1], parts[2]
    if not hmac.compare_digest(sig, _sign(expires, nonce)):
        return None
    if expires <= (now if now is not None else time.time()):
        return None
    return expires, nonce


async def spend_invite(request: Request) -> bool:
    """True once for a valid invite cookie, then never again for that invite."""
    parsed = parse_invite(request.cookies.get(cookie_name(), ""))
    if parsed is None:
        return False
    expires, nonce = parsed
    ttl = max(60, expires - int(time.time()) + 60)
    return bool(await redis_call(request, "set", state_key("invite", nonce), "used", nx=True, ex=ttl))


TOKEN_SHAPE = re.compile(r"^[0-9]{1,12}\.[A-Za-z0-9_-]{1,64}\.[A-Za-z0-9_-]{1,64}$")


def token_from(text: str) -> str | None:
    """Accept a pasted invite link or bare token; return the token if it is well formed."""
    candidate = (text or "").strip().rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0]
    return candidate if TOKEN_SHAPE.match(candidate) else None


_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#0D1117">
  <meta name="color-scheme" content="dark">
  <meta name="robots" content="noindex">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="PlayGraph">
  <meta property="og:title" content="You're invited to PlayGraph">
  <meta property="og:description" content="Track games and share reviews. Steam is optional. Linked platforms can add verified playtime.">
  <meta property="og:url" content="https://playgraph.games/join">
  <meta property="og:image" content="https://playgraph.games/assets/social-preview.png">
  <meta property="og:image:type" content="image/png">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="PlayGraph. Your games. Your reviews. Track, review, and share what you play.">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="You're invited to PlayGraph">
  <meta name="twitter:description" content="Track games and share reviews. Steam is optional. Linked platforms can add verified playtime.">
  <meta name="twitter:image" content="https://playgraph.games/assets/social-preview.png">
  <meta name="twitter:image:alt" content="PlayGraph. Your games. Your reviews. Track, review, and share what you play.">
  <title>{title} | PlayGraph</title>
  <link rel="icon" href="/assets/mark.svg" type="image/svg+xml">
  <link rel="stylesheet" href="/assets/styles.css">
  <link rel="stylesheet" href="/assets/account.css">
</head>
<body>
  <header class="account-header">
    <div class="frame">
      <a class="brand" href="/app">PlayGraph</a>
      <a href="/app">Browse games</a>
    </div>
  </header>
  <main class="plain-page frame not-found">
    <div class="not-found-content">
{body}
    </div>
  </main>
</body>
</html>
"""

_PASTE_FORM = """      <form method="get" action="/auth/invite/redeem">
        <p><label for="invite-link">Paste your invite link</label></p>
        <p><input id="invite-link" name="link" type="url" inputmode="url" autocomplete="off"
             placeholder="https://playgraph.games/auth/invite/..." required></p>
        <p><button class="button primary" type="submit">Use invite</button></p>
      </form>"""

_IN_APP_TIP = """      <p>Opened this inside Discord, Instagram or another app? Copy the link into
        Safari or Chrome and sign in there.</p>"""


def page(title: str, body: str) -> str:
    return _PAGE.format(title=html.escape(title), body=body)


def invited_page() -> str:
    return page("You're invited", f"""      <p class="micro">Private beta</p>
      <h1 class="not-found-title">You're invited to PlayGraph</h1>
      <p>Your invite is saved in this browser. Sign in below to create your account.
        It works once, for one new account.</p>
      <p><a class="button primary" href="/auth/steam/login?ui=1">Sign in with Steam</a></p>
      <p><a class="button" href="/account">Sign in with Google or email</a></p>
{_IN_APP_TIP}""")


def join_page(note: str = "") -> str:
    lead = html.escape(note, quote=False) if note else "PlayGraph is in a private beta."
    return page("Join PlayGraph", f"""      <p class="micro">Private beta</p>
      <h1 class="not-found-title">Have an invite?</h1>
      <p>{lead} If someone sent you an invite link, paste it here, then sign in again
        on this browser.</p>
{_PASTE_FORM}""")


def invalid_page() -> str:
    return join_page("That invite link isn't valid or has expired. Ask for a new one, or paste a different link.")


def link(token: str) -> str:
    return f"{settings.app_base_url.rstrip('/')}/auth/invite/{token}"


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.invites")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="print one-time invite links")
    create.add_argument("--days", type=int, default=7, help=f"days until it expires (1 to {MAX_DAYS})")
    create.add_argument("--count", type=int, default=1, help="how many separate links (1 to 20)")
    args = parser.parse_args(argv)
    if not 1 <= args.count <= 20:
        parser.error("--count must be between 1 and 20")
    for _ in range(args.count):
        print(link(make_invite(args.days)))


if __name__ == "__main__":
    main()
