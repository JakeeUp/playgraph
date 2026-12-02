"""Record catalog quarantine, operator decisions and bounded audit progress."""
from alembic import op
import sqlalchemy as sa

revision = "0019_catalog_moderation"
down_revision = "0018_catalog_restrictions"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("games", sa.Column("moderation_status", sa.String(), nullable=False, server_default="unreviewed"))
    op.add_column("games", sa.Column("moderation_reason", sa.Text(), nullable=True))
    op.add_column("games", sa.Column("moderation_source", sa.String(), nullable=True))
    op.add_column("games", sa.Column("moderation_override", sa.String(), nullable=True))
    op.add_column("games", sa.Column("moderation_note", sa.Text(), nullable=True))
    op.add_column("games", sa.Column("moderation_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("games", sa.Column("policy_version", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_games_policy_audit", "games", ["policy_version", "id"])
    op.create_index("ix_games_moderation_queue", "games", ["moderation_status", "id"])
    op.execute("UPDATE games SET moderation_source = 'legacy_restriction' WHERE excluded = true")
    # Revisit provider labels with the expanded keyword policy, without touching import progress.
    op.execute("UPDATE catalog_restriction_state SET phase = 'theme', after_id = 0, completed_at = NULL")


def downgrade():
    op.drop_index("ix_games_moderation_queue", table_name="games")
    op.drop_index("ix_games_policy_audit", table_name="games")
    for name in ("policy_version", "moderation_reviewed_at", "moderation_note", "moderation_override",
                 "moderation_source", "moderation_reason", "moderation_status"):
        op.drop_column("games", name)
