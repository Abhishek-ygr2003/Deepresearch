const state = {
  projects: [],
  runs: [],
  selected: null,
  activeTab: "report",
  lastEvent: 0,
  lastHealthCheck: 0,
  timer: null,
  details: { sources: [], claims: [], events: [], report: null, telemetry: [] },
};

const $ = (selector) => document.querySelector(selector);
const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
  return body;
}

function toast(message) {
  const node = $("#toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 3000);
}

function dateLabel(value) {
  if (!value) return "Unknown date";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function statusClass(status, workerActive = true) {
  const classes = ["running", "done", "failed", "budget_stopped"].includes(status) ? status : "";
  return status === "running" && !workerActive ? `${classes} external` : classes;
}

function renderProjects() {
  $("#project-count").textContent = state.projects.length;
  $("#project-list").innerHTML = state.projects.map((project) => `
    <div class="project-row">
      <button class="project-item ${state.selected?.project === project.name ? "active" : ""}" data-project="${escapeHTML(project.name)}">
        <span class="project-dot"></span><span class="project-name">${escapeHTML(project.name)}</span>
        <span class="project-runs">${project.runs}</span>
      </button>
      <button class="delete-button" type="button" data-delete-project="${escapeHTML(project.name)}"
        aria-label="Delete workspace ${escapeHTML(project.name)}" title="Delete workspace">×</button>
    </div>`).join("");
  document.querySelectorAll(".project-item").forEach((button) => {
    button.addEventListener("click", () => {
      $("#project-name").value = button.dataset.project;
      $("#active-project").textContent = button.dataset.project;
      const recent = state.runs.find((run) => run.project === button.dataset.project);
      if (recent) selectRun(recent.run_id);
      else $("#question").focus();
    });
  });
  document.querySelectorAll("[data-delete-project]").forEach((button) => {
    button.addEventListener("click", async () => {
      const name = button.dataset.deleteProject;
      if (!window.confirm(`Permanently delete workspace "${name}" and all its local research data? This cannot be undone.`)) return;
      try {
        await api(`/api/projects/${encodeURIComponent(name)}`, { method: "DELETE" });
        if (state.selected?.project === name) clearSelection();
        toast(`Workspace "${name}" deleted`);
        await refreshWorkspace();
      } catch (error) { toast(error.message); }
    });
  });
}

function renderRuns() {
  $("#run-count").textContent = `${state.runs.length} ${state.runs.length === 1 ? "run" : "runs"}`;
  $("#stop-all-button").classList.toggle("hidden", !state.runs.some((run) => run.status === "running"));
  $("#empty-state").classList.toggle("hidden", state.runs.length > 0);
  $("#run-list").innerHTML = state.runs.map((run) => `
    <div class="run-card ${state.selected?.run_id === run.run_id ? "selected" : ""}">
      <button class="run-card-select" data-run="${escapeHTML(run.run_id)}">
        <span class="run-card-question">${escapeHTML(run.question)}</span>
      </button>
      <span class="run-card-project">${escapeHTML(run.project)}</span>
      <span class="status-pill ${statusClass(run.status, run.worker_active)}">${escapeHTML(run.status === "running" && !run.worker_active ? "RUNNING · PROCESS UNKNOWN" : run.status.replaceAll("_", " ").toUpperCase())}</span>
      <span class="run-card-date">${escapeHTML(dateLabel(run.created_at))}</span>
      <button class="delete-button" type="button" data-delete-run="${escapeHTML(run.run_id)}"
        aria-label="Delete search ${escapeHTML(run.question)}" title="Delete this search">×</button>
    </div>`).join("");
  document.querySelectorAll(".run-card-select").forEach((button) => {
    button.addEventListener("click", () => selectRun(button.dataset.run));
  });
  document.querySelectorAll("[data-delete-run]").forEach((button) => {
    button.addEventListener("click", async () => {
      const run = state.runs.find((item) => item.run_id === button.dataset.deleteRun);
      if (!run || !window.confirm(`Permanently delete this search and its run report?\n\n${run.question}\n\nShared workspace sources will be kept.`)) return;
      try {
        await api(`/api/runs/${encodeURIComponent(run.run_id)}`, { method: "DELETE" });
        if (state.selected?.run_id === run.run_id) clearSelection();
        toast("Search deleted");
        await refreshWorkspace();
      } catch (error) { toast(error.message); }
    });
  });
}

function clearSelection() {
  state.selected = null;
  state.details = { sources: [], claims: [], events: [], report: null, telemetry: [] };
  $("#run-detail").classList.add("hidden");
  $("#active-project").textContent = "Overview";
}

function providerLabel(backend) {
  const labels = {
    lmstudio: "LM Studio",
    ollama: "Ollama",
    vllm: "vLLM",
    openai: "OpenAI",
    openrouter: "OpenRouter",
  };
  return labels[backend] || "Model server";
}

function renderHealth(result) {
  const connected = Boolean(result.lm_studio?.ok);
  const provider = providerLabel(result.backend);
  const label = connected ? `${provider} connected` : `${provider} offline`;
  $("#model-health").classList.toggle("offline", !connected);
  $("#model-health").innerHTML = `<span class="health-dot"></span><span>${label}</span>`;
  $("#model-health").title = result.base_url || "";
  $("#system-state").textContent = connected ? "ONLINE" : "OFFLINE";
  $("#system-state").classList.toggle("offline", !connected);
  const providerName = $("#system-provider");
  if (providerName) providerName.textContent = provider;
  if (!connected && result.lm_studio?.error) $("#model-health").title = result.lm_studio.error;
}

async function refreshWorkspace() {
  try {
    const calls = [api("/api/projects"), api("/api/runs")];
    const shouldCheckHealth = Date.now() - state.lastHealthCheck > 30000;
    if (shouldCheckHealth) calls.push(api("/api/health"));
    const [projects, runs, health] = await Promise.all(calls);
    state.projects = projects;
    state.runs = runs;
    renderProjects();
    renderRuns();
    if (health) {
      state.lastHealthCheck = Date.now();
      renderHealth(health);
    }
    if (state.selected) await refreshSelected();
  } catch (error) {
    toast(error.message);
  }
}

function renderPhases(phase, status) {
  const phases = [["p0", "Intake"], ["p1", "Plan"], ["p2", "Search"], ["p3", "Fetch"], ["p4", "Digest"], ["p5", "Verify"], ["p6", "Synthesize"]];
  const current = phases.findIndex(([id]) => id === phase);
  $("#phase-track").innerHTML = phases.map(([id], index) => {
    const klass = status === "done" || index < current ? "done" : index === current ? "current" : "";
    return `<span class="phase-step ${klass}" title="${id.toUpperCase()} ${phases[index][1]}"></span>`;
  }).join("");
  const item = phases.find(([id]) => id === phase);
  $("#phase-label").textContent = status === "done" ? "Research complete" : status === "failed" ? "Run failed" : item ? `${item[1]} evidence` : "Preparing run";
}

function renderMetrics(run) {
  const counts = run.counts || {};
  const pages = counts.pages || {};
  const totals = counts.totals || {};
  const metrics = [
    [pages.fetched || 0, "Sources captured"],
    [counts.chunks || 0, "Evidence chunks"],
    [counts.claims || 0, "Verified claims"],
    [(totals.in || 0) + (totals.out || 0), "Tokens used"],
  ];
  $("#metric-grid").innerHTML = metrics.map(([value, label]) => `
    <div class="metric"><strong>${Number(value).toLocaleString()}</strong><span>${label}</span></div>`).join("");
  const budget = run.budget || {};
  const percent = Math.max(0, Math.min(100, Number(budget.ratio || 0) * 100));
  $("#budget-progress").style.width = `${percent}%`;
  $("#budget-label").textContent = `${percent.toFixed(0)}% used · ${budget.elapsed_min || 0} min · ${Number(budget.tokens_in || 0) + Number(budget.tokens_out || 0)} tokens`;
}

function renderDetail(run) {
  state.selected = run;
  $("#run-detail").classList.remove("hidden");
  $("#active-project").textContent = run.project;
  $("#detail-question").textContent = run.question;
  $("#detail-meta").textContent = `${run.run_id} · ${run.project} · started ${dateLabel(run.created_at)}`;
  $("#run-status").textContent = run.status === "running" && !run.worker_active
    ? "RUNNING · PROCESS UNKNOWN" : run.status.replaceAll("_", " ").toUpperCase();
  $("#run-status").className = `status-pill ${statusClass(run.status, run.worker_active)}`;
  $("#stop-button").classList.toggle("hidden", run.status !== "running");
  $("#resume-button").classList.toggle("hidden", !["stopped", "budget_stopped", "failed"].includes(run.status));
  renderPhases(run.phase, run.status);
  renderMetrics(run);
  $("#source-tab-count").textContent = state.details.sources.length;
  $("#claim-tab-count").textContent = state.details.claims.length;
  renderTab();
  renderRuns();
  renderProjects();
}

async function refreshSelected() {
  const id = state.selected?.run_id;
  if (!id) return;
  try {
    const [run, sources, claims, report, newEvents, telemetry] = await Promise.all([
      api(`/api/runs/${encodeURIComponent(id)}`),
      api(`/api/runs/${encodeURIComponent(id)}/sources`),
      api(`/api/runs/${encodeURIComponent(id)}/claims`),
      api(`/api/runs/${encodeURIComponent(id)}/report`),
      api(`/api/runs/${encodeURIComponent(id)}/events?after=${state.lastEvent}`),
      api(`/api/runs/${encodeURIComponent(id)}/telemetry`),
    ]);
    const events = [...state.details.events, ...newEvents].slice(-1000);
    state.details = { sources, claims, report, events, telemetry };
    if (newEvents.length) state.lastEvent = newEvents[newEvents.length - 1].id;
    renderDetail(run);
    if (run.status === "running") {
      if (!state.timer) state.timer = window.setInterval(refreshWorkspace, 3500);
    } else if (state.timer) {
      window.clearInterval(state.timer);
      state.timer = null;
    }
  } catch (error) {
    toast(error.message);
  }
}

async function selectRun(runId) {
  try {
    const run = await api(`/api/runs/${encodeURIComponent(runId)}`);
    state.selected = run;
    state.activeTab = "report";
    state.lastEvent = 0;
    state.details = { sources: [], claims: [], events: [], report: null, telemetry: [] };
    await refreshSelected();
    $("#run-detail").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    toast(error.message);
  }
}

function markdownInline(value) {
  let text = escapeHTML(value);
  text = text.replace(/`([^`]+)`/g, "<code>$1</code>");
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return text;
}

function renderMarkdown(markdown) {
  if (!markdown) return '<div class="report-placeholder">The cited report will appear here when synthesis completes.</div>';
  const lines = markdown.split(/\r?\n/);
  let html = "";
  let paragraph = [];
  let list = [];
  let table = [];
  const flushParagraph = () => {
    if (paragraph.length) html += `<p>${paragraph.map(markdownInline).join("<br>")}</p>`;
    paragraph = [];
  };
  const flushList = () => {
    if (list.length) html += `<ul>${list.map((line) => `<li>${markdownInline(line.replace(/^\s*[-*]\s+/, ""))}</li>`).join("")}</ul>`;
    list = [];
  };
  const flushTable = () => {
    if (table.length) {
      const rows = table.filter((line) => !/^\|?\s*:?-{3,}/.test(line));
      const cells = rows.map((row) => row.replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim()));
      html += `<table>${cells.map((row, i) => `<tr>${row.map((cell) => i === 0 ? `<th>${markdownInline(cell)}</th>` : `<td>${markdownInline(cell)}</td>`).join("")}</tr>`).join("")}</table>`;
    }
    table = [];
  };
  for (const line of lines) {
    const heading = line.match(/^(#{1,3})\s+(.+)/);
    if (heading) {
      flushParagraph(); flushList(); flushTable();
      const level = Math.min(3, heading[1].length);
      html += `<h${level}>${markdownInline(heading[2])}</h${level}>`;
    } else if (/^\s*\|.*\|\s*$/.test(line)) {
      flushParagraph(); flushList(); table.push(line.trim());
    } else if (/^\s*[-*]\s+/.test(line)) {
      flushParagraph(); flushTable(); list.push(line);
    } else if (/^\s*>\s?/.test(line)) {
      flushParagraph(); flushList(); flushTable();
      html += `<blockquote>${markdownInline(line.replace(/^\s*>\s?/, ""))}</blockquote>`;
    } else if (!line.trim()) {
      flushParagraph(); flushList(); flushTable();
    } else {
      flushList(); flushTable(); paragraph.push(line);
    }
  }
  flushParagraph(); flushList(); flushTable();
  return html;
}

function renderReport() {
  const report = state.details.report?.report;
  if (report) {
    const id = encodeURIComponent(state.selected?.run_id || "");
    return `<div class="report-toolbar"><strong>Download report</strong>
      <a class="secondary-button" href="/api/runs/${id}/export/pdf">PDF</a>
      <a class="secondary-button" href="/api/runs/${id}/export/docx">DOCX</a>
      <a class="secondary-button" href="/api/runs/${id}/export/pptx">PPTX</a>
    </div><article class="report-view">${renderMarkdown(report)}</article>`;
  }
  const coverage = state.details.report?.coverage;
  if (coverage) return `<div class="eyebrow">NO SYNTHESIZED REPORT · RUN COVERAGE</div><article class="report-view">${renderMarkdown(coverage)}</article>`;
  return '<div class="report-placeholder">The cited report will appear here after synthesis completes.</div>';
}

function renderSources() {
  const sources = state.details.sources || [];
  if (!sources.length) return '<div class="report-placeholder">Sources appear as search results are collected.</div>';
  return `<div class="source-list">${sources.map((source) => `
    <section class="source-card">
      <div class="source-top"><div>
        <a class="source-title" href="${escapeHTML(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(source.title || source.domain || source.url)}</a>
        <span class="source-url">${escapeHTML(source.url)}</span>
      </div><span class="mini-tag">TIER ${escapeHTML(source.tier ?? "?")}</span></div>
      <div class="source-stats"><span>Rank ${escapeHTML(source.rank ?? "—")}</span><span>${escapeHTML(source.state)}</span><span>${Number(source.chars || 0).toLocaleString()} chars</span><span>${source.claims} claims</span><span>Captured ${escapeHTML(source.fetched_at || "not yet")}</span></div>
      ${source.sha ? `<div class="source-stats"><span>HTML snapshot SHA-256: ${escapeHTML(source.sha)}</span></div>` : ""}
    </section>`).join("")}</div>`;
}

function renderClaims() {
  const claims = state.details.claims || [];
  if (!claims.length) return '<div class="report-placeholder">Claim cards will appear after the evidence verification stage.</div>';
  return `<div class="claim-list">${claims.map((claim) => `
    <section class="claim-card">
      <div class="claim-top"><span class="mini-tag">${escapeHTML(claim.evidence_id)}</span><span class="status-pill ${claim.status === "verified" ? "done" : ""}">${escapeHTML(claim.status || "pending")}</span></div>
      <p class="claim-statement">${escapeHTML(claim.subject)} ${escapeHTML(claim.predicate)} ${escapeHTML(claim.object)}</p>
      ${claim.quote ? `<blockquote class="claim-quote">${escapeHTML(claim.quote)}</blockquote>` : ""}
      <div class="claim-meta"><span>${escapeHTML(claim.title || claim.domain || "Unknown source")}</span><span>Confidence ${Math.round(Number(claim.confidence || 0) * 100)}%</span><span>${claim.contested ? "Contested" : "Not contested"}</span><span>Chunk ${escapeHTML(claim.chunk_index ?? "—")}</span></div>
      ${claim.verify_note ? `<div class="claim-meta">Verifier: ${escapeHTML(claim.verify_note)}</div>` : ""}
      ${claim.url ? `<a class="source-url" href="${escapeHTML(claim.url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(claim.url)}</a>` : ""}
    </section>`).join("")}</div>`;
}

function renderTimeline() {
  const events = state.details.events || [];
  const telemetry = state.details.telemetry || [];
  const modelTable = telemetry.length ? `<h3>Model and fetch activity</h3><div class="report-view"><table>
    <tr><th>Phase</th><th>Kind</th><th>Model</th><th>Calls</th><th>Tokens in/out</th><th>Time</th><th>Failures</th></tr>
    ${telemetry.map((item) => `<tr><td>${escapeHTML(item.phase || "—")}</td><td>${escapeHTML(item.kind)}</td><td>${escapeHTML(item.model || "fetch")}</td><td>${item.calls}</td><td>${Number(item.input_tokens || 0).toLocaleString()} / ${Number(item.output_tokens || 0).toLocaleString()}</td><td>${(Number(item.wall_ms || 0) / 1000).toFixed(1)}s</td><td>${item.failures || 0}</td></tr>`).join("")}</table></div>` : "";
  if (!events.length && !telemetry.length) return '<div class="report-placeholder">Run events and phase timing will appear here.</div>';
  return `${modelTable}<h3>Run events</h3><div class="event-list">${[...events].reverse().map((event) => `
    <div class="event-card"><span class="event-time">${escapeHTML(new Date(event.ts).toLocaleTimeString())}</span>
      <span class="event-kind">${escapeHTML(event.phase || event.kind)}${event.duration_ms ? ` · ${event.duration_ms}ms` : ""}</span>
      <span class="event-message">${escapeHTML(event.message)}</span></div>`).join("")}</div>`;
}

function renderGraph() {
  const id = encodeURIComponent(state.selected?.run_id || "");
  return `<div class="graph-toolbar"><div><strong>Claim relationship map</strong><span>Explore linked entities in the generated SVG</span></div>
    <a class="secondary-button" href="/api/runs/${id}/graph.graphml" download>Download GraphML</a></div>
    <div class="graph-canvas"><img id="graph-preview" src="/api/runs/${id}/graph.svg" alt="Knowledge graph for this research run"></div>
    <div id="graph-empty" class="report-placeholder hidden">No graph export is available for this run yet.</div>`;
}

function renderEvaluation() {
  const report = state.details.report?.evaluation;
  const evaluation = report?.evaluations?.[0];
  if (!evaluation) return '<div class="report-placeholder">No benchmark result for this run yet. Add a reviewed case to evals/benchmark.jsonl, then run <code>dr evaluate &lt;run-id&gt;</code>.</div>';
  const metrics = [
    [evaluation.retrieval.source_recall, "Source recall"],
    [evaluation.retrieval.mrr, "MRR"],
    [evaluation.retrieval.ndcg, "nDCG"],
    [evaluation.claims.f1, "Claim F1"],
    [evaluation.claims.citation_quote_integrity, "Quote integrity"],
  ].filter(([value]) => value !== null);
  return `<div class="evaluation-grid">${metrics.map(([value, label]) => `<div class="eval-card"><strong>${value === null ? "—" : `${(Number(value) * 100).toFixed(0)}%`}</strong><span>${escapeHTML(label)}</span></div>`).join("")}</div>
    <p class="eval-note">Case ${escapeHTML(evaluation.benchmark_id)} · ${evaluation.claims.matched_claims} of ${evaluation.claims.expected_claims} labelled claims matched. The evaluator is deterministic; curate and review benchmark labels.</p>`;
}

function renderTab() {
  document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.tab === state.activeTab));
  const renderers = {
    report: renderReport, sources: renderSources, evidence: renderClaims,
    graph: renderGraph, timeline: renderTimeline, evaluation: renderEvaluation,
  };
  $("#tab-panel").innerHTML = renderers[state.activeTab]();
  if (state.activeTab === "graph") {
    $("#graph-preview").addEventListener("error", () => {
      $("#graph-preview").classList.add("hidden");
      $("#graph-empty").classList.remove("hidden");
    }, { once: true });
  }
}

$("#research-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#start-button");
  const error = $("#form-error");
  button.disabled = true;
  error.textContent = "";
  try {
    const result = await api("/api/runs", {
      method: "POST",
      body: JSON.stringify({ question: $("#question").value, project: $("#project-name").value }),
    });
    $("#question").value = "";
    toast("Research run started");
    await refreshWorkspace();
    await selectRun(result.run_id);
  } catch (err) {
    error.textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

$("#refresh-button").addEventListener("click", refreshWorkspace);
$("#stop-all-button").addEventListener("click", async () => {
  if (!window.confirm("Stop all running searches? Active searches will stop at their next checkpoint; unowned stale runs will be marked stopped.")) return;
  try {
    const result = await api("/api/runs/stop-all", { method: "POST" });
    toast(`Stop requested for ${result.stop_requested}; marked ${result.marked_stopped} stale run(s) stopped`);
    await refreshWorkspace();
  } catch (error) { toast(error.message); }
});
$("#stop-button").addEventListener("click", async () => {
  try {
    const result = await api(`/api/runs/${encodeURIComponent(state.selected.run_id)}/stop`, { method: "POST" });
    toast(result.status === "stopped" ? "Run marked stopped" : "Stop requested; it will be honored at the next checkpoint");
    await refreshSelected();
  } catch (error) { toast(error.message); }
});
$("#resume-button").addEventListener("click", async () => {
  try {
    await api(`/api/runs/${encodeURIComponent(state.selected.run_id)}/resume`, { method: "POST" });
    toast("Run resumed");
    await refreshWorkspace();
  } catch (error) { toast(error.message); }
});
document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => { state.activeTab = tab.dataset.tab; renderTab(); });
});

refreshWorkspace();
