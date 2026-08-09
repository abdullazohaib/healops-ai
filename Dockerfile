FROM python:3.11-slim

WORKDIR /app

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# App code
COPY app/ ./app/

# Prometheus metrics + FastAPI port
EXPOSE 8000

ENV PYTHONUNBUFFERED=1 \
    OLLAMA_HOST=http://ollama:11434

CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
