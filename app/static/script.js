const API_BASE = "";

const SAMPLE_LOGS = [
  { timestamp: new Date().toISOString(), service: "payment-service", level: "ERROR", message: "Connection timeout to database after 30000ms" },
  { timestamp: new Date().toISOString(), service: "payment-service", level: "CRITICAL", message: "OutOfMemoryError: Java heap space" },
  { timestamp: new Date().toISOString(), service: "payment-service", level: "ERROR", message: "Pod restarted due to CrashLoopBackOff" },
  { timestamp: new Date().toISOString(), service: "payment-service", level: "INFO", message: "Health check passed" },
];

const el = (id) => document.getElementById(id);
let lastAnomalyDetected = null; // remembers the last run's path, for "replay"

// ---------------------------------------------------------------------
// View routing
// ---------------------------------------------------------------------
const VIEW_META = {
  dashboard: { title: "Dashboard", subtitle: "Run analyses and review system status" },
  pipeline: { title: "Pipeline", subtitle: "Live view of the LangGraph execution path" },
  history: { title: "History", subtitle: "Every incident analyzed by this instance" },
};

function showView(name) {
  document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
  document.querySelectorAll(".nav-item").forEach((n) => n.classList.remove("active"));

  el(`view-${name}`).classList.remove("hidden");
  document.querySelector(`.nav-item[data-view="${name}"]`).classList.add("active");

  el("view-title").textContent = VIEW_META[name].title;
  el("view-subtitle").textContent = VIEW_META[name].subtitle;

  if (name === "history") loadHistory();
  if (name === "dashboard") loadMiniHistory();
}

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => showView(btn.dataset.view));
});

// ---------------------------------------------------------------------
// Health + stats
// ---------------------------------------------------------------------
async function checkHealth() {
  const dot = el("status-dot");
  const text = el("status-text");
  try {
    const res = await fetch(`${API_BASE}/health`);
    const data = await res.json();
    if (data.status === "ok" && data.ollama_reachable) {
      dot.className = "dot ok";
      text.textContent = "System operational";
    } else if (data.status === "ok" && !data.ollama_reachable) {
      dot.className = "dot down";
      text.textContent = "Ollama unreachable — RCA degraded";
    } else {
      dot.className = "dot down";
      text.textContent = "Degraded";
    }
  } catch (e) {
    dot.className = "dot down";
    text.textContent = "API unreachable";
  }
}

async function loadStats() {
  try {
    const res = await fetch(`${API_BASE}/stats`);
    const data = await res.json();
    el("stat-total").textContent = data.total_incidents ?? "0";
    el("stat-anomalies").textContent = data.anomalies_detected ?? "0";
    el("stat-confidence").textContent = data.avg_confidence != null ? data.avg_confidence.toFixed(2) : "—";
  } catch (e) {
    // stats are non-critical UI sugar
  }
}

// ---------------------------------------------------------------------
// History
// ---------------------------------------------------------------------
function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function historyItemHTML(item) {
  const cls = item.anomaly_detected ? "anomaly" : "ok";
  const time = new Date(item.created_at).toLocaleString();
  const summary = item.summary || (item.anomaly_detected ? "Anomaly detected" : "No anomaly");
  const services = (item.services || []).join(", ") || "unknown service";
  return `
    <div class="history-item ${cls}">
      <div class="hi-main">
        <div class="hi-time">${time}</div>
        <div class="hi-summary" title="${escapeHtml(summary)}">${escapeHtml(summary)}</div>
        <div class="hi-services">${escapeHtml(services)} · ${item.log_count} logs</div>
      </div>
      <div class="hi-score">${item.anomaly_score.toFixed(2)}</div>
    </div>
  `;
}

async function loadHistory() {
  const list = el("history-list");
  const onlyAnomalies = el("only-anomalies-toggle").checked;
  list.innerHTML = `<p class="muted">Loading incident history…</p>`;
  try {
    const res = await fetch(`${API_BASE}/incidents?limit=50&only_anomalies=${onlyAnomalies}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!data.incidents.length) {
      list.innerHTML = `<p class="muted">No incidents recorded yet. Run an analysis to get started.</p>`;
      return;
    }
    list.innerHTML = data.incidents.map(historyItemHTML).join("");
  } catch (e) {
    list.innerHTML = `<p class="muted">Could not load history: ${escapeHtml(e.message)}</p>`;
  }
}

async function loadMiniHistory() {
  const list = el("mini-history-list");
  try {
    const res = await fetch(`${API_BASE}/incidents?limit=5`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!data.incidents.length) {
      list.innerHTML = `<p class="muted">No incidents yet. Run your first analysis on the left.</p>`;
      return;
    }
    list.innerHTML = data.incidents.map(historyItemHTML).join("");
  } catch (e) {
    list.innerHTML = `<p class="muted">Could not load history.</p>`;
  }
}

// ---------------------------------------------------------------------
// Analyze
// ---------------------------------------------------------------------
async function runAnalysis() {
  const btn = el("analyze-btn");
  const btnText = el("analyze-btn-text");
  const errorBox = el("error-box");
  const resultBox = el("result-box");

  errorBox.classList.add("hidden");
  resultBox.classList.add("hidden");

  let logs;
  try {
    logs = JSON.parse(el("log-input").value);
    if (!Array.isArray(logs) || logs.length === 0) {
      throw new Error("Input must be a non-empty JSON array of log objects.");
    }
  } catch (e) {
    errorBox.textContent = `Invalid input: ${e.message}`;
    errorBox.classList.remove("hidden");
    return;
  }

  const threshold = parseFloat(el("threshold-input").value) || 0.5;

  btn.disabled = true;
  btnText.textContent = "Analyzing…";

  try {
    const res = await fetch(`${API_BASE}/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ logs, threshold }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Request failed with status ${res.status}`);

    renderResult(data);
    lastAnomalyDetected = data.anomaly_detected;
    playPipeline(data.anomaly_detected);
    loadMiniHistory();
    loadStats();
  } catch (e) {
    errorBox.textContent = e.message;
    errorBox.classList.remove("hidden");
  } finally {
    btn.disabled = false;
    btnText.textContent = "Analyze Logs";
  }
}

function renderResult(data) {
  const resultBox = el("result-box");
  const badge = el("result-badge");

  badge.textContent = data.anomaly_detected ? "Anomaly Detected" : "Normal";
  badge.className = `badge ${data.anomaly_detected ? "anomaly" : "ok"}`;

  el("result-score").textContent = `score: ${data.anomaly_score.toFixed(2)}`;
  el("result-summary").textContent = data.summary || "—";

  const causeRow = el("result-cause-row");
  const actionRow = el("result-action-row");
  const confRow = el("result-confidence-row");

  if (data.root_cause) { causeRow.classList.remove("hidden"); el("result-cause").textContent = data.root_cause; }
  else causeRow.classList.add("hidden");

  if (data.suggested_action) { actionRow.classList.remove("hidden"); el("result-action").textContent = data.suggested_action; }
  else actionRow.classList.add("hidden");

  if (data.confidence != null) { confRow.classList.remove("hidden"); el("result-confidence").textContent = data.confidence.toFixed(2); }
  else confRow.classList.add("hidden");

  resultBox.classList.remove("hidden");
}

// ---------------------------------------------------------------------
// Pipeline graph animation
// ---------------------------------------------------------------------
const NODE_IDS = ["node-detect", "node-rca", "node-action"];
const EDGE_IDS = ["edge-start-detect", "edge-detect-rca", "edge-rca-action", "edge-action-end", "edge-detect-end"];

function resetPipeline() {
  NODE_IDS.forEach((id) => { el(id).classList.remove("active", "done", "anomaly", "skipped"); });
  EDGE_IDS.forEach((id) => { el(id).classList.remove("active", "done", "anomaly-path", "skipped-run"); });
  const endNode = el("node-end");
  endNode.classList.remove("active", "done", "anomaly");
  el("runner").classList.add("hidden");
}

function wait(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function playPipeline(anomalyDetected) {
  resetPipeline();
  const STEP = 550;

  el("edge-start-detect").classList.add("active");
  el("node-detect").classList.add("active");
  await wait(STEP);
  el("edge-start-detect").classList.add("done");
  el("node-detect").classList.remove("active");
  el("node-detect").classList.add("done");
  if (anomalyDetected) el("node-detect").classList.add("anomaly");

  if (anomalyDetected) {
    el("edge-detect-rca").classList.add("active", "anomaly-path");
    await wait(STEP);
    el("edge-detect-rca").classList.remove("active");
    el("edge-detect-rca").classList.add("done");
    el("node-rca").classList.add("active", "anomaly");
    await wait(STEP);
    el("node-rca").classList.remove("active");
    el("node-rca").classList.add("done");

    el("edge-rca-action").classList.add("active", "anomaly-path");
    await wait(STEP);
    el("edge-rca-action").classList.remove("active");
    el("edge-rca-action").classList.add("done");
    el("node-action").classList.add("active", "anomaly");
    await wait(STEP);
    el("node-action").classList.remove("active");
    el("node-action").classList.add("done");

    el("edge-action-end").classList.add("active", "anomaly-path");
    el("edge-detect-end").classList.add("skipped-run");
    await wait(STEP);
    el("edge-action-end").classList.remove("active");
    el("edge-action-end").classList.add("done");
    el("node-end").classList.add("done", "anomaly");
  } else {
    el("node-rca").classList.add("skipped");
    el("node-action").classList.add("skipped");
    el("edge-detect-rca").classList.add("skipped-run");
    el("edge-rca-action").classList.add("skipped-run");
    el("edge-action-end").classList.add("skipped-run");

    el("edge-detect-end").classList.add("active");
    await wait(STEP);
    el("edge-detect-end").classList.remove("active");
    el("edge-detect-end").classList.add("done");
    el("node-end").classList.add("done");
  }
}

// ---------------------------------------------------------------------
// Event wiring
// ---------------------------------------------------------------------
el("analyze-btn").addEventListener("click", runAnalysis);
el("refresh-history-btn").addEventListener("click", loadHistory);
el("refresh-mini-btn").addEventListener("click", loadMiniHistory);
el("only-anomalies-toggle").addEventListener("change", loadHistory);
el("load-sample-btn").addEventListener("click", () => {
  el("log-input").value = JSON.stringify(SAMPLE_LOGS, null, 2);
});
el("view-pipeline-btn").addEventListener("click", () => showView("pipeline"));
el("replay-btn").addEventListener("click", () => {
  if (lastAnomalyDetected === null) {
    playPipeline(true); // demo run if nothing analyzed yet this session
  } else {
    playPipeline(lastAnomalyDetected);
  }
});

// ---------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------
checkHealth();
loadStats();
loadMiniHistory();
setInterval(checkHealth, 15000);
