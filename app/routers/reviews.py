"""Reviews retain the verified play data available when they were written."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import insert, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.cache import REVIEWS, invalidate_from_route
from app.database import get_db
from app.deps import get_current_user, get_optional_user
from app.models import Bookmark, Comment, Game, Notification, PlaytimeSnapshot, Repost, Review, ReviewLike, SnapshotSource, User, utcnow
from app.notifications import notify
from app.routers.parameters import MAX_OFFSET, ResourceId
from app.schemas import CommentCreate, CommentOut, ReviewCreate, ReviewOut
from app.visibility import blocked_either_way, for_viewer, not_hidden

router = APIRouter(tags=["reviews"])


def _require_game(db: Session, game_id: int, *, public=True) -> None:
    game = db.get(Game, game_id)
    if game is None or (public and game.excluded):
        raise HTTPException(status_code=404, detail="Game not found")


def _already_reviewed(db: Session, user_id: int, game_id: int) -> bool:
    return db.query(Review.id).filter_by(user_id=user_id, game_id=game_id).first() is not None


# Which store's numbers a review is verified against, in order of preference.
VERIFICATION_SOURCES = (SnapshotSource.steam.value, SnapshotSource.psn.value)


def _verification_snapshot(db: Session, user_id: int, game_id: int) -> PlaytimeSnapshot | None:
    """The newest snapshot for this game from ONE source, never a blend.

    PlayStation games are separate Game rows from Steam ones, so a game
    normally has one source. If it ever has both, Steam wins: it always
    reports minutes, while PSN minutes can be hidden. The review stores which
    source it used, so trophies are never shown as Steam achievements.
    """
    for source in VERIFICATION_SOURCES:
        snapshot = (
            db.query(PlaytimeSnapshot)
            .filter_by(user_id=user_id, game_id=game_id, source=source)
            .order_by(PlaytimeSnapshot.captured_at.desc(), PlaytimeSnapshot.id.desc())
            .first()
        )
        if snapshot is not None:
            return snapshot
    return None


@router.get("/me/games/{game_id}/review", response_model=ReviewOut | None)
def own_review(
    game_id: ResourceId,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_game(db, game_id, public=False)
    return (
        db.query(Review).options(joinedload(Review.user))
        .filter_by(game_id=game_id, user_id=user.id).first()
    )


@router.post("/games/{game_id}/reviews", response_model=ReviewOut, status_code=201)
def create_review(
    game_id: ResourceId,
    review: ReviewCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _require_game(db, game_id)
    if _already_reviewed(db, user.id, game_id):
        raise HTTPException(status_code=409, detail="You've already reviewed this game")
    snapshot = _verification_snapshot(db, user.id, game_id)
    row = Review(user_id=user.id, game_id=game_id, **review.model_dump())
    # Missing snapshots stay unverified. Zero minutes is still a verified value;
    # NULL minutes (PlayStation play time hidden) stay unverified hours.
    if snapshot is not None:
        row.verified_playtime_minutes = snapshot.playtime_minutes
        if snapshot.achievements_total and snapshot.achievements_unlocked is not None:
            # For PlayStation these are summed trophy counts across grades.
            row.verified_achievement_pct = (
                100 * snapshot.achievements_unlocked / snapshot.achievements_total
            )
        if row.verified_playtime_minutes is not None or row.verified_achievement_pct is not None:
            row.verified_source = snapshot.source
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # The unique constraint also covers two requests arriving together.
        db.rollback()
        if _already_reviewed(db, user.id, game_id):
            raise HTTPException(status_code=409, detail="You've already reviewed this game")
        raise
    invalidate_from_route(request, REVIEWS)
    db.refresh(row)
    return row


@router.patch("/reviews/{review_id}", response_model=ReviewOut)
def edit_review(
    review_id: ResourceId,
    review: ReviewCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.query(Review).filter_by(id=review_id, user_id=user.id).with_for_update().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Review not found")
    # An edit cannot refresh or forge the original verified snapshot or posting date.
    row.rating = review.rating
    row.body = review.body
    db.commit()
    invalidate_from_route(request, REVIEWS)
    db.refresh(row)
    return row


@router.delete("/reviews/{review_id}", status_code=204)
def delete_review(
    review_id: ResourceId,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.query(Review).filter_by(id=review_id, user_id=user.id).with_for_update().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Review not found")
    try:
        db.query(Notification).filter_by(review_id=review_id).delete(synchronize_session=False)
        db.query(Comment).filter_by(review_id=review_id).delete(synchronize_session=False)
        db.query(ReviewLike).filter_by(review_id=review_id).delete(synchronize_session=False)
        db.query(Repost).filter_by(review_id=review_id).delete(synchronize_session=False)
        db.query(Bookmark).filter_by(review_id=review_id).delete(synchronize_session=False)
        db.query(Review).filter_by(id=review_id, user_id=user.id).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    invalidate_from_route(request, REVIEWS)
    return Response(status_code=204)


@router.get("/games/{game_id}/reviews", response_model=list[ReviewOut])
async def list_reviews(
    game_id: ResourceId,
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    def load(viewer_id):
        _require_game(db, game_id)
        query = db.query(Review).options(joinedload(Review.user)).filter_by(game_id=game_id)
        if viewer_id is not None:
            query = query.filter(not_hidden(Review.user_id, viewer_id))
        rows = (
            query
            .order_by(
                Review.verified_playtime_minutes.is_(None),
                Review.verified_playtime_minutes.desc(),
                Review.created_at.desc(),
                Review.id.desc(),
            )
            .offset(offset).limit(limit).all()
        )
        return [ReviewOut.model_validate(row) for row in rows]
    return await for_viewer(request, db, viewer, ("reviews", game_id, limit, offset), load)


@router.post("/reviews/{review_id}/comments", response_model=CommentOut, status_code=201)
def create_comment(
    review_id: ResourceId,
    comment: CommentCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    review = (db.query(Review.id, Review.user_id).join(Game, Game.id == Review.game_id)
              .filter(Review.id == review_id, Game.excluded.is_(False)).with_for_update().first())
    # A block either way makes the review look missing, so the reply is the
    # same 404 as a review that does not exist.
    if review is None or blocked_either_way(db, user.id, review.user_id):
        raise HTTPException(status_code=404, detail="Review not found")
    # The conditional insert also covers SQLite, where FOR UPDATE is a no-op:
    # if deletion won the write lock, a late comment cannot create an orphan.
    statement = insert(Comment).from_select(
        ["review_id", "user_id", "body", "created_at"],
        select(Review.id, literal(user.id), literal(comment.body), literal(utcnow()))
        .where(Review.id == review_id),
    ).returning(Comment.id)
    comment_id = db.execute(statement).scalar_one_or_none()
    if comment_id is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="Review not found")
    notify(db, review.user_id, user.id, "comment", review_id, comment_id)
    db.commit()
    invalidate_from_route(request, REVIEWS)
    return db.get(Comment, comment_id)


@router.get("/reviews/{review_id}/comments", response_model=list[CommentOut])
async def list_comments(
    review_id: ResourceId,
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    def load(viewer_id):
        review = db.get(Review, review_id)
        if review is None or review.game.excluded or (viewer_id is not None and blocked_either_way(db, viewer_id, review.user_id)):
            raise HTTPException(status_code=404, detail="Review not found")
        query = db.query(Comment).options(joinedload(Comment.user)).filter_by(review_id=review_id)
        if viewer_id is not None:
            query = query.filter(not_hidden(Comment.user_id, viewer_id))
        rows = (
            query
            .order_by(Comment.created_at, Comment.id)
            .offset(offset).limit(limit).all()
        )
        return [CommentOut.model_validate(row) for row in rows]
    return await for_viewer(request, db, viewer, ("comments", review_id, limit, offset), load)
