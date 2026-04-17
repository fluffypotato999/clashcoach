/* ClashCoach Pipeline Dashboard — vanilla JS SPA */

"use strict";

// ── State ──────────────────────────────────────────────────────────────────

const state = {
  view: "overview",
  metrics: null,
  processes: null,
  workflows: null,
  pairs: { total: 0, page: 1, items: [], query: "" },
  queue: [],
  history: [],
  logs: { source: "watcher", lines: [] },
  editingPair: null,   // { index, question, think, answer }
  pollTimer: null,
  logTimer: null,
};

// ── API helpers ─────────────────────────────────────────────────────────────

async function api(method, path, body) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== undefined) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  if (!res.ok) {
    const msg = await res.text().catch(() => res.statusText);
    throw new Error(`${res.status}: ${msg}`);
  }
  return res.json();
}

const get  = (path)         => api("GET",    path);
const post = (path, body)   => api("POST",   path, body);
const put  = (path, body)   => api("PUT",    path, body);
const del  = (path)         => api("DELETE", path);

// ── Toast ───────────────────────────────────────────────────────────────────

function toast(msg, type = "info") {
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = msg;
  document.getElementById("toast-container").appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

// ── Routing / Nav ────────────────────────────────────────────────────────────

function navigate(view) {
  state.view = view;
  document.querySelectorAll(".nav-items li").forEach(li => {
    li.classList.toggle("active", li.dataset.view === view);
  });
  render();
}

document.getElementById("nav").addEventListener("click", e => {
  const li = e.target.closest("li[data-view]");
  if (li) navigate(li.dataset.view);
});

// ── Render dispatcher ────────────────────────────────────────────────────────

function render() {
  const content = document.getElementById("content");
  switch (state.view) {
    case "overview": content.innerHTML = renderOverview(); bindOverview(); break;
    case "pairs":    content.innerHTML = renderPairs();    bindPairs();    break;
    case "ingest":   content.innerHTML = renderIngest();   bindIngest();   break;
    case "training": content.innerHTML = renderTraining(); break;
    case "logs":     content.innerHTML = renderLogs();     bindLogs();     break;
  }
}

// ── Overview ─────────────────────────────────────────────────────────────────

function renderOverview() {
  const m = state.metrics;
  const p = state.processes;
  const w = state.workflows;

  function metricCard(label, value) {
    const val = value === null || value === undefined
      ? `<span class="metric-value loading">—</span>`
      : value === -1
        ? `<span class="metric-value error-val">unavailable</span>`
        : `<span class="metric-value">${value.toLocaleString()}</span>`;
    return `<div class="metric-card">
      <div class="metric-label">${label}</div>
      ${val}
    </div>`;
  }

  const metricsHtml = `
    <div class="metrics-grid">
      ${metricCard("Transcripts Processed", m ? m.transcripts_processed : null)}
      ${metricCard("Transcripts Total", m ? m.transcripts_total : null)}
      ${metricCard("Qdrant Vectors", m ? m.qdrant_vectors : null)}
      ${metricCard("Training Pairs", m ? m.training_pairs : null)}
      ${metricCard("Training Runs", m ? m.training_runs : null)}
    </div>`;

  const synthDetails = m && m.synthetic_details ? m.synthetic_details : [];
  const synthHtml = `
    <div class="section">
      <div class="section-title">Synthetic Transcripts
        <span class="badge badge-info" style="margin-left:8px">${m ? m.synthetic_processed : "—"}/${m ? m.synthetic_total : "—"} processed</span>
      </div>
      ${synthDetails.length === 0
        ? `<div class="empty-state">No synthetic transcripts found.</div>`
        : `<div class="synth-table">
            <div class="synth-header">
              <span>ID</span><span>Title</span><span>Segments</span><span>Status</span>
            </div>
            ${synthDetails.map(s => `
              <div class="synth-row">
                <span class="mono" style="font-size:0.72rem">${escHtml(s.id)}</span>
                <span>${escHtml(s.title)}</span>
                <span>${s.segments}</span>
                <span><span class="badge ${s.processed ? "badge-success" : "badge-warn"}">${s.processed ? "processed" : "pending"}</span></span>
              </div>`).join("")}
          </div>`
      }
    </div>`;

  function processRow(name, defn) {
    if (!defn) return "";
    const running = defn.running;
    const dotClass = running ? "running" : "stopped";
    const btnHtml = running
      ? `<button class="toggle-btn stop-btn" data-action="stop" data-name="${name}">Stop</button>`
      : `<button class="toggle-btn start-btn" data-action="start" data-name="${name}">Start</button>`;
    return `<div class="control-item">
      <div>
        <div class="control-label">
          <span class="status-dot ${dotClass}"></span>${defn.label}
        </div>
        <div class="control-sub">${name}</div>
      </div>
      ${btnHtml}
    </div>`;
  }

  const processesHtml = p
    ? `<div class="controls-grid">
        ${Object.entries(p).map(([k, v]) => processRow(k, v)).join("")}
       </div>`
    : `<div class="empty-state">Loading…</div>`;

  function wfRow(letter, wf) {
    if (!wf) return "";
    const isActive = wf.active === true;
    const dotClass = wf.active === null ? "unknown" : isActive ? "running" : "stopped";
    const btnHtml = wf.active === null
      ? `<span class="badge badge-error">unreachable</span>`
      : isActive
        ? `<button class="toggle-btn stop-btn" data-action="deactivate" data-letter="${letter}">Deactivate</button>`
        : `<button class="toggle-btn start-btn" data-action="activate" data-letter="${letter}">Activate</button>`;
    return `<div class="control-item">
      <div>
        <div class="control-label">
          <span class="status-dot ${dotClass}"></span>Workflow ${letter} — ${wf.name}
        </div>
        <div class="control-sub mono">${wf.id}</div>
      </div>
      ${btnHtml}
    </div>`;
  }

  const workflowsHtml = w
    ? `<div class="controls-grid">
        ${Object.entries(w).map(([k, v]) => wfRow(k, v)).join("")}
       </div>`
    : `<div class="empty-state">Loading…</div>`;

  return `
    <div class="page-header">
      <h1>Pipeline Overview</h1>
      <p>Real-time status of all pipeline components.</p>
    </div>
    ${metricsHtml}
    <div class="section">
      <div class="section-title">Processes</div>
      ${processesHtml}
    </div>
    <div class="section">
      <div class="section-title">n8n Workflows</div>
      ${workflowsHtml}
    </div>
    ${synthHtml}`;
}

function bindOverview() {
  document.querySelectorAll("[data-action=start]").forEach(btn => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await post(`/api/processes/${btn.dataset.name}/start`);
        toast(`${btn.dataset.name} started`, "success");
        await refreshProcesses();
        if (state.view === "overview") render();
      } catch (e) {
        toast(e.message, "error");
        btn.disabled = false;
      }
    });
  });

  document.querySelectorAll("[data-action=stop]").forEach(btn => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await post(`/api/processes/${btn.dataset.name}/stop`);
        toast(`${btn.dataset.name} stopped`, "info");
        await refreshProcesses();
        if (state.view === "overview") render();
      } catch (e) {
        toast(e.message, "error");
        btn.disabled = false;
      }
    });
  });

  document.querySelectorAll("[data-action=activate]").forEach(btn => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await post(`/api/workflows/${btn.dataset.letter}/activate`);
        toast(`Workflow ${btn.dataset.letter} activated`, "success");
        await refreshWorkflows();
        if (state.view === "overview") render();
      } catch (e) {
        toast(e.message, "error");
        btn.disabled = false;
      }
    });
  });

  document.querySelectorAll("[data-action=deactivate]").forEach(btn => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        await post(`/api/workflows/${btn.dataset.letter}/deactivate`);
        toast(`Workflow ${btn.dataset.letter} deactivated`, "info");
        await refreshWorkflows();
        if (state.view === "overview") render();
      } catch (e) {
        toast(e.message, "error");
        btn.disabled = false;
      }
    });
  });
}

// ── Pairs ─────────────────────────────────────────────────────────────────────

function renderPairs() {
  const { total, page, items, query } = state.pairs;
  const pageSize = 20;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  const pairRows = items.length === 0
    ? `<div class="empty-state">No pairs found${query ? " matching your search" : ""}.</div>`
    : items.map(p => `
      <div class="pair-item" data-index="${p.index}">
        <div class="pair-header">
          <span class="pair-index">#${p.index}</span>
          <span class="pair-preview">${escHtml(p.question.slice(0, 120))}</span>
          <div class="pair-actions">
            <button class="btn-sm edit-btn" data-edit="${p.index}">Edit</button>
            <button class="btn-sm del-btn" data-del="${p.index}">Delete</button>
          </div>
          <span class="chevron">▶</span>
        </div>
        <div class="pair-body">
          <div class="pair-field">
            <div class="pair-field-label">Question</div>
            <div class="pair-field-text">${escHtml(p.question)}</div>
          </div>
          <div class="pair-field">
            <div class="pair-field-label">Think</div>
            <div class="pair-field-text think-text">${escHtml(p.think)}</div>
          </div>
          <div class="pair-field">
            <div class="pair-field-label">Answer</div>
            <div class="pair-field-text">${escHtml(p.answer)}</div>
          </div>
        </div>
      </div>`).join("");

  const paginationHtml = `
    <div class="pagination">
      <button class="page-btn" id="prev-page" ${page <= 1 ? "disabled" : ""}>← Prev</button>
      <span class="page-info">Page ${page} of ${totalPages} (${total} pairs)</span>
      <button class="page-btn" id="next-page" ${page >= totalPages ? "disabled" : ""}>Next →</button>
    </div>`;

  return `
    <div class="page-header">
      <h1>CoT Pairs</h1>
      <p>Review and edit the ShareGPT training pairs generated by Workflow B.</p>
    </div>
    <div class="toolbar">
      <input class="search-input" id="pairs-search" placeholder="Search pairs…" value="${escHtml(query)}" />
      <span class="pairs-count">${total} pair${total !== 1 ? "s" : ""}</span>
    </div>
    ${pairRows}
    ${items.length > 0 ? paginationHtml : ""}`;
}

function bindPairs() {
  let searchTimer;
  const searchInput = document.getElementById("pairs-search");
  if (searchInput) {
    searchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.pairs.query = searchInput.value;
        state.pairs.page  = 1;
        loadPairs();
      }, 300);
    });
  }

  document.querySelectorAll(".pair-header").forEach(hdr => {
    hdr.addEventListener("click", e => {
      if (e.target.closest(".pair-actions")) return;
      const body = hdr.nextElementSibling;
      const chevron = hdr.querySelector(".chevron");
      body.classList.toggle("open");
      chevron.style.transform = body.classList.contains("open") ? "rotate(90deg)" : "";
    });
  });

  document.querySelectorAll("[data-edit]").forEach(btn => {
    btn.addEventListener("click", e => {
      e.stopPropagation();
      const idx = parseInt(btn.dataset.edit, 10);
      const pair = state.pairs.items.find(p => p.index === idx);
      if (pair) openEditModal(pair);
    });
  });

  document.querySelectorAll("[data-del]").forEach(btn => {
    btn.addEventListener("click", async e => {
      e.stopPropagation();
      const idx = parseInt(btn.dataset.del, 10);
      if (!confirm(`Delete pair #${idx}? This cannot be undone.`)) return;
      try {
        const result = await del(`/api/pairs/${idx}`);
        toast(`Pair #${idx} deleted (${result.remaining} remaining)`, "info");
        await loadPairs();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  });

  const prev = document.getElementById("prev-page");
  const next = document.getElementById("next-page");
  if (prev) prev.addEventListener("click", () => { state.pairs.page--; loadPairs(); });
  if (next) next.addEventListener("click", () => { state.pairs.page++; loadPairs(); });
}

async function loadPairs() {
  const { page, query } = state.pairs;
  const q = query ? `&q=${encodeURIComponent(query)}` : "";
  try {
    const data = await get(`/api/pairs?page=${page}${q}`);
    state.pairs.total = data.total;
    state.pairs.items = data.items;
    if (state.view === "pairs") render();
  } catch (e) {
    toast(e.message, "error");
  }
}

// ── Edit modal ────────────────────────────────────────────────────────────────

function openEditModal(pair) {
  state.editingPair = pair;
  document.getElementById("modal-pair-idx").textContent = `#${pair.index}`;
  document.getElementById("edit-question").value = pair.question;
  document.getElementById("edit-think").value    = pair.think;
  document.getElementById("edit-answer").value   = pair.answer;
  document.getElementById("edit-modal").classList.remove("hidden");
}

function closeEditModal() {
  document.getElementById("edit-modal").classList.add("hidden");
  state.editingPair = null;
}

document.getElementById("modal-close-btn").addEventListener("click", closeEditModal);
document.getElementById("modal-cancel-btn").addEventListener("click", closeEditModal);
document.getElementById("edit-modal").addEventListener("click", e => {
  if (e.target === e.currentTarget) closeEditModal();
});

document.getElementById("modal-save-btn").addEventListener("click", async () => {
  const p = state.editingPair;
  if (!p) return;
  const btn = document.getElementById("modal-save-btn");
  btn.disabled = true;
  try {
    await put(`/api/pairs/${p.index}`, {
      question: document.getElementById("edit-question").value,
      think:    document.getElementById("edit-think").value,
      answer:   document.getElementById("edit-answer").value,
    });
    toast(`Pair #${p.index} saved`, "success");
    closeEditModal();
    await loadPairs();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
});

// ── Ingest ─────────────────────────────────────────────────────────────────────

function renderIngest() {
  const queue = state.queue;

  const rows = queue.length === 0
    ? `<tr><td colspan="6"><div class="empty-state">Queue is empty.</div></td></tr>`
    : queue.map(e => `
      <tr>
        <td class="url-cell" title="${escHtml(e.url)}">${escHtml(e.url)}</td>
        <td><span class="badge badge-${e.status}">${e.status}</span></td>
        <td class="mono">${e.video_id || "—"}</td>
        <td class="ts-cell">${fmtTs(e.submitted_at)}</td>
        <td class="ts-cell">${e.finished_at ? fmtTs(e.finished_at) : "—"}</td>
        <td class="mono" style="color:var(--error);max-width:200px;overflow:hidden;text-overflow:ellipsis">${escHtml(e.error || "")}</td>
      </tr>`).join("");

  return `
    <div class="page-header">
      <h1>Ingest Queue</h1>
      <p>Submit a YouTube URL to transcribe and add to the pipeline. Bypasses all filters.</p>
    </div>
    <div class="ingest-form">
      <input class="url-input" id="ingest-url" placeholder="https://www.youtube.com/watch?v=..." />
      <button class="btn-primary" id="ingest-submit">Add to Queue</button>
    </div>
    <div class="section-title">Queue</div>
    <div class="card table-wrap">
      <table>
        <thead>
          <tr>
            <th>URL</th><th>Status</th><th>Video ID</th>
            <th>Submitted</th><th>Finished</th><th>Error</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

function bindIngest() {
  const btn = document.getElementById("ingest-submit");
  const input = document.getElementById("ingest-url");

  btn.addEventListener("click", async () => {
    const url = input.value.trim();
    if (!url) { toast("Enter a YouTube URL", "error"); return; }
    if (!/(?:youtube\.com\/watch|youtu\.be\/)/.test(url)) {
      toast("Must be a YouTube URL (youtube.com/watch or youtu.be)", "error");
      return;
    }
    btn.disabled = true;
    try {
      await post("/api/ingest", { url });
      toast("Added to ingest queue", "success");
      input.value = "";
      await refreshQueue();
      if (state.view === "ingest") render();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  input.addEventListener("keydown", e => {
    if (e.key === "Enter") btn.click();
  });
}

// ── Training History ──────────────────────────────────────────────────────────

function renderTraining() {
  const entries = state.history;

  const rows = entries.length === 0
    ? `<tr><td colspan="6"><div class="empty-state">No training runs yet.</div></td></tr>`
    : entries.map(e => `
      <tr>
        <td class="ts-cell">${fmtTs(e.timestamp)}</td>
        <td>${e.pair_count?.toLocaleString() ?? "—"}</td>
        <td>${fmtDuration(e.duration_seconds)}</td>
        <td><span class="badge badge-${e.outcome}">${e.outcome}</span></td>
        <td class="mono" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;font-size:11px">
          ${escHtml(e.gguf_path ? e.gguf_path.split("/").pop() : "—")}
        </td>
        <td>${e.gguf_size_bytes ? fmtBytes(e.gguf_size_bytes) : "—"}</td>
      </tr>`).join("");

  return `
    <div class="page-header">
      <h1>Training History</h1>
      <p>Log of all LLaMA-Factory SFT runs.</p>
    </div>
    <div class="card table-wrap">
      <table>
        <thead>
          <tr>
            <th>Timestamp</th><th>Pairs</th><th>Duration</th>
            <th>Outcome</th><th>GGUF File</th><th>Size</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>`;
}

// ── Logs ─────────────────────────────────────────────────────────────────────

function renderLogs() {
  const { source, lines } = state.logs;

  const sources = [
    { id: "watcher",      label: "Watch & Train" },
    { id: "fetcher",      label: "Video Fetcher" },
    { id: "litellm_proxy",label: "LiteLLM Proxy" },
    { id: "ingest",       label: "Ingest" },
  ];

  const opts = sources.map(s =>
    `<option value="${s.id}" ${s.id === source ? "selected" : ""}>${s.label}</option>`
  ).join("");

  const logHtml = lines.length === 0
    ? "<span style='color:var(--muted)'>No log output yet.</span>"
    : lines.map(line => colorLogLine(escHtml(line))).join("\n");

  return `
    <div class="page-header">
      <h1>Logs</h1>
      <p>Last ${lines.length} lines. Auto-refreshes every 3s.</p>
    </div>
    <div class="log-toolbar">
      <select class="log-select" id="log-source">${opts}</select>
      <button class="log-refresh-btn" id="log-refresh">↻ Refresh</button>
    </div>
    <pre class="log-output" id="log-output">${logHtml}</pre>`;
}

function bindLogs() {
  const sel = document.getElementById("log-source");
  if (sel) {
    sel.addEventListener("change", () => {
      state.logs.source = sel.value;
      state.logs.lines  = [];
      refreshLogs();
    });
  }

  const btn = document.getElementById("log-refresh");
  if (btn) btn.addEventListener("click", refreshLogs);
}

function colorLogLine(line) {
  if (/error|failed|warning/i.test(line)) {
    if (/error|failed/i.test(line)) return `<span class="log-line-err">${line}</span>`;
    return `<span class="log-line-warn">${line}</span>`;
  }
  return `<span class="log-line-info">${line}</span>`;
}

// ── Refresh helpers ────────────────────────────────────────────────────────────

async function refreshMetrics() {
  try { state.metrics = await get("/api/metrics"); } catch (_) {}
}

async function refreshProcesses() {
  try { state.processes = await get("/api/processes"); } catch (_) {}
}

async function refreshWorkflows() {
  try { state.workflows = await get("/api/workflows"); } catch (_) {}
}

async function refreshQueue() {
  try { state.queue = await get("/api/queue"); } catch (_) {}
}

async function refreshHistory() {
  try { state.history = await get("/api/training-history"); } catch (_) {}
}

async function refreshLogs() {
  try {
    const data = await get(`/api/logs/${state.logs.source}`);
    state.logs.lines = data.lines;
    if (state.view === "logs") {
      const out = document.getElementById("log-output");
      if (out) {
        const atBottom = out.scrollHeight - out.scrollTop - out.clientHeight < 40;
        out.innerHTML = data.lines.length === 0
          ? "<span style='color:var(--muted)'>No log output yet.</span>"
          : data.lines.map(l => colorLogLine(escHtml(l))).join("\n");
        if (atBottom) out.scrollTop = out.scrollHeight;
      }
    }
  } catch (_) {}
}

// ── Polling ────────────────────────────────────────────────────────────────────

async function pollOverview() {
  await Promise.all([refreshMetrics(), refreshProcesses(), refreshWorkflows()]);
  if (state.view === "overview") render();
}

function startPolling() {
  // Overview: metrics + processes + workflows every 5s
  state.pollTimer = setInterval(async () => {
    await Promise.all([refreshMetrics(), refreshProcesses(), refreshWorkflows()]);
    if (state.view === "overview") render();
    if (state.view === "ingest") {
      await refreshQueue();
      render();
    }
    if (state.view === "training") {
      await refreshHistory();
      render();
    }
  }, 5000);

  // Logs: every 3s
  state.logTimer = setInterval(async () => {
    if (state.view === "logs") await refreshLogs();
  }, 3000);
}

// ── Formatting helpers ─────────────────────────────────────────────────────────

function escHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtTs(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString("en-US", {
      month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit", hour12: false,
    });
  } catch (_) {
    return iso;
  }
}

function fmtDuration(secs) {
  if (!secs) return "—";
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

function fmtBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

// ── Boot ───────────────────────────────────────────────────────────────────────

async function init() {
  await Promise.all([
    refreshMetrics(),
    refreshProcesses(),
    refreshWorkflows(),
    loadPairs(),
    refreshQueue(),
    refreshHistory(),
    refreshLogs(),
  ]);
  render();
  startPolling();
}

init();
