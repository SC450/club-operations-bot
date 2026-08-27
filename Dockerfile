FROM python:3.12-slim

# PYTHONUNBUFFERED matters in a container: without it, stdout is block-buffered
# and your logs arrive minutes late or not at all when the process is killed.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=UTC

WORKDIR /app

# Dependencies first, in their own layer: this only re-runs when
# requirements.txt changes, so ordinary code edits rebuild in seconds.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# db/ is not optional -- bot/db.py reads its queries from db/queries/*.sql
# at runtime, and migrate.py reads db/migrations/.
COPY bot/ ./bot/
COPY db/  ./db/

# Run as a module, exactly as you do locally, so "from bot import db" resolves.
CMD ["python", "-m", "bot.main"]
