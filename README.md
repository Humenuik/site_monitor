# Site Monitor System (SMS)

Monitor websites for uptime and availability. Crawl domains to discover all pages and assets, classify them by priority, and run periodic HEAD requests to verify availability. Get alerted when things break.

## How It Works

1. **Crawl** — Register a domain. SMS crawls it to discover all pages, images, CSS, JS, fonts, and documents. Assets are immediately verified with HEAD requests.
2. **Classify** — Each URL is assigned a priority tier that determines how often it gets checked.
3. **Monitor** — HEAD requests run on schedule. Failures trigger retries with exponential backoff.
4. **Alert** — After consecutive failures hit a threshold, a webhook fires. A daily report summarizes everything at midnight.
5. **Dashboard** — A web UI lets you manage domains, browse the catalog, filter/sort URLs, force rechecks with live progress, and view error reports.

## Quick Start (Docker)

The fastest way to get running. Requires only [Docker](https://docs.docker.com/get-docker/) — no Python, PostgreSQL, or other dependencies needed on your machine.

### 1. Clone and start

```bash
git clone https://github.com/YOUR_USERNAME/site_monitor.git
cd site_monitor
docker-compose up -d --build
```

This starts three services:

| Service | What it does |
|---------|-------------|
| `postgres` | TimescaleDB database (data persisted in a Docker volume) |
| `monitor` | Background monitoring service (HEAD checks, recurring crawls, daily reports) |
| `web` | Web dashboard at **http://localhost:8080** |

### 2. Open the dashboard

Go to **http://localhost:8080** in your browser.

### 3. Add your first domain

Type a domain into the input field at the top and click **Add Domain**. The system will:

- Crawl the entire site (following internal links)
- Discover all pages and assets (images, CSS, JS, fonts, documents)
- Verify every asset with a HEAD request
- Classify URLs into priority tiers
- Generate a monitoring schedule

### 4. Explore

- Click a domain name to see its detail page — stats, monitoring tiers, and the full URL catalog
- Use the **Type**, **Priority**, and **Status Code** filters to narrow down URLs (hold Ctrl/Cmd to select multiple)
- Click any column header to sort
- Select URLs with checkboxes and hit **Recheck selected** to force immediate HEAD checks with a live progress bar
- Switch to the **Errors** tab to see open errors, resolved errors, and frequently failing URLs
- Switch to the **Report** tab for a full daily summary across all domains

### 5. CLI access (optional)

All actions available in the dashboard can also be done via CLI:

```bash
# Add a domain and crawl it
docker-compose run --rm cli sms domain add example.com

# List all domains
docker-compose run --rm cli sms domain list

# View cataloged URLs
docker-compose run --rm cli sms catalog list example.com
docker-compose run --rm cli sms catalog list example.com --type page --tier 1

# Override a URL's priority
docker-compose run --rm cli sms catalog override https://example.com/critical --tier 1

# Trigger a re-crawl
docker-compose run --rm cli sms crawl start example.com

# Check monitoring health
docker-compose run --rm cli sms monitor status example.com
docker-compose run --rm cli sms monitor results https://example.com/ --limit 10

# View logs
docker-compose logs -f monitor
docker-compose logs -f web
```

### 6. Configure alerts (optional)

Create a `.env` file in the project root:

```bash
# Slack, Discord, PagerDuty, or any webhook endpoint
ALERT_WEBHOOK_URL=https://hooks.slack.com/services/YOUR/WEBHOOK/URL
ALERT_FAILURE_THRESHOLD=3
ALERT_RECOVERY=true
```

Then restart:

```bash
docker-compose up -d
```

### Stopping and restarting

```bash
# Stop everything (data is preserved in the Docker volume)
docker-compose down

# Start again — monitoring resumes where it left off
docker-compose up -d

# Full reset (deletes all data)
docker-compose down -v
```

## Local Development Setup

For contributing or running without Docker.

### Requirements

- Python 3.12+
- Docker (for the database only)

### Install

```bash
git clone https://github.com/YOUR_USERNAME/site_monitor.git
cd site_monitor
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

### Start the database

```bash
docker-compose up -d postgres
```

The port is assigned dynamically. SMS discovers it automatically — no manual configuration needed.

### Run migrations

```bash
alembic upgrade head
```

### Run the services

```bash
# Terminal 1: monitoring service
sms service start

# Terminal 2: web dashboard
sms web

# Terminal 3: add a domain
sms domain add example.com
```

Dashboard is at **http://localhost:8080**.

## Configuration

All settings can be set via environment variables or a `.env` file.

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | Auto-discovered | PostgreSQL connection string |
| `LOG_LEVEL` | `INFO` | Logging level |
| `DEFAULT_CONCURRENCY` | `10` | Max concurrent requests per domain |
| `DEFAULT_CRAWL_INTERVAL` | `604800` | Re-crawl interval in seconds (7 days) |
| `HEAD_REQUEST_TIMEOUT` | `10` | HEAD request timeout in seconds |
| `MAX_RETRIES` | `5` | Max retries for transient failures |
| `ALERT_WEBHOOK_URL` | (empty) | Webhook URL for alerts |
| `ALERT_FAILURE_THRESHOLD` | `3` | Consecutive failures before alerting |
| `ALERT_RECOVERY` | `true` | Send recovery alerts |
| `DAILY_REPORT_HOUR` | `0` | Hour (UTC) to send the daily report |
| `WEB_PORT` | `8080` | Port for the web dashboard (Docker) |

## Web Dashboard

The dashboard provides a complete GUI for all SMS functionality.

### Domains Tab

Lists all registered domains with status, last crawl time, and quick actions (re-crawl, remove).

### Domain Detail

Click a domain to see:

- **Stats** — total URLs, success/failure rates, last crawl info
- **Monitoring Tiers** — URL count per tier with check frequency and percentage breakdown
- **URL Catalog** — sortable, filterable table of all discovered URLs
  - **Filters**: Type (multi-select), Priority tier (multi-select), Status code (multi-select, grouped by 2xx/3xx/4xx/5xx)
  - **Sorting**: Click any column header (URL, Type, Tier, Status, Depth, Last Checked, Next Check)
  - **Countdown timers**: Live countdown to each URL's next scheduled check
  - **Force recheck**: Select individual URLs, all visible (filtered), or the entire domain — with a live progress bar showing completion, success/failure counts, and current URL

### Errors Tab

- **Open errors** — URLs currently failing with consecutive failure count
- **Resolved today** — errors that recovered since midnight
- **Frequently failing** — URLs with 3+ historical error events

### Report Tab

Full daily summary: per-domain health, URL counts by type, open errors, resolved errors, and high error rate URLs.

## Priority Tiers

### Pages

| Tier | Frequency | Applies to |
|------|-----------|------------|
| 1 — Critical | 10 min | Homepage, top-level navigation, category/checkout pages |
| 2 — Important | 1 hour | Product pages, articles, blog posts, landing pages |
| 3 — Low | 12 hours | Mid-depth pages (depth 4-6) |
| 4 — Rarely | 24 hours | Deep/archived pages (depth 7+) |

### Assets

| Tier | Frequency | Applies to |
|------|-----------|------------|
| 2 — Important | 1 hour | CSS and JS on shallow pages (breaking these breaks rendering) |
| 3 — Low | 12 hours | CSS/JS on deep pages, fonts |
| 4 — Rarely | 24 hours | Images, documents, API endpoints |

Tiers can be overridden per URL via the dashboard or CLI.

## Alerting

### Webhook Alerts

Set `ALERT_WEBHOOK_URL` to receive alerts via Slack, Discord, PagerDuty, or any JSON webhook endpoint.

- **Failure alert** fires after `ALERT_FAILURE_THRESHOLD` consecutive failures. One alert per error session — no spam.
- If a URL recovers then fails again the same day, a new alert fires with a warning: "This URL has errored N time(s) today."
- **Recovery alert** fires when a failing URL comes back. Disable with `ALERT_RECOVERY=false`.

### Daily Report

Sent at `DAILY_REPORT_HOUR` (default: midnight UTC) via the same webhook. Includes all open errors, today's resolved errors, per-domain health, and historically problematic URLs.

### Alert Payloads

<details>
<summary>Failure alert</summary>

```json
{
  "type": "failure",
  "url": "https://example.com/broken-page",
  "status_code": 500,
  "error": null,
  "consecutive_failures": 3,
  "started_at": "2026-03-15T12:00:00+00:00",
  "threshold": 3,
  "warning": "This URL has errored 2 time(s) today",
  "occurrence_today": 2
}
```
</details>

<details>
<summary>Recovery alert</summary>

```json
{
  "type": "recovery",
  "url": "https://example.com/broken-page",
  "previous_status_code": 500,
  "error_duration_seconds": 3600.0,
  "consecutive_failures_before_recovery": 5,
  "resolved_at": "2026-03-15T13:00:00+00:00"
}
```
</details>

## Error Handling

### During Crawl

| Status | Behavior |
|--------|----------|
| 2xx | Parse HTML, extract links and assets |
| 3xx | Followed automatically |
| 408, 429, 500-504 | Retry up to 2 times with backoff, then catalog with error |
| 401, 403, 404, 410 | Catalog with status code, no retry, no parsing |
| Timeout / connection error | Log and continue crawling other pages |

Assets discovered from HTML are verified with HEAD requests before being cataloged.

### During Monitoring

| Status | Behavior |
|--------|----------|
| 2xx/3xx | Success — schedule next check at normal frequency |
| 408, 429, 500-504 | Retry with exponential backoff (2s, 4s, 8s...) up to `MAX_RETRIES` |
| 401, 403, 404, 410 | Permanent error — no retry, resume normal schedule |
| Retries exhausted | Log critical, resume normal schedule to detect recovery |
| Timeout / connection error | Treated as retryable |

All results are recorded in the database. URLs continue to be monitored even after errors, so recovery is always detected.

## Architecture

Five independent subsystems:

```
Crawler → Cataloger → Classifier → Scheduler → Monitor
                                                  ↓
                                              Alerter → Webhook
                                              Reporter → Daily Report
```

| Subsystem | Responsibility |
|-----------|---------------|
| **Crawler** | BFS crawl from homepage, extract links/assets, HEAD-verify assets |
| **Cataloger** | Deduplicate and persist URLs via bulk upsert |
| **Classifier** | Assign priority tiers based on depth, type, and URL patterns |
| **Scheduler** | Generate time-distributed HEAD request queues (PostgreSQL job store) |
| **Monitor** | Execute HEAD requests, record results, trigger alerts |
| **Alerter** | Track error events, send webhook alerts with deduplication |
| **Reporter** | Generate daily monitoring reports |

### Tech Stack

| Component | Technology |
|-----------|-----------|
| HTTP client | httpx (HTTP/2) + tenacity |
| Database | asyncpg (direct queries) |
| Migrations | SQLAlchemy Core + Alembic |
| Time-series | TimescaleDB hypertables |
| Scheduling | APScheduler 3.x (PostgreSQL job store) |
| robots.txt | Protego |
| HTML parsing | selectolax (Lexbor) |
| URL normalization | w3lib |
| Web UI | FastAPI + vanilla HTML/CSS/JS |
| Logging | structlog (JSON) |
| Configuration | pydantic-settings |

## Project Structure

```
src/site_monitor/
├── cli.py                    # CLI entry point (sms command)
├── config.py                 # Configuration via pydantic-settings
├── logging.py                # Structured JSON logging
├── models/                   # Dataclasses
├── services/
│   ├── crawler.py            # Domain discovery (BFS + asset verification)
│   ├── url_parser.py         # HTML link/asset extraction
│   ├── url_normalizer.py     # URL normalization
│   ├── robots_parser.py      # robots.txt handling
│   ├── cataloger.py          # URL persistence + deduplication
│   ├── classifier.py         # Priority tier assignment
│   ├── scheduler.py          # Monitoring schedule + recurring crawls + daily reports
│   ├── monitor.py            # HEAD request execution
│   ├── alerter.py            # Webhook alerts + error event tracking
│   └── reporter.py           # Daily report generation
├── web/
│   ├── app.py                # FastAPI application
│   ├── api.py                # REST API endpoints
│   ├── templates/            # HTML templates
│   └── static/               # CSS + JS
└── db/
    ├── connection.py         # asyncpg pool management
    ├── repositories/         # Data access layer
    └── migrations/           # Alembic migrations
```

## Deployment

### Docker Compose (recommended)

```bash
docker-compose up -d --build
```

Three services start: `postgres`, `monitor`, `web`. Dashboard at http://localhost:8080. Everything auto-restarts and persists across reboots.

### systemd (Linux)

```bash
sudo cp scripts/sms-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sms-monitor
```

### Windows

```powershell
.\scripts\run-monitor.ps1
```

Or register with Task Scheduler to start at boot.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
