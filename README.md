# HealOps AI — AI Incident Response Assistant

An AI-powered incident response copilot that detects anomalies in system logs, explains the root cause using a locally-hosted LLM, and suggests recovery actions — with full observability and incident history built in.

> Detect → Diagnose → Recommend. A junior SRE that never sleeps.

---

## Screenshots

*(Add screenshots here once you have them — dashboard, an analyzed incident, Grafana dashboard, Swagger docs)*

```
![Dashboard](docs/screenshots/dashboard.png)
![Incident Analysis](docs/screenshots/analysis.png)
![Grafana](docs/screenshots/grafana.png)
```

---

## Features

- **Anomaly detection** — rule-based first pass over log batches, scored 0–1
- **LLM-powered root cause analysis** — via LangGraph + Ollama (runs fully locally, no API key, no internet required after model download)
- **Recovery action suggestions** — matched against a runbook library
- **Incident history** — every analysis is persisted to SQLite and browsable via API or dashboard
- **Live web dashboard** — run analyses and browse history without touching `curl`
- **Metrics & dashboards** — Prometheus metrics + a pre-built Grafana dashboard
- **Hardened API** — structured error responses, input validation, graceful degradation if the LLM is unreachable
- **Fully containerized** — one command (`docker compose up`) brings up the entire stack

## Tech Stack

`Python` · `FastAPI` · `LangGraph` · `Ollama` · `SQLite` · `Docker` · `Prometheus` · `Grafana`

---

## Architecture

```
   Logs (JSON) ──▶ FastAPI /analyze ──▶ LangGraph pipeline
                                             │
                           ┌─────────────────┼─────────────────┐
                           ▼                 ▼                 ▼
                   detect_anomaly   root_cause_analysis   suggest_action
                   (rule-based)       (Ollama LLM)         (runbook match)
                           │
                           ▼
                   Incident History (SQLite)
                           │
                  ┌────────┴─────────┐
                  ▼                  ▼
           Web Dashboard      Prometheus /metrics ──▶ Grafana
```

---

## Quick Start

**Prerequisites:** Docker Desktop installed and running, ~4GB free disk space for the LLM model.

```bash
# 1. From the project root:
docker compose up --build -d

# 2. Pull the LLM model into the Ollama container (first run only, ~2 min)
docker exec -it ollama ollama pull llama3.1

# 3. Open the dashboard
http://localhost:8000
```

That's it. The dashboard lets you paste log JSON, run an analysis, and see it show up in Incident History immediately.

### Check if the model is already pulled

```bash
docker exec -it ollama ollama list
```

### Optional: generate a synthetic log dataset

```bash
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app/data/prepare_dataset.py --mode synthetic --rows 2000
```

### Services once running

| Service | URL | Notes |
|---|---|---|
| **Dashboard** | http://localhost:8000 | Analyze logs, browse history |
| **API Docs (Swagger)** | http://localhost:8000/docs | Interactive API explorer |
| **Prometheus** | http://localhost:9090 | Raw metrics |
| **Grafana** | http://localhost:3000 | Login: `admin` / `admin` — dashboard pre-loaded |

### Stopping the project

```bash
docker compose down          # stop containers
docker compose down -v       # also wipe incident history + downloaded model
```

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/analyze` | Run the full pipeline on a batch of logs |
| `GET` | `/incidents` | List incident history (paginated, filterable) |
| `GET` | `/incidents/{id}` | Get full detail for one incident |
| `GET` | `/stats` | Aggregate stats (total, anomalies, avg confidence) |
| `GET` | `/health` | Liveness + dependency check (Ollama, DB) |
| `GET` | `/metrics` | Prometheus scrape endpoint |

**Example: `POST /analyze`**

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "threshold": 0.5,
    "logs": [
      {"timestamp":"2026-08-09T10:00:00Z","service":"payment-service","level":"ERROR","message":"Connection timeout to database after 30000ms"},
      {"timestamp":"2026-08-09T10:00:01Z","service":"payment-service","level":"CRITICAL","message":"OutOfMemoryError: Java heap space"}
    ]
  }'
```

```json
{
  "anomaly_score": 1.0,
  "anomaly_detected": true,
  "summary": "Payment service is experiencing database connection timeouts and memory exhaustion.",
  "root_cause": "Database connection pool exhaustion combined with a memory leak in the payment processing path.",
  "suggested_action": "Restart affected service pods and check DB connection pool size.",
  "confidence": 0.82
}
```

All error responses follow a consistent shape: `{"error": "...", "detail": "..."}` with the appropriate HTTP status code (400 for bad input, 404 for missing resources, 502 if the pipeline itself fails, 500 for anything unexpected).

---

## Project Structure

```
healops-ai/
├── app/
│   ├── api/
│   │   ├── main.py          # FastAPI app, routes, error handling, Prometheus wiring
│   │   └── schemas.py       # Pydantic request/response models
│   ├── agents/
│   │   └── workflow.py      # LangGraph pipeline: detect -> RCA -> suggest action
│   ├── db/
│   │   └── history.py       # SQLite incident history persistence
│   ├── data/
│   │   ├── prepare_dataset.py  # Synthetic or Loghub dataset generator
│   │   └── upload_to_s3.py     # Optional S3 upload for scalable storage
│   └── static/               # Web dashboard (HTML/CSS/JS, no build step)
├── monitoring/
│   ├── prometheus.yml
│   └── grafana/               # Provisioned datasource + dashboard
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

---

## Design Notes / Talking Points

If you're presenting this project (resume, interview, viva), these are the decisions worth being able to explain:

- **Why a two-stage pipeline (rule-based detection → LLM RCA)?** Running the LLM on every log batch is slow and expensive. A cheap rule-based scorer filters out normal traffic first, so the LLM only runs when there's a real signal — this is the same pattern production incident tools use.
- **Why LangGraph over a single prompt?** The pipeline is a real state machine: detection can short-circuit before RCA runs, and each node's output feeds the next. LangGraph makes that explicit and testable, versus one giant prompt trying to do everything.
- **Why does the API keep working if Ollama is down?** `/analyze` degrades gracefully — it still returns the anomaly score and flags that RCA is unavailable, rather than a 500. This mirrors how real production tools are expected to behave when a dependency fails.
- **Why does the LLM run locally instead of calling an external API?** No API key, no per-request cost, no data leaving the machine — makes the whole thing self-contained and reproducible for anyone who clones it.

## Possible Extensions

- Swap the rule-based `detect_anomaly` node for a trained anomaly-detection model
- Move the runbook library from a hardcoded dict into the database
- Add a Slack approval-gate node before any auto-remediation executes
- Add RAG over past incidents so the LLM can reference similar historical root causes
- Containerize for Kubernetes / cloud deployment (Terraform + EKS manifests) — a natural next step once the local version is solid

---

## License

MIT — use freely for learning, portfolio, or as a starting point for something bigger.
