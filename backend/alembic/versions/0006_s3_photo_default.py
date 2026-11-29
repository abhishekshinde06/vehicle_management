"""Default newly registered photos to private S3 storage.

Revision ID: 0006_s3_photo_default
Revises: 0005_ocr_verification_fields
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_s3_photo_default"
down_revision: Union[str, None] = "0005_ocr_verification_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("uploaded_photos") as batch_op:
        batch_op.alter_column(
            "storage_type",
            existing_type=sa.String(),
            existing_nullable=False,
            server_default="s3",
        )


def downgrade() -> None:
    with op.batch_alter_table("uploaded_photos") as batch_op:
        batch_op.alter_column(
            "storage_type",
            existing_type=sa.String(),
            existing_nullable=False,
            server_default="local",
        )
