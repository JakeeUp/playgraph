"""Audit catalog metadata and review quarantined games. Writes require --apply."""
import argparse
import asyncio
import json

from app.catalog_policy import VERSION, apply_policy, classify


def scan_batch(db, limit=500, *, apply=False):
    from app.models import Game
    rows = (db.query(Game).filter(Game.policy_version < VERSION)
            .order_by(Game.policy_version, Game.id).limit(limit).all())
    result = {"scanned": len(rows), "hidden": 0, "review": 0, "clear": 0, "allowed": 0}
    for game in rows:
        source = game.moderation_source or ("legacy_restriction" if game.excluded else None)
        status, _ = classify(game.name, game.summary, source)
        if game.moderation_override:
            status = "allowed" if game.moderation_override == "allow" else "hidden"
        result[status] += 1
        if apply:
            apply_policy(game)
    result["more"] = len(rows) == limit
    return result


def decide(db, game_id, decision, reason):
    from app.models import Game, utcnow
    from sqlalchemy.orm.attributes import flag_modified
    if decision not in {"allow", "hide", "reset"} or not reason.strip() or len(reason) > 1000 or "\x00" in reason:
        raise ValueError("Choose allow, hide or reset and provide a reason of 1 to 1000 characters")
    game = db.get(Game, game_id)
    if game is None:
        raise ValueError("Game not found")
    game.moderation_override = None if decision == "reset" else decision
    flag_modified(game, "moderation_override")
    game.moderation_note = reason.strip()
    game.moderation_reviewed_at = utcnow()
    apply_policy(game)
    return game


async def invalidate_discovery(store):
    from app.cache import CATALOG, PREFIX, REVIEWS
    from app.trending import TRENDING_KEY
    if store is not None:
        # Moderation cannot silently retain old public responses after a failed refresh.
        await store.incr(f"{PREFIX}:gen:{CATALOG}")
        await store.incr(f"{PREFIX}:gen:{REVIEWS}")
        await store.delete(TRENDING_KEY)


async def main():
    from sqlalchemy import func
    from app.config import settings
    from app.database import SessionLocal
    from app.models import CatalogRestrictionState, Game
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "scan", "queue", "decide"))
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--after", type=int, default=0)
    parser.add_argument("--game-id", type=int)
    parser.add_argument("--decision", choices=("allow", "hide", "reset"))
    parser.add_argument("--reason", default="")
    parser.add_argument("--status", choices=("review", "hidden", "allowed"), default="review")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.limit <= 5000 or args.after < 0:
        parser.error("limit must be 1 to 5000; after must be nonnegative")
    if args.command == "decide" and (not args.game_id or not args.decision or not args.reason.strip()):
        parser.error("decide requires --game-id, --decision and --reason")
    with SessionLocal() as db:
        if args.command == "status":
            provider = db.get(CatalogRestrictionState, 1)
            result = {"policy_version": VERSION, "unscanned": db.query(Game).filter(Game.policy_version < VERSION).count(),
                      "counts": dict(db.query(Game.moderation_status, func.count(Game.id)).group_by(Game.moderation_status)),
                      "provider_pass": {"phase": provider.phase, "after_id": provider.after_id} if provider else None}
        elif args.command == "queue":
            rows = (db.query(Game).filter(Game.moderation_status == args.status, Game.id > args.after)
                    .order_by(Game.id).limit(args.limit).all())
            result = {"items": [{"id": g.id, "name": g.name, "reason": g.moderation_reason,
                                  "summary": g.summary} for g in rows], "next_after": rows[-1].id if rows else None}
        elif args.command == "scan":
            result = scan_batch(db, args.limit, apply=args.apply)
        else:
            try:
                game = decide(db, args.game_id, args.decision, args.reason)
            except ValueError as error:
                parser.error(str(error))
            result = {"id": game.id, "status": game.moderation_status, "excluded": game.excluded}
        if args.command in {"scan", "decide"}:
            result["applied"] = args.apply
            if args.apply:
                db.commit()
                from redis.asyncio import Redis
                from redis.exceptions import RedisError
                try:
                    async with Redis.from_url(settings.redis_url.get_secret_value()) as store:
                        await invalidate_discovery(store)
                except (RedisError, OSError, ValueError):
                    raise SystemExit("Saved, but cache refresh failed. Restore Redis and repeat the command before reopening discovery.") from None
            else:
                db.rollback()
        print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    asyncio.run(main())
