"""Initial migration for documents table.

Revision ID: 001_initial_documents
Revises: 
Create Date: 2024-10-31 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001_initial_documents'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create documents table with indexes."""
    # Create documents table
    op.create_table(
        'documents',
        sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('file_path', sa.String(length=500), nullable=False),
        sa.Column('file_size', sa.Integer(), nullable=False),
        sa.Column('content_type', sa.String(length=100), nullable=False),
        sa.Column('file_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=50), nullable=False),
        sa.Column('ocr_text', sa.Text(), nullable=True),
        sa.Column('extracted_data', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('validation_errors', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('processing_attempts', sa.Integer(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('accounting_posted', sa.Boolean(), nullable=True),
        sa.Column('accounting_response', postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('processed_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for query optimization
    op.create_index('ix_documents_id', 'documents', ['id'])
    op.create_index('ix_documents_file_hash', 'documents', ['file_hash'])
    op.create_index('ix_documents_status', 'documents', ['status'])
    op.create_index('ix_documents_created_at', 'documents', ['created_at'])

    # Composite indexes for common queries
    op.create_index('ix_documents_status_created', 'documents', ['status', 'created_at'])
    op.create_index('ix_documents_processing_status', 'documents', ['status', 'processing_attempts'])

    # Unique index for file hash (deduplication)
    op.create_index('ix_documents_file_hash_unique', 'documents', ['file_hash'], unique=True)

    # Descending index for created_at (latest first)
    op.execute('CREATE INDEX ix_documents_created_at_desc ON documents (created_at DESC)')


def downgrade() -> None:
    """Drop documents table and indexes."""
    # Drop indexes first
    op.drop_index('ix_documents_created_at_desc', 'documents')
    op.drop_index('ix_documents_file_hash_unique', 'documents')
    op.drop_index('ix_documents_processing_status', 'documents')
    op.drop_index('ix_documents_status_created', 'documents')
    op.drop_index('ix_documents_created_at', 'documents')
    op.drop_index('ix_documents_status', 'documents')
    op.drop_index('ix_documents_file_hash', 'documents')
    op.drop_index('ix_documents_id', 'documents')

    # Drop table
    op.drop_table('documents')
