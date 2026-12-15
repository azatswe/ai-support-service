"""Keep the original staff author independent of ticket assignment."""

from alembic import op
import sqlalchemy as sa


revision = "0005_message_staff_author"
down_revision = "0004_admin_audit_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.add_column(sa.Column("staff_author_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_chat_messages_staff_author", "users", ["staff_author_id"], ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("chat_messages") as batch:
        batch.drop_constraint("fk_chat_messages_staff_author", type_="foreignkey")
        batch.drop_column("staff_author_id")
