import logging
import os
from pathlib import Path

import ollama
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import Counter, Histogram
from prometheus_fastapi_instrumentator import Instrumentator

from app.agents.workflow import incident_graph
from app.api.schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    HealthResponse,
    IncidentDetail,
    IncidentListResponse,
    StatsResponse,
)
from app.db import history

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("incident-response-ai")

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
STATIC_DIR = Path(__file__).parent.parent / "static"

app = FastAPI(
    title="AI Incident Response Assistant",
    description="Detects anomalies in logs, explains root cause via LLM, suggests recovery actions.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten this to your frontend origin in production
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---- Prometheus: auto-instrument standard HTTP metrics (requests, latency, etc.) ----
Instrumentator().instrument(app).expose(app, endpoint="/metrics")

# ---- Custom business metrics ----
ANOMALIES_DETECTED = Counter(
    "incidents_anomalies_detected_total",
    "Total number of anomalies detected",
)
ANALYSIS_LATENCY = Histogram(
    "incident_analysis_duration_seconds",
    "Time spent running the full LangGraph analysis pipeline",
)
ACTIONS_SUGGESTED = Counter(
    "incidents_actions_suggested_total",
    "Total number of recovery actions suggested",
    ["action_type"],
)
ANALYSIS_ERRORS = Counter(
    "incident_analysis_errors_total",
    "Total number of failed /analyze requests",
)


# ---------------------------------------------------------------------------
# Startup / Shutdown
# ---------------------------------------------------------------------------
@app.on_event("startup")
def on_startup():
    history.init_db()
    logger.info("Incident Response Assistant started. Ollama host: %s", OLLAMA_HOST)


# ---------------------------------------------------------------------------
# Global error handling — never leak stack traces, always return structured JSON
# ---------------------------------------------------------------------------
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": "internal_server_error", "detail": "Something went wrong. Check server logs."},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": "request_error", "detail": exc.detail},
    )


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@app.get("/health", response_model=HealthResponse)
def health():
    ollama_ok = True
    try:
        ollama.Client(host=OLLAMA_HOST).list()
    except Exception:
        ollama_ok = False

    db_ok = True
    try:
        history.get_stats()
    except Exception:
        db_ok = False

    return HealthResponse(status="ok", ollama_reachable=ollama_ok, database_reachable=db_ok)


# ---------------------------------------------------------------------------
# Core analysis endpoint
# ---------------------------------------------------------------------------
@app.post("/analyze", response_model=AnalyzeResponse)
@ANALYSIS_LATENCY.time()
def analyze(request: AnalyzeRequest):
    """
    Loads a batch of log entries, runs them through the LangGraph pipeline
    (anomaly detection -> root cause analysis -> action suggestion),
    stores the result in incident history, and returns structured insights.
    """
    if not request.logs:
        raise HTTPException(status_code=400, detail="No logs provided. Include at least one log entry.")

    if len(request.logs) > 5000:
        raise HTTPException(status_code=400, detail="Too many logs in a single request (max 5000).")

    if not 0 <= request.threshold <= 1:
        raise HTTPException(status_code=400, detail="threshold must be between 0 and 1.")

    logs_dicts = [log.model_dump() for log in request.logs]
    state = {"logs": logs_dicts, "threshold": request.threshold}

    try:
        result = incident_graph.invoke(state)
    except Exception as e:
        ANALYSIS_ERRORS.inc()
        logger.exception("LangGraph pipeline failed")
        raise HTTPException(status_code=502, detail=f"Analysis pipeline failed: {e}")

    if result.get("anomaly_detected"):
        ANOMALIES_DETECTED.inc()
        action_type = "runbook" if "Escalate" not in result.get("suggested_action", "") else "escalation"
        ACTIONS_SUGGESTED.labels(action_type=action_type).inc()

    # Persist to history — failures here must never break the API response
    history.save_incident(result, logs_dicts)

    return AnalyzeResponse(
        anomaly_score=result.get("anomaly_score", 0.0),
        anomaly_detected=result.get("anomaly_detected", False),
        summary=result.get("summary", ""),
        root_cause=result.get("root_cause"),
        suggested_action=result.get("suggested_action"),
        confidence=result.get("confidence"),
    )


# ---------------------------------------------------------------------------
# Incident history endpoints
# ---------------------------------------------------------------------------
@app.get("/incidents", response_model=IncidentListResponse)
def get_incidents(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    only_anomalies: bool = Query(False, description="If true, only return incidents where an anomaly was detected"),
):
    try:
        incidents = history.list_incidents(limit=limit, offset=offset, only_anomalies=only_anomalies)
    except Exception as e:
        logger.exception("Failed to fetch incident history")
        raise HTTPException(status_code=500, detail=f"Could not load incident history: {e}")

    return IncidentListResponse(total_returned=len(incidents), incidents=incidents)


@app.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident_detail(incident_id: str):
    incident = history.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found")
    return incident


@app.get("/stats", response_model=StatsResponse)
def get_stats():
    try:
        return history.get_stats()
    except Exception as e:
        logger.exception("Failed to compute stats")
        raise HTTPException(status_code=500, detail=f"Could not compute stats: {e}")


# ---------------------------------------------------------------------------
# Frontend (static dashboard)
# ---------------------------------------------------------------------------
if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(STATIC_DIR)), name="assets")


@app.get("/")
def root():
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return {
        "service": "AI Incident Response Assistant",
        "endpoints": ["/analyze (POST)", "/incidents (GET)", "/stats (GET)", "/health (GET)", "/metrics (GET)", "/docs (GET)"],
    }


@app.get("/api-info")
def api_info():
    return {
        "service": "AI Incident Response Assistant",
        "endpoints": ["/analyze (POST)", "/incidents (GET)", "/incidents/{id} (GET)", "/stats (GET)", "/health (GET)", "/metrics (GET)", "/docs (GET)"],
    }
