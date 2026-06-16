"""Initial migration

Revision ID: 001_initial
Revises: 
Create Date: 2026-06-14 12:00:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '001_initial'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    # 1. Enable CITEXT
    op.execute('CREATE EXTENSION IF NOT EXISTS "citext"')
    
    # 2. Create Sequences
    op.execute('CREATE SEQUENCE IF NOT EXISTS indication_code_seq START WITH 1')
    op.execute('CREATE SEQUENCE IF NOT EXISTS risk_code_seq START WITH 1')

    # 3. Create Tables
    op.create_table(
        'departments',
        sa.Column('department_id', sa.UUID(), nullable=False),
        sa.Column('department_name', postgresql.CITEXT(), nullable=False),
        sa.Column('prefix', sa.String(length=3), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('department_id'),
        sa.UniqueConstraint('department_name'),
        sa.UniqueConstraint('prefix')
    )
    
    op.create_table(
        'procedures',
        sa.Column('procedure_id', sa.UUID(), nullable=False),
        sa.Column('procedure_code', sa.String(length=50), nullable=False),
        sa.Column('procedure_name', sa.String(length=255), nullable=False),
        sa.Column('department_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['department_id'], ['departments.department_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('procedure_id'),
        sa.UniqueConstraint('procedure_code')
    )
    
    op.create_table(
        'indications',
        sa.Column('indication_id', sa.UUID(), nullable=False),
        sa.Column('indication_code', sa.String(length=50), nullable=False),
        sa.Column('indication_name', postgresql.CITEXT(), nullable=False),
        sa.Column('confidence_score', sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column('review_status', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('indication_id'),
        sa.UniqueConstraint('indication_code'),
        sa.UniqueConstraint('indication_name')
    )
    
    op.create_table(
        'risks',
        sa.Column('risk_id', sa.UUID(), nullable=False),
        sa.Column('risk_code', sa.String(length=50), nullable=False),
        sa.Column('risk_name', postgresql.CITEXT(), nullable=False),
        sa.Column('incidence_rate', sa.String(length=100), nullable=True),
        sa.Column('severity', sa.String(length=50), nullable=True),
        sa.Column('confidence_score', sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column('review_status', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('risk_id'),
        sa.UniqueConstraint('risk_code'),
        sa.UniqueConstraint('risk_name')
    )
    
    op.create_table(
        'procedure_indications',
        sa.Column('procedure_id', sa.UUID(), nullable=False),
        sa.Column('indication_id', sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(['indication_id'], ['indications.indication_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['procedure_id'], ['procedures.procedure_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('procedure_id', 'indication_id')
    )
    
    op.create_table(
        'procedure_risks',
        sa.Column('procedure_id', sa.UUID(), nullable=False),
        sa.Column('risk_id', sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(['procedure_id'], ['procedures.procedure_id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['risk_id'], ['risks.risk_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('procedure_id', 'risk_id')
    )
    
    op.create_table(
        'synonyms',
        sa.Column('synonym_id', sa.UUID(), nullable=False),
        sa.Column('synonym_name', postgresql.CITEXT(), nullable=False),
        sa.Column('canonical_name', sa.String(length=255), nullable=False),
        sa.Column('canonical_code', sa.String(length=50), nullable=False),
        sa.Column('canonical_type', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('synonym_id'),
        sa.UniqueConstraint('synonym_name')
    )
    
    op.create_table(
        'icd_mapping',
        sa.Column('mapping_id', sa.UUID(), nullable=False),
        sa.Column('procedure_id', sa.UUID(), nullable=False),
        sa.Column('icd10pcs_code', sa.String(length=50), nullable=True),
        sa.Column('cpt_code', sa.String(length=50), nullable=True),
        sa.Column('snomed_code', sa.String(length=50), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['procedure_id'], ['procedures.procedure_id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('mapping_id')
    )
    
    op.create_table(
        'audit_log',
        sa.Column('audit_id', sa.UUID(), nullable=False),
        sa.Column('event_time', sa.DateTime(timezone=True), nullable=True),
        sa.Column('action_type', sa.String(length=50), nullable=False),
        sa.Column('entity_type', sa.String(length=50), nullable=False),
        sa.Column('entity_code', sa.String(length=50), nullable=True),
        sa.Column('entity_name', sa.String(length=255), nullable=True),
        sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint('audit_id')
    )

    op.create_table(
        'import_jobs',
        sa.Column('job_id', sa.UUID(), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('department_name', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=50), nullable=True),
        sa.Column('progress', sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column('total_procedures', sa.Numeric(), nullable=True),
        sa.Column('processed_procedures', sa.Numeric(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('job_id')
    )

def downgrade() -> None:
    op.drop_table('import_jobs')
    op.drop_table('audit_log')
    op.drop_table('icd_mapping')
    op.drop_table('synonyms')
    op.drop_table('procedure_risks')
    op.drop_table('procedure_indications')
    op.drop_table('risks')
    op.drop_table('indications')
    op.drop_table('procedures')
    op.drop_table('departments')
    op.execute('DROP SEQUENCE IF EXISTS risk_code_seq')
    op.execute('DROP SEQUENCE IF EXISTS indication_code_seq')
    op.execute('DROP EXTENSION IF EXISTS "citext"')
