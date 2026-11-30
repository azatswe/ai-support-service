from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_admin_permissions_telegram"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE user_role ADD VALUE IF NOT EXISTS 'admin'")
    op.add_column("users", sa.Column("telegram_username", sa.String(length=33), nullable=True))
    op.add_column("users", sa.Column("can_manage_tickets", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("users", sa.Column("can_manage_help_center", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute("UPDATE users SET can_manage_tickets = TRUE, can_manage_help_center = TRUE WHERE role::text = 'manager'")
    op.alter_column("users", "can_manage_tickets", server_default=None)
    op.alter_column("users", "can_manage_help_center", server_default=None)
    op.create_unique_constraint("uq_users_telegram_username", "users", ["telegram_username"])


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM users WHERE role::text = 'admin') THEN
                RAISE EXCEPTION 'Cannot downgrade while administrator accounts exist';
            END IF;
        END $$
    """)
    op.drop_constraint("uq_users_telegram_username", "users", type_="unique")
    op.drop_column("users", "can_manage_help_center")
    op.drop_column("users", "can_manage_tickets")
    op.drop_column("users", "telegram_username")
    op.execute("ALTER TYPE user_role RENAME TO user_role_old")
    op.execute("CREATE TYPE user_role AS ENUM ('customer', 'manager')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE user_role USING role::text::user_role")
    op.execute("DROP TYPE user_role_old")
