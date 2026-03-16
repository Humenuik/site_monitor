"""Add TimescaleDB continuous aggregates and compression.

Revision ID: 002
Create Date: 2026-03-15
"""

from alembic import op

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Hourly aggregate: avg response time, success/failure counts per URL
    op.execute("""
        CREATE MATERIALIZED VIEW monitoring_hourly
        WITH (timescaledb.continuous) AS
        SELECT
            url_id,
            time_bucket('1 hour', checked_at) AS bucket,
            AVG(response_time_ms)::INTEGER AS avg_response_time_ms,
            COUNT(*) FILTER (WHERE status_code BETWEEN 200 AND 399) AS success_count,
            COUNT(*) FILTER (
                WHERE status_code >= 400 OR status_code IS NULL
            ) AS failure_count,
            COUNT(*) AS total_count
        FROM monitoring_results
        GROUP BY url_id, bucket
        WITH NO DATA;
    """)

    # Daily aggregate: same metrics per URL
    op.execute("""
        CREATE MATERIALIZED VIEW monitoring_daily
        WITH (timescaledb.continuous) AS
        SELECT
            url_id,
            time_bucket('1 day', checked_at) AS bucket,
            AVG(response_time_ms)::INTEGER AS avg_response_time_ms,
            COUNT(*) FILTER (WHERE status_code BETWEEN 200 AND 399) AS success_count,
            COUNT(*) FILTER (
                WHERE status_code >= 400 OR status_code IS NULL
            ) AS failure_count,
            COUNT(*) AS total_count
        FROM monitoring_results
        GROUP BY url_id, bucket
        WITH NO DATA;
    """)

    # Refresh policies
    op.execute("""
        SELECT add_continuous_aggregate_policy('monitoring_hourly',
            start_offset => INTERVAL '3 hours',
            end_offset => INTERVAL '1 hour',
            schedule_interval => INTERVAL '1 hour'
        );
    """)

    op.execute("""
        SELECT add_continuous_aggregate_policy('monitoring_daily',
            start_offset => INTERVAL '3 days',
            end_offset => INTERVAL '1 day',
            schedule_interval => INTERVAL '1 day'
        );
    """)

    # Compression policy for raw data older than 30 days
    op.execute("""
        ALTER TABLE monitoring_results SET (
            timescaledb.compress,
            timescaledb.compress_segmentby = 'url_id',
            timescaledb.compress_orderby = 'checked_at DESC'
        );
    """)

    op.execute("""
        SELECT add_compression_policy('monitoring_results',
            compress_after => INTERVAL '30 days'
        );
    """)


def downgrade() -> None:
    op.execute("SELECT remove_compression_policy('monitoring_results', if_exists => true);")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS monitoring_daily CASCADE;")
    op.execute("DROP MATERIALIZED VIEW IF EXISTS monitoring_hourly CASCADE;")
