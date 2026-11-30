from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_admin_mfa"
down_revision: Union[str, None] = "0002_admin_permissions_telegram"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_enabled", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("users", sa.Column("mfa_secret_encrypted", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("mfa_recovery_hashes", sa.Text(), nullable=True))
    op.add_column("users", sa.Column("mfa_last_counter", sa.Integer(), nullable=True))
    op.alter_column("users", "mfa_enabled", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "mfa_last_counter")
    op.drop_column("users", "mfa_recovery_hashes")
    op.drop_column("users", "mfa_secret_encrypted")
    op.drop_column("users", "mfa_enabled")
