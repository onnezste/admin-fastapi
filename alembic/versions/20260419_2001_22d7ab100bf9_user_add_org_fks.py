"""给 users 表加组织架构三 FK：dept_id / position_id / level_id

都允许 NULL（未指派 / 历史数据），软连接不级联删。
downgrade 时用显式命名的约束，避免 autogenerate 的 None 约束名在
PG 上无法准确 drop。

Revision ID: 22d7ab100bf9
Revises: 0b97dd37f897
Create Date: 2026-04-19 20:01:50.913007

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "22d7ab100bf9"
down_revision: str | Sequence[str] | None = "0b97dd37f897"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("users", sa.Column("dept_id", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("position_id", sa.BigInteger(), nullable=True))
    op.add_column("users", sa.Column("level_id", sa.BigInteger(), nullable=True))
    op.create_index(op.f("ix_users_dept_id"), "users", ["dept_id"], unique=False)
    op.create_index(op.f("ix_users_position_id"), "users", ["position_id"], unique=False)
    op.create_index(op.f("ix_users_level_id"), "users", ["level_id"], unique=False)
    op.create_foreign_key("fk_users_dept_id_depts", "users", "depts", ["dept_id"], ["id"])
    op.create_foreign_key(
        "fk_users_position_id_positions", "users", "positions", ["position_id"], ["id"]
    )
    op.create_foreign_key("fk_users_level_id_levels", "users", "levels", ["level_id"], ["id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("fk_users_level_id_levels", "users", type_="foreignkey")
    op.drop_constraint("fk_users_position_id_positions", "users", type_="foreignkey")
    op.drop_constraint("fk_users_dept_id_depts", "users", type_="foreignkey")
    op.drop_index(op.f("ix_users_level_id"), table_name="users")
    op.drop_index(op.f("ix_users_position_id"), table_name="users")
    op.drop_index(op.f("ix_users_dept_id"), table_name="users")
    op.drop_column("users", "level_id")
    op.drop_column("users", "position_id")
    op.drop_column("users", "dept_id")
