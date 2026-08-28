FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System deps for scientific python wheels (kept minimal).
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY main.py /app/main.py
COPY src /app/src
COPY api /app/api

# Optional: where the loop writes DB + JSON exports.
RUN mkdir -p /app/data /app/web/public

CMD ["python", "-u", "main.py"]
