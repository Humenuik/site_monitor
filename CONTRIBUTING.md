# Contributing to Site Monitor System

Thanks for your interest in contributing.

## Getting Started

1. Fork the repository
2. Clone your fork and set up the development environment:

```bash
git clone https://github.com/YOUR_USERNAME/site_monitor.git
cd site_monitor
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

3. Start the database:

```bash
docker-compose up -d postgres
```

4. Run migrations:

```bash
alembic upgrade head
```

## Development

### Code Style

- Python 3.12+ required
- Follow PEP 8 — enforced by ruff
- Use type hints on all function signatures
- Use f-strings for formatting
- Use `async/await` for all I/O operations

Run the linter:

```bash
ruff check src/ tests/
ruff format src/ tests/
```

### Running Tests

```bash
pytest
```

### Project Structure

- `src/site_monitor/models/` — Dataclasses (no business logic)
- `src/site_monitor/services/` — Business logic (one service per subsystem)
- `src/site_monitor/db/repositories/` — Data access (raw SQL via asyncpg)
- `src/site_monitor/db/migrations/` — Alembic migrations

### Architecture Rules

The project follows a constitution defined in the spec documents. Key rules:

1. **Separation of responsibilities** — Crawler, Cataloger, Classifier, Scheduler, and Monitor are independent subsystems. Don't merge them.
2. **HEAD requests for monitoring** — Never use GET for availability checks unless content inspection is needed.
3. **Idempotent operations** — Crawls and monitoring runs must be safe to rerun.
4. **Async everywhere** — All network I/O must be async. No blocking calls.
5. **No ORM** — We use asyncpg directly for queries. SQLAlchemy Core is only for migrations.

## Pull Requests

1. Create a branch from `main`
2. Make your changes
3. Run `ruff check` and `pytest`
4. Write a clear PR description explaining what and why
5. Keep PRs focused — one feature or fix per PR

## Adding a New Migration

```bash
# Create a new migration file manually in:
# src/site_monitor/db/migrations/versions/

# Follow the naming convention: NNN_description.py
# Set revision = "NNN" and down_revision = previous revision
```

## Reporting Issues

Open an issue with:

- What you expected to happen
- What actually happened
- Steps to reproduce
- SMS version and Python version
