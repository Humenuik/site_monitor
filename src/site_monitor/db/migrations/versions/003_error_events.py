"""Add error_events table for alert tracking.

Revision ID: 003
Create Date: 2026-03-15
"""

from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE error_events (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            url_id UUID NOT NULL REFERENCES cataloged_urls(id) ON DELETE CASCADE,
            domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
            url TEXT NOT NULL,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            resolved_at TIMESTAMPTZ,
            status VARCHAR(20) NOT NULL DEFAULT 'open',
            last_status_code SMALLINT,
            last_error_details TEXT,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            occurrence_today INTEGER NOT NULL DEFAULT 1,
            alerted_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT chk_error_status CHECK (status IN ('open', 'resolved'))
        );

        CREATE INDEX idx_error_events_url_status
            ON error_events (url_id, status);
        CREATE INDEX idx_error_events_domain_status
            ON error_events (domain_id, status);
        CREATE INDEX idx_error_events_started
            ON error_events (started_at DESC);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS error_events CASCADE;")
