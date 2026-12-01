"""Versioned discovery policy. A text match asks for review, not a verdict on intent."""
import re
import unicodedata

VERSION = 1
ADULT_KEYWORDS = frozenset({"digb", "eroge", "hentai", "porn", "pornography", "pornographic"})
PATTERNS = (
    ("sexual_violence", re.compile(r"\b(?:rape|rapist|raping|sexual[- ](?:assault|violence|exploitation)|child\s+sexual\s+abuse|non[- ]consensual\s+sex)\b")),
    ("hate_context", re.compile(r"\b(?:racism|racist|nazis?|nazism|neo[- ]nazi|white\s+supremac(?:y|ist)|white[- ]power|racial[- ]hatred|holocaust[- ]denial|ku\s+klux\s+klan)\b")),
    ("adult_context", re.compile(r"\b(?:hentai|eroge|porn|pornography|pornographic|sex\s+simulator|sexually\s+explicit)\b")),
)


def classify(name, summary, provider_reason=None):
    if provider_reason:
        if provider_reason.startswith("review:"):
            return "review", provider_reason.removeprefix("review:")
        return "hidden", provider_reason
    text = unicodedata.normalize("NFKC", f"{name or ''}\n{summary or ''}").casefold()
    if "violates our content policy" in unicodedata.normalize("NFKC", summary or "").casefold():
        return "hidden", "igdb_restricted_page"
    reasons = [reason for reason, pattern in PATTERNS if pattern.search(text)]
    return ("review", ",".join(reasons)) if reasons else ("clear", None)


def apply_policy(game):
    # Preserve old exclusions until an operator explicitly allows them.
    if game.excluded and not game.policy_version and not game.moderation_source:
        game.moderation_source = "legacy_restriction"
    status, reason = classify(game.name, game.summary, game.moderation_source)
    game.moderation_reason = reason
    if game.moderation_override == "allow":
        status = "allowed"
    elif game.moderation_override == "hide":
        status = "hidden"
    game.moderation_status = status
    game.excluded = status in {"hidden", "review"}
    game.policy_version = VERSION
