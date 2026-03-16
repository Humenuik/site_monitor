import subprocess

from pydantic_settings import BaseSettings, SettingsConfigDict


def _discover_pg_port() -> str:
    """Query docker-compose for the mapped PostgreSQL port."""
    try:
        result = subprocess.run(
            ["docker-compose", "port", "postgres", "5432"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and ":" in result.stdout.strip():
            return result.stdout.strip().split(":")[-1]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return "5432"


def _default_database_url() -> str:
    port = _discover_pg_port()
    return f"postgresql://sms:sms_dev@localhost:{port}/site_monitor"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    database_url: str = ""
    log_level: str = "INFO"
    default_concurrency: int = 10
    default_crawl_interval: int = 604_800  # 7 days in seconds
    head_request_timeout: int = 10
    max_retries: int = 5
    scheduler_batch_size: int = 100
    scheduler_poll_interval: int = 30  # seconds between schedule checks
    user_agent: str = "SiteMonitorBot/0.1"

    # Alerting
    alert_webhook_url: str = ""
    alert_failure_threshold: int = 3  # consecutive failures before alert
    alert_recovery: bool = True  # send recovery alerts
    daily_report_hour: int = 0  # 00:00 UTC

    def model_post_init(self, __context) -> None:
        if not self.database_url:
            self.database_url = _default_database_url()


settings = Settings()
