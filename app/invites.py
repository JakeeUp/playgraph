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
import hashlib
import hmac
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
