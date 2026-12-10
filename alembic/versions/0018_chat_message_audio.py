"""link teacher chat messages to reply audio

Revision ID: 0018_chat_message_audio
Revises: 0017_active_job_unique
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0018_chat_message_audio"
down_revision = "0017_active_job_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "course_chat_messages",
        sa.Column(
            "audio_media_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_foreign_key(
        "fk_course_chat_messages_audio_media_id_media_assets",
        "course_chat_messages",
        "media_assets",
        ["audio_media_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "course_chat_message_audio_role",
        "course_chat_messages",
        "audio_media_id IS NULL OR role = 'assistant'",
    )
    op.create_index(
        "ix_course_chat_messages_audio_media_id",
        "course_chat_messages",
        ["audio_media_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_course_chat_messages_audio_media_id",
        table_name="course_chat_messages",
    )
    op.drop_constraint(
        "course_chat_message_audio_role",
        "course_chat_messages",
        type_="check",
    )
    op.drop_constraint(
        "fk_course_chat_messages_audio_media_id_media_assets",
        "course_chat_messages",
        type_="foreignkey",
    )
    op.drop_column("course_chat_messages", "audio_media_id")
