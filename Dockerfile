FROM python:3.13-slim

WORKDIR /app

# Copy everything needed for install
COPY pyproject.toml README.md ./
COPY src/ src/
COPY alembic.ini .

# Install
RUN pip install --no-cache-dir .

ENTRYPOINT ["sh", "-c"]
CMD ["alembic upgrade head && sms service start"]
