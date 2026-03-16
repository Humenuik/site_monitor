"""Initial schema with all tables.

Revision ID: 001
Create Date: 2026-03-15
"""

from alembic import op

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;")
    op.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";')

    op.execute("""
        CREATE TABLE domains (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            name VARCHAR(255) NOT NULL UNIQUE,
            registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            crawl_interval_sec INTEGER NOT NULL DEFAULT 604800,
            last_crawl_at TIMESTAMPTZ,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            max_concurrency INTEGER NOT NULL DEFAULT 10,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """)

    op.execute("""
        CREATE TABLE cataloged_urls (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
            url TEXT NOT NULL,
            url_type VARCHAR(20) NOT NULL,
            status_code SMALLINT,
            content_type VARCHAR(255),
            discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_checked TIMESTAMPTZ,
            priority_level SMALLINT NOT NULL DEFAULT 3,
            monitor_frequency INTEGER NOT NULL DEFAULT 86400,
            crawl_depth SMALLINT NOT NULL DEFAULT 0,
            source_page TEXT,
            is_override BOOLEAN NOT NULL DEFAULT FALSE,
            last_discovered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_domain_url UNIQUE (domain_id, url),
            CONSTRAINT chk_url_type CHECK (
                url_type IN ('page', 'image', 'css', 'js', 'font', 'document', 'api')
            ),
            CONSTRAINT chk_priority CHECK (priority_level BETWEEN 1 AND 4),
            CONSTRAINT chk_frequency CHECK (monitor_frequency > 0),
            CONSTRAINT chk_depth CHECK (crawl_depth >= 0)
        );

        CREATE INDEX idx_cataloged_urls_domain_priority
            ON cataloged_urls (domain_id, priority_level);
        CREATE INDEX idx_cataloged_urls_domain_type
            ON cataloged_urls (domain_id, url_type);
    """)

    op.execute("""
        CREATE TABLE monitoring_results (
            id BIGSERIAL,
            url_id UUID NOT NULL REFERENCES cataloged_urls(id) ON DELETE CASCADE,
            checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            status_code SMALLINT,
            response_time_ms INTEGER,
            error_details TEXT,
            check_type VARCHAR(10) NOT NULL DEFAULT 'HEAD',
            retry_count SMALLINT NOT NULL DEFAULT 0
        );

        SELECT create_hypertable(
            'monitoring_results', 'checked_at',
            chunk_time_interval => INTERVAL '1 day'
        );

        CREATE INDEX idx_monitoring_results_url_time
            ON monitoring_results (url_id, checked_at DESC);
    """)

    op.execute("""
        CREATE TABLE crawl_runs (
            id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
            domain_id UUID NOT NULL REFERENCES domains(id) ON DELETE CASCADE,
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            completed_at TIMESTAMPTZ,
            urls_discovered INTEGER NOT NULL DEFAULT 0,
            urls_new INTEGER NOT NULL DEFAULT 0,
            urls_known INTEGER NOT NULL DEFAULT 0,
            errors_count INTEGER NOT NULL DEFAULT 0,
            status VARCHAR(20) NOT NULL DEFAULT 'running',
            CONSTRAINT chk_crawl_status CHECK (
                status IN ('running', 'completed', 'failed')
            )
        );

        CREATE INDEX idx_crawl_runs_domain_time
            ON crawl_runs (domain_id, started_at DESC);
    """)

    op.execute("""
        CREATE TABLE monitoring_schedule (
            url_id UUID PRIMARY KEY REFERENCES cataloged_urls(id) ON DELETE CASCADE,
            next_check_at TIMESTAMPTZ NOT NULL,
            retry_count SMALLINT NOT NULL DEFAULT 0,
            last_error TEXT
        );

        CREATE INDEX idx_schedule_next_check
            ON monitoring_schedule (next_check_at);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS monitoring_schedule CASCADE;")
    op.execute("DROP TABLE IF EXISTS crawl_runs CASCADE;")
    op.execute("DROP TABLE IF EXISTS monitoring_results CASCADE;")
    op.execute("DROP TABLE IF EXISTS cataloged_urls CASCADE;")
    op.execute("DROP TABLE IF EXISTS domains CASCADE;")
