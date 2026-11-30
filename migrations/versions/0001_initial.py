from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    user_role = sa.Enum("customer", "manager", name="user_role")
    ticket_status = sa.Enum("open", "in_progress", "waiting_customer", "resolved", name="ticket_status")
    op.create_table("users", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("email", sa.String(length=320), nullable=False), sa.Column("name", sa.String(length=120), nullable=False), sa.Column("password_hash", sa.String(length=255), nullable=False), sa.Column("role", user_role, nullable=False), sa.Column("is_active", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("email"))
    op.create_table("faqs", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("question", sa.String(length=500), nullable=False), sa.Column("answer", sa.Text(), nullable=False), sa.Column("category", sa.String(length=80), nullable=False), sa.Column("is_published", sa.Boolean(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_faq_published_category_question", "faqs", ["is_published", "category", "question"], unique=False)
    op.create_table("tickets", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("customer_id", sa.Uuid(), nullable=False), sa.Column("assignee_id", sa.Uuid(), nullable=True), sa.Column("subject", sa.String(length=240), nullable=False), sa.Column("status", ticket_status, nullable=False), sa.Column("priority", sa.String(length=16), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], ondelete="SET NULL"), sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="CASCADE"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_tickets_status_updated", "tickets", ["status", "updated_at"], unique=False)
    op.create_index("ix_tickets_customer_created", "tickets", ["customer_id", "created_at"], unique=False)
    op.create_index("ix_tickets_assignee_status", "tickets", ["assignee_id", "status"], unique=False)
    op.create_table("chat_messages", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("thread_id", sa.Uuid(), nullable=False), sa.Column("customer_id", sa.Uuid(), nullable=False), sa.Column("ticket_id", sa.Uuid(), nullable=True), sa.Column("role", sa.String(length=16), nullable=False), sa.Column("content", sa.Text(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="CASCADE"), sa.ForeignKeyConstraint(["ticket_id"], ["tickets.id"], ondelete="SET NULL"), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_chat_customer_thread_time", "chat_messages", ["customer_id", "thread_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_chat_customer_thread_time", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_tickets_assignee_status", table_name="tickets")
    op.drop_index("ix_tickets_customer_created", table_name="tickets")
    op.drop_index("ix_tickets_status_updated", table_name="tickets")
    op.drop_table("tickets")
    op.drop_index("ix_faq_published_category_question", table_name="faqs")
    op.drop_table("faqs")
    op.drop_table("users")
