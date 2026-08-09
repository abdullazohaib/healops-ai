"""
LangGraph Workflow
-------------------
Defines the AI decision pipeline:

    [detect_anomaly] --> (score >= threshold?) --> [root_cause_analysis] --> [suggest_action]
           |
           +--> (score < threshold) --> [end: no action needed]

Each node is a plain Python function operating on a shared state dict.
The LLM calls go through Ollama (local model server).
"""

import os
import re
from typing import TypedDict

import ollama
from langgraph.graph import StateGraph, END

OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
MODEL_NAME = os.getenv("OLLAMA_MODEL", "llama3.1")

client = ollama.Client(host=OLLAMA_HOST)

ERROR_KEYWORDS = ["error", "exception", "timeout", "crash", "fail", "unavailable", "deadlock", "outofmemory"]


class IncidentState(TypedDict, total=False):
    logs: list[dict]
    threshold: float
    anomaly_score: float
    anomaly_detected: bool
    summary: str
    root_cause: str
    suggested_action: str
    confidence: float


def detect_anomaly(state: IncidentState) -> IncidentState:
    """Cheap, fast, rule-based first pass (no LLM call) to score the batch."""
    logs = state["logs"]
    if not logs:
        state["anomaly_score"] = 0.0
        state["anomaly_detected"] = False
        return state

    error_count = 0
    for log in logs:
        text = f"{log.get('level', '')} {log.get('message', '')}".lower()
        if log.get("level") in ("ERROR", "CRITICAL"):
            error_count += 1
        elif any(kw in text for kw in ERROR_KEYWORDS):
            error_count += 1

    score = min(error_count / max(len(logs), 1) * 3, 1.0)  # amplify signal, cap at 1.0
    state["anomaly_score"] = round(score, 3)
    state["anomaly_detected"] = score >= state.get("threshold", 0.6)
    return state


def root_cause_analysis(state: IncidentState) -> IncidentState:
    """Deep analysis via local LLM (Ollama) — only runs if anomaly_detected."""
    if not state.get("anomaly_detected"):
        state["summary"] = "No significant anomaly detected in this log batch."
        return state

    logs = state["logs"]
    error_logs = [l for l in logs if l.get("level") in ("ERROR", "CRITICAL")][:20]
    log_text = "\n".join(f"[{l['timestamp']}] {l['service']} {l['level']}: {l['message']}" for l in error_logs)

    prompt = f"""You are a Site Reliability Engineer analyzing production logs.

Here are the relevant error/critical log lines from the last incident window:

{log_text}

Respond in this exact format:
SUMMARY: <one sentence describing what's happening>
ROOT_CAUSE: <most likely root cause, be specific>
CONFIDENCE: <a number between 0 and 1>
"""

    try:
        response = client.chat(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response["message"]["content"]
    except Exception as e:
        # Ollama unreachable / model not pulled — degrade gracefully
        state["summary"] = f"Anomaly detected ({len(error_logs)} error logs) but LLM analysis unavailable: {e}"
        state["root_cause"] = "unknown (LLM offline)"
        state["confidence"] = 0.0
        return state

    summary_match = re.search(r"SUMMARY:\s*(.+)", text)
    cause_match = re.search(r"ROOT_CAUSE:\s*(.+)", text)
    conf_match = re.search(r"CONFIDENCE:\s*([\d.]+)", text)

    state["summary"] = summary_match.group(1).strip() if summary_match else text[:200]
    state["root_cause"] = cause_match.group(1).strip() if cause_match else "Unable to parse root cause"
    state["confidence"] = float(conf_match.group(1)) if conf_match else 0.5
    return state


# Simple runbook lookup — in production this would query RDS/Postgres
RUNBOOKS = {
    "timeout": "Restart affected service pods and check DB connection pool size.",
    "outofmemory": "Increase memory limits and restart affected pods; check for memory leak in recent deploy.",
    "crash": "Roll back to last known-good deployment; inspect CrashLoopBackOff events.",
    "unavailable": "Check upstream service health and scale replicas.",
    "deadlock": "Review recent transaction logic; consider adding retry with backoff.",
}


def suggest_action(state: IncidentState) -> IncidentState:
    if not state.get("anomaly_detected"):
        state["suggested_action"] = "none"
        return state

    root_cause = state.get("root_cause", "").lower()
    for keyword, action in RUNBOOKS.items():
        if keyword in root_cause:
            state["suggested_action"] = action
            return state

    state["suggested_action"] = "Escalate to on-call engineer — no matching runbook found."
    return state


def route_after_detection(state: IncidentState) -> str:
    return "root_cause_analysis" if state.get("anomaly_detected") else END


def build_graph():
    graph = StateGraph(IncidentState)

    graph.add_node("detect_anomaly", detect_anomaly)
    graph.add_node("root_cause_analysis", root_cause_analysis)
    graph.add_node("suggest_action", suggest_action)

    graph.set_entry_point("detect_anomaly")
    graph.add_conditional_edges(
        "detect_anomaly",
        route_after_detection,
        {"root_cause_analysis": "root_cause_analysis", END: END},
    )
    graph.add_edge("root_cause_analysis", "suggest_action")
    graph.add_edge("suggest_action", END)

    return graph.compile()


incident_graph = build_graph()
