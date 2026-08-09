from typing import Optional
from pydantic import BaseModel, Field


class LogEntry(BaseModel):
    timestamp: str
    service: str
    level: str
    message: str


class AnalyzeRequest(BaseModel):
    logs: list[LogEntry] = Field(..., description="Batch of log entries to analyze")
    threshold: float = Field(0.6, description="Anomaly score threshold to trigger deep RCA")


class AnalyzeResponse(BaseModel):
    anomaly_score: float
    anomaly_detected: bool
    summary: str
    root_cause: Optional[str] = None
    suggested_action: Optional[str] = None
    confidence: Optional[float] = None


class HealthResponse(BaseModel):
    status: str
    ollama_reachable: bool
    database_reachable: bool


class IncidentRecord(BaseModel):
    id: str
    created_at: str
    anomaly_score: float
    anomaly_detected: bool
    summary: Optional[str] = None
    root_cause: Optional[str] = None
    suggested_action: Optional[str] = None
    confidence: Optional[float] = None
    log_count: int
    services: list[str] = []


class IncidentDetail(IncidentRecord):
    raw_logs: list[dict] = []


class IncidentListResponse(BaseModel):
    total_returned: int
    incidents: list[IncidentRecord]


class StatsResponse(BaseModel):
    total_incidents: int
    anomalies_detected: int
    avg_confidence: Optional[float] = None


class ErrorResponse(BaseModel):
    error: str
    detail: str
