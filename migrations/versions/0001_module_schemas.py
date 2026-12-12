"""Create the schemas owned by each domain module."""

from alembic import op

revision = "0001_module_schemas"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS users")
    op.execute("CREATE SCHEMA IF NOT EXISTS shipments")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS shipments CASCADE")
    op.execute("DROP SCHEMA IF EXISTS users CASCADE")
