import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.stremio import meta_for

router = APIRouter()
CATALOG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class CatalogPayload(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=80)
    media_type: str = "movie"
    keywords: str = ""
    chat_ids: str = ""
    sort_by: str = "release_desc"
    source: str = "both"
    use_imdb_id: bool = True
    enabled: bool = True
    position: int = 0


class ReorderItem(BaseModel):
    media_type: str
    id: str


ADMIN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Telegram Stremio Catalogs</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0a0a0a; --surface: #121212; --surface-2: #191919; --border: #262626;
    --border-strong: #3a3a3a; --text: #f5f5f5; --muted: #8e8e93;
    --accent: #e50914; --ok: #22c55e; --danger: #ef4444;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text); min-height: 100vh;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    line-height: 1.45; -webkit-font-smoothing: antialiased;
  }
  .topbar {
    position: sticky; top: 0; z-index: 40;
    background: rgba(10, 10, 10, 0.92); border-bottom: 1px solid var(--border);
  }
  .topbar-in {
    max-width: 1200px; margin: 0 auto; padding: 12px 20px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .mark {
    width: 28px; height: 28px; border-radius: 6px; background: var(--accent);
    display: grid; place-items: center; font-weight: 800; font-size: 0.78rem; color: #fff;
  }
  .brand h1 { margin: 0; font-size: 1rem; font-weight: 600; letter-spacing: -0.01em; }
  .top-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .status-dot {
    display: inline-flex; align-items: center; gap: 7px; padding: 5px 10px;
    border-radius: 6px; background: var(--surface); border: 1px solid var(--border);
    font-size: 0.78rem; color: var(--muted);
  }
  .dot { width: 7px; height: 7px; border-radius: 50%; background: var(--ok); }
  .dot.off { background: var(--danger); }

  .wrap { max-width: 1200px; margin: 0 auto; padding: 24px 20px 64px; }
  .stats-bar {
    display: grid; grid-template-columns: repeat(4, 1fr);
    background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
    margin-bottom: 20px; overflow: hidden;
  }
  .stat { padding: 14px 16px; border-right: 1px solid var(--border); }
  .stat:last-child { border-right: 0; }
  .stat-lbl { font-size: 0.74rem; color: var(--muted); margin-bottom: 4px; }
  .stat-val { font-size: 1.35rem; font-weight: 600; font-variant-numeric: tabular-nums; }

  .section {
    background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
    padding: 18px; margin-bottom: 20px;
  }
  .section-head {
    display: flex; justify-content: space-between; align-items: center;
    gap: 10px; flex-wrap: wrap; margin-bottom: 14px;
  }
  .section-head h2, .section-head h3 {
    margin: 0; font-size: 0.96rem; font-weight: 600; letter-spacing: -0.01em;
  }
  .sub { color: var(--muted); font-size: 0.84rem; margin: 0; }
  .row { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }

  .url-box {
    flex: 1; min-width: 220px; padding: 9px 12px; border-radius: 6px;
    border: 1px solid var(--border); background: var(--bg); color: var(--text);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.83rem;
  }
  button, a.btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    background: var(--text); color: #0a0a0a; border: 1px solid var(--text);
    border-radius: 6px; padding: 8px 14px; min-height: 36px; font-weight: 600;
    cursor: pointer; font-size: 0.84rem; text-decoration: none;
    transition: background 0.12s, border-color 0.12s;
  }
  button:hover, a.btn:hover { background: #e2e2e2; border-color: #e2e2e2; }
  button:disabled { opacity: 0.35; cursor: not-allowed; }
  button.sec, a.btn.sec {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
  }
  button.sec:hover, a.btn.sec:hover { background: #222222; border-color: var(--border-strong); }
  button.del {
    background: transparent; color: #f87171; border: 1px solid #3f1d1d;
  }
  button.del:hover { background: #2a1212; border-color: #7f1d1d; }
  button.chip {
    background: transparent; color: var(--muted); border: 1px solid var(--border);
    padding: 5px 11px; min-height: 30px; font-size: 0.78rem; font-weight: 500;
  }
  button.chip:hover { color: var(--text); border-color: var(--border-strong); }
  button.sm { padding: 5px 10px; min-height: 30px; font-size: 0.78rem; }

  label {
    display: block; font-size: 0.78rem; color: var(--muted);
    margin-bottom: 5px; font-weight: 500;
  }
  input[type=text], input[type=number], select {
    width: 100%; padding: 8px 10px; min-height: 38px; border-radius: 6px;
    border: 1px solid var(--border); background: var(--bg); color: var(--text);
    font-size: 0.9rem; outline: none; transition: border-color 0.12s;
  }
  input[type=text]:focus, input[type=number]:focus, select:focus {
    border-color: var(--border-strong);
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
  .presets { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
  .presets span { font-size: 0.78rem; color: var(--muted); margin-right: 4px; }
  .checks { display: flex; gap: 20px; flex-wrap: wrap; margin: 14px 0; }
  .switch-lbl {
    display: inline-flex; align-items: center; gap: 9px; color: var(--text);
    margin: 0; cursor: pointer; font-size: 0.85rem;
  }
  .switch-lbl input {
    appearance: none; -webkit-appearance: none; width: 36px; height: 20px;
    background: #2a2a2a; border-radius: 999px; position: relative; cursor: pointer;
    border: 1px solid var(--border-strong); transition: background 0.15s; flex-shrink: 0;
  }
  .switch-lbl input::after {
    content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px;
    border-radius: 50%; background: #a1a1aa; transition: transform 0.15s, background 0.15s;
  }
  .switch-lbl input:checked { background: var(--accent); border-color: var(--accent); }
  .switch-lbl input:checked::after { transform: translateX(16px); background: #fff; }

  .table-wrap { width: 100%; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
  th, td {
    text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }
  th {
    color: var(--muted); font-weight: 500; font-size: 0.75rem;
    text-transform: uppercase; letter-spacing: 0.04em;
  }
  tbody tr:hover { background: rgba(255, 255, 255, 0.02); }
  .badge {
    display: inline-block; padding: 2px 7px; border-radius: 4px;
    font-size: 0.73rem; font-weight: 500; background: var(--surface-2);
    border: 1px solid var(--border); color: var(--muted);
  }
  .badge.ok { color: #4ade80; border-color: #14532d; background: #052e16; }
  .badge.off { color: #f87171; border-color: #450a0a; background: #1f0909; }
  .badge.imdb { color: #facc15; border-color: #422006; background: #1a1203; }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .drag-handle {
    cursor: grab; color: var(--muted); user-select: none;
    font-size: 1rem; padding: 2px 5px; display: inline-block;
  }
  .drag-handle:active { cursor: grabbing; }
  tr.dragging { opacity: 0.4; }
  tr.drag-over { outline: 1px dashed var(--text); outline-offset: -2px; }
  .kw {
    max-width: 190px; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; color: var(--muted);
  }

  .shelf-tabs {
    display: flex; gap: 6px; overflow-x: auto; padding-bottom: 8px;
    margin-bottom: 14px; border-bottom: 1px solid var(--border);
  }
  .shelf-tab {
    white-space: nowrap; border-radius: 6px; padding: 6px 12px; min-height: 32px;
    font-size: 0.8rem; font-weight: 500; background: transparent; color: var(--muted);
    border: 1px solid transparent;
  }
  .shelf-tab:hover {
    color: var(--text); background: var(--surface-2); border-color: var(--border);
  }
  .shelf-tab.active {
    background: var(--text); color: #0a0a0a; border-color: var(--text); font-weight: 600;
  }
  .poster-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(145px, 1fr)); gap: 14px;
  }
  .poster-item { display: flex; flex-direction: column; gap: 6px; }
  .poster-box {
    position: relative; border-radius: 6px; overflow: hidden; background: var(--surface-2);
    border: 1px solid var(--border); aspect-ratio: 2 / 3;
    transition: border-color 0.15s, transform 0.15s;
  }
  .poster-item:hover .poster-box {
    border-color: var(--border-strong); transform: translateY(-2px);
  }
  .poster-box img { width: 100%; height: 100%; object-fit: cover; display: block; }
  .poster-fallback {
    width: 100%; height: 100%; padding: 12px; display: flex; align-items: center;
    justify-content: center; text-align: center; font-weight: 600; font-size: 0.82rem;
    color: var(--muted); background: var(--surface-2);
  }
  .poster-rate {
    position: absolute; top: 6px; right: 6px; padding: 2px 6px; border-radius: 4px;
    font-size: 0.7rem; font-weight: 600; background: rgba(10, 10, 10, 0.84);
    color: #facc15; border: 1px solid rgba(255, 255, 255, 0.1);
  }
  .poster-title {
    font-weight: 600; font-size: 0.82rem; line-height: 1.25; color: var(--text);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .poster-meta {
    display: flex; justify-content: space-between; align-items: center;
    font-size: 0.72rem; color: var(--muted); gap: 6px;
  }
  .toast {
    position: fixed; bottom: 18px; right: 18px; z-index: 60;
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border-strong);
    padding: 9px 14px; border-radius: 6px; font-size: 0.83rem; font-weight: 500;
    display: none;
  }
  .err { font-size: 0.84rem; color: #f87171; margin-top: 8px; }

  @media (max-width: 760px) {
    .topbar-in { padding: 10px 14px; }
    .wrap { padding: 14px 12px 64px; }
    .section { padding: 14px 12px; }
    .stats-bar { grid-template-columns: repeat(2, 1fr); }
    .stat:nth-child(2) { border-right: 0; }
    .stat:nth-child(1), .stat:nth-child(2) { border-bottom: 1px solid var(--border); }
    input[type=text], input[type=number], select { font-size: 16px; }
    .poster-grid { grid-template-columns: repeat(3, 1fr); gap: 10px; }
    table, thead, tbody, th, td, tr { display: block; }
    thead { display: none; }
    tbody tr {
      background: var(--bg); border: 1px solid var(--border);
      border-radius: 6px; padding: 10px 12px; margin-bottom: 10px;
    }
    tbody td {
      display: flex; justify-content: space-between; align-items: center;
      gap: 10px; padding: 6px 0; border-bottom: 1px solid #1c1c1c;
    }
    tbody td:last-child { border-bottom: 0; padding-top: 10px; }
    tbody td::before {
      content: attr(data-label); font-size: 0.72rem; color: var(--muted);
      font-weight: 500; text-transform: uppercase; flex-shrink: 0;
    }
    tbody td.actions::before { display: none; }
    tbody td.actions { width: 100%; justify-content: stretch; }
    tbody td.actions button { flex: 1; min-height: 36px; }
    .kw { max-width: 60%; text-align: right; }
  }
  @media (max-width: 480px) {
    .poster-grid { grid-template-columns: repeat(2, 1fr); }
  }
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-in">
    <div class="brand">
      <div class="mark">TS</div>
      <h1>Telegram Stremio Catalogs</h1>
    </div>
    <div class="top-actions">
      <span class="status-dot">
        <span id="connDot" class="dot"></span>
        <span id="connText">Connecting</span>
      </span>
      <button type="button" class="sm" onclick="copyUrl()">Copy Addon URL</button>
    </div>
  </div>
</header>

<div class="wrap">
  <div class="stats-bar">
    <div class="stat">
      <div class="stat-lbl">Indexed Media</div>
      <div class="stat-val" id="statFiles">-</div>
    </div>
    <div class="stat">
      <div class="stat-lbl">Active Catalogs</div>
      <div class="stat-val"><span id="statEnabled">0</span> / <span id="statTotal">0</span></div>
    </div>
    <div class="stat">
      <div class="stat-lbl">Telegram Chats</div>
      <div class="stat-val" id="statChats">0</div>
    </div>
    <div class="stat">
      <div class="stat-lbl">Live Search</div>
      <div class="stat-val" id="statLive">-</div>
    </div>
  </div>

  <div class="section">
    <div class="section-head">
      <h3>Addon Manifest URL</h3>
      <a id="manifestLink" class="btn sec sm" href="manifest.json" target="_blank">View JSON</a>
    </div>
    <div class="row">
      <input id="addonUrl" class="url-box" type="text" readonly>
      <button type="button" onclick="copyUrl()">Copy URL</button>
    </div>
  </div>

  <div class="section" id="shelfCard">
    <div class="section-head">
      <h3 id="previewTitle">Catalog Preview</h3>
      <span class="sub">Select a catalog to inspect items</span>
    </div>
    <div class="shelf-tabs" id="shelfTabs"></div>
    <div class="poster-grid" id="previewList"></div>
  </div>

  <div class="section">
    <div class="section-head">
      <h3 id="formTitle">Add / Edit Catalog</h3>
      <button type="button" class="sec sm" onclick="resetForm()">Clear</button>
    </div>
    <div class="presets">
      <span>Presets:</span>
      <button type="button" class="chip"
        onclick="fillPreset('malayalam','Malayalam Movies','malayalam,mal')">+ Malayalam</button>
      <button type="button" class="chip"
        onclick="fillPreset('tamil','Tamil Movies','tamil,tam')">+ Tamil</button>
      <button type="button" class="chip"
        onclick="fillPreset('hindi','Hindi Movies','hindi,hin')">+ Hindi</button>
      <button type="button" class="chip"
        onclick="fillPreset('telugu','Telugu Movies','telugu,tel')">+ Telugu</button>
      <button type="button" class="chip"
        onclick="fillPreset('kannada','Kannada Movies','kannada,kan')">+ Kannada</button>
      <button type="button" class="chip"
        onclick="fillPreset('latest-ott','Latest OTT Movies','web-dl,webrip,ott,amzn,nf')"
        >+ Latest OTT</button>
    </div>
    <form id="catForm" onsubmit="saveCatalog(event)">
      <div class="grid">
        <div>
          <label>Catalog ID (slug)</label>
          <input id="fId" type="text" placeholder="e.g. malayalam, tamil, latest-ott" required>
        </div>
        <div>
          <label>Display Name</label>
          <input id="fName" type="text" placeholder="e.g. Malayalam Movies" required>
        </div>
        <div>
          <label>Media Type</label>
          <select id="fType">
            <option value="movie">movie</option>
            <option value="series">series</option>
          </select>
        </div>
        <div>
          <label>Sort Order</label>
          <select id="fSort">
            <option value="release_desc">Latest Released (IMDb / Year DESC)</option>
            <option value="posted_at">Latest Posted in Telegram (DESC)</option>
          </select>
        </div>
        <div>
          <label>Catalog Source</label>
          <select id="fSource">
            <option value="both">Both (Telegram + IMDb)</option>
            <option value="imdb">IMDb / TMDB Only</option>
            <option value="telegram">Telegram Only</option>
          </select>
        </div>
        <div>
          <label>Keywords / Language (comma-separated, blank = all)</label>
          <input id="fKeywords" type="text" placeholder="malayalam,mal">
        </div>
        <div>
          <label>Telegram Chat IDs (comma-separated, blank = all)</label>
          <input id="fChats" type="text" placeholder="-1001234567890">
        </div>
        <div>
          <label>Order Position</label>
          <input id="fPos" type="number" value="0">
        </div>
      </div>
      <div class="checks">
        <label class="switch-lbl">
          <input id="fImdb" type="checkbox" checked>
          Use IMDb ID (tt...) so every Stremio addon can retrieve streams
        </label>
        <label class="switch-lbl">
          <input id="fEnabled" type="checkbox" checked> Enabled
        </label>
      </div>
      <div class="row">
        <button type="submit">Save Catalog</button>
      </div>
      <div id="errMsg" class="err"></div>
      <div id="chatsHint" class="sub" style="margin-top:10px"></div>
    </form>
  </div>

  <div class="section">
    <div class="section-head">
      <h3>Configured Catalogs</h3>
      <span class="sub">Drag rows or use ↑ / ↓ to reorder</span>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Order</th><th>Name</th><th>ID / Type</th><th>Source</th><th>Keywords</th>
            <th>Sort</th><th>IMDb</th><th>Status</th><th>Actions</th>
          </tr>
        </thead>
        <tbody id="catRows"></tbody>
      </table>
    </div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
const base = window.location.pathname.replace(/\\/(admin)?$/, "");
let state = { catalogs: [], allowed_chats: [] };
let activePreview = null;
let toastTimer = null;

function notify(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.display = "none"; }, 2200);
}

async function loadHealth() {
  try {
    const res = await fetch(base + "/health");
    if (!res.ok) return;
    const h = await res.json();
    const ok = h.status === "ok";
    document.getElementById("connDot").className = ok ? "dot" : "dot off";
    document.getElementById("connText").textContent = ok ? "Connected" : "Disconnected";
    document.getElementById("statFiles").textContent = h.indexed_files ?? 0;
    document.getElementById("statLive").textContent = h.live_search ? "On" : "Off";
  } catch (_) {}
}

async function load() {
  const res = await fetch(base + "/api/catalogs");
  state = await res.json();
  document.getElementById("addonUrl").value = state.addon_url;
  document.getElementById("manifestLink").href = base + "/manifest.json";
  document.getElementById("statTotal").textContent = state.catalogs.length;
  document.getElementById("statEnabled").textContent =
    state.catalogs.filter(c => c.enabled).length;
  document.getElementById("statChats").textContent = state.allowed_chats.length;
  document.getElementById("chatsHint").textContent =
    "Allowed chat IDs: " + (state.allowed_chats.length ? state.allowed_chats.join(", ") : "none");

  const tabs = document.getElementById("shelfTabs");
  tabs.innerHTML = "";
  for (const c of state.catalogs) {
    const btn = document.createElement("button");
    btn.type = "button";
    const key = `${c.media_type}:${c.id}`;
    btn.className = "shelf-tab" + (activePreview === key ? " active" : "");
    btn.textContent = c.name;
    btn.onclick = () => previewCat(c.media_type, c.id, c.name);
    tabs.appendChild(btn);
  }
  if (!activePreview && state.catalogs.length) {
    const first = state.catalogs.find(c => c.enabled) || state.catalogs[0];
    previewCat(first.media_type, first.id, first.name, false);
  }

  const tbody = document.getElementById("catRows");
  tbody.innerHTML = "";
  let dragIdx = null;
  state.catalogs.forEach((c, idx) => {
    const tr = document.createElement("tr");
    tr.draggable = true;
    tr.dataset.idx = String(idx);
    tr.addEventListener("dragstart", e => {
      dragIdx = idx;
      tr.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
    });
    tr.addEventListener("dragend", () => {
      dragIdx = null;
      tbody.querySelectorAll("tr").forEach(r => r.classList.remove("dragging", "drag-over"));
    });
    tr.addEventListener("dragover", e => {
      e.preventDefault();
      if (dragIdx !== null && dragIdx !== idx) tr.classList.add("drag-over");
    });
    tr.addEventListener("dragleave", () => tr.classList.remove("drag-over"));
    tr.addEventListener("drop", async e => {
      e.preventDefault();
      tr.classList.remove("drag-over");
      if (dragIdx === null || dragIdx === idx) return;
      await moveCatalog(dragIdx, idx);
    });
    const imdbBadge = c.use_imdb_id
      ? '<span class="badge imdb">tt...</span>'
      : '<span class="badge">tg:...</span>';
    const statusBadge = c.enabled
      ? '<span class="badge ok">On</span>'
      : '<span class="badge off">Off</span>';
    const src = c.source || "telegram";
    const srcLabel = src === "both" ? "TG + IMDb" : (src === "imdb" ? "IMDb" : "Telegram");
    const args = `${JSON.stringify(c.media_type)}, ${JSON.stringify(c.id)}`;
    tr.innerHTML = `
      <td data-label="Order">
        <span class="drag-handle" title="Drag to reorder">⋮⋮</span>
        <button type="button" class="sec sm" onclick="moveCatalog(${idx}, ${idx - 1})"
          ${idx === 0 ? "disabled" : ""}>↑</button>
        <button type="button" class="sec sm" onclick="moveCatalog(${idx}, ${idx + 1})"
          ${idx === state.catalogs.length - 1 ? "disabled" : ""}>↓</button>
      </td>
      <td data-label="Name"><b>${esc(c.name)}</b></td>
      <td data-label="ID / Type">
        <code>${esc(c.id)}</code> <span class="badge">${esc(c.media_type)}</span>
      </td>
      <td data-label="Source"><span class="badge">${srcLabel}</span></td>
      <td data-label="Keywords" class="kw" title="${esc(c.keywords || "All")}">
        ${esc(c.keywords || "All")}
      </td>
      <td data-label="Sort">${c.sort_by === "release_desc" ? "IMDb/Year DESC" : "Posted DESC"}</td>
      <td data-label="IMDb">${imdbBadge}</td>
      <td data-label="Status">${statusBadge}</td>
      <td class="actions">
        <button type="button" class="sec sm" onclick='toggleCat(${JSON.stringify(c)})'>
          ${c.enabled ? "Disable" : "Enable"}
        </button>
        <button type="button" class="sec sm" onclick='editCat(${JSON.stringify(c)})'>Edit</button>
        <button type="button" class="sec sm"
          onclick='previewCat(${args}, ${JSON.stringify(c.name)}, true)'>Preview</button>
        <button type="button" class="del sm" onclick='delCat(${args})'>Delete</button>
      </td>`;
    tbody.appendChild(tr);
  });
}

async function moveCatalog(fromIdx, toIdx) {
  if (toIdx < 0 || toIdx >= state.catalogs.length || fromIdx === toIdx) return;
  const list = [...state.catalogs];
  const [moved] = list.splice(fromIdx, 1);
  list.splice(toIdx, 0, moved);
  const items = list.map(c => ({ media_type: c.media_type, id: c.id }));
  const res = await fetch(base + "/api/catalogs/reorder", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(items),
  });
  if (res.ok) {
    notify("Order updated");
    await load();
  }
}

function esc(s) {
  const map = { "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" };
  return String(s).replace(/[&<>"']/g, m => map[m]);
}

function editCat(c) {
  document.getElementById("formTitle").textContent = "Edit Catalog: " + c.name;
  document.getElementById("fId").value = c.id;
  document.getElementById("fName").value = c.name;
  document.getElementById("fType").value = c.media_type;
  document.getElementById("fSort").value = c.sort_by;
  document.getElementById("fSource").value = c.source || "telegram";
  document.getElementById("fKeywords").value = c.keywords;
  document.getElementById("fChats").value = c.chat_ids;
  document.getElementById("fPos").value = c.position;
  document.getElementById("fImdb").checked = !!c.use_imdb_id;
  document.getElementById("fEnabled").checked = !!c.enabled;
  document.getElementById("catForm").scrollIntoView({ behavior: "smooth", block: "center" });
}

function resetForm() {
  document.getElementById("formTitle").textContent = "Add / Edit Catalog";
  document.getElementById("catForm").reset();
  document.getElementById("fSource").value = "both";
  document.getElementById("fImdb").checked = true;
  document.getElementById("fEnabled").checked = true;
  document.getElementById("errMsg").textContent = "";
}

function fillPreset(id, name, keywords) {
  document.getElementById("formTitle").textContent = "Add Preset: " + name;
  document.getElementById("fId").value = id;
  document.getElementById("fName").value = name;
  document.getElementById("fType").value = "movie";
  document.getElementById("fSort").value = "release_desc";
  document.getElementById("fSource").value = "both";
  document.getElementById("fKeywords").value = keywords;
  document.getElementById("fPos").value = String(state.catalogs.length);
  document.getElementById("fImdb").checked = true;
  document.getElementById("fEnabled").checked = true;
}

async function toggleCat(c) {
  const payload = {
    id: c.id, name: c.name, media_type: c.media_type, sort_by: c.sort_by,
    source: c.source || "telegram", keywords: c.keywords, chat_ids: c.chat_ids,
    position: c.position, use_imdb_id: !!c.use_imdb_id, enabled: !c.enabled,
  };
  const res = await fetch(base + "/api/catalogs", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  if (res.ok) {
    notify(payload.enabled ? "Catalog enabled" : "Catalog disabled");
    await load();
  }
}

async function saveCatalog(e) {
  e.preventDefault();
  document.getElementById("errMsg").textContent = "";
  const payload = {
    id: document.getElementById("fId").value.trim().toLowerCase(),
    name: document.getElementById("fName").value.trim(),
    media_type: document.getElementById("fType").value,
    sort_by: document.getElementById("fSort").value,
    source: document.getElementById("fSource").value,
    keywords: document.getElementById("fKeywords").value.trim(),
    chat_ids: document.getElementById("fChats").value.trim(),
    position: parseInt(document.getElementById("fPos").value || "0", 10),
    use_imdb_id: document.getElementById("fImdb").checked,
    enabled: document.getElementById("fEnabled").checked,
  };
  const res = await fetch(base + "/api/catalogs", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "Save failed" }));
    document.getElementById("errMsg").textContent = err.detail || "Save failed";
    return;
  }
  notify("Catalog saved");
  resetForm();
  await load();
}

async function delCat(type, id) {
  const url = `${base}/api/catalogs/${encodeURIComponent(type)}/${encodeURIComponent(id)}`;
  await fetch(url, { method: "DELETE" });
  notify("Catalog deleted");
  if (activePreview === `${type}:${id}`) activePreview = null;
  await load();
}

async function previewCat(type, id, name, scroll = true) {
  activePreview = `${type}:${id}`;
  document.querySelectorAll(".shelf-tab").forEach((b, i) => {
    const c = state.catalogs[i];
    if (c) b.classList.toggle("active", `${c.media_type}:${c.id}` === activePreview);
  });
  const list = document.getElementById("previewList");
  list.innerHTML = "<div class='sub'>Loading...</div>";
  const t = encodeURIComponent(type), cid = encodeURIComponent(id);
  const res = await fetch(`${base}/api/catalogs/${t}/${cid}/preview`);
  const data = await res.json();
  document.getElementById("previewTitle").textContent = `${name} (${data.metas.length})`;
  list.innerHTML = data.metas.length
    ? data.metas.map(m => {
        const rel = m.released ? m.released.slice(0, 10) : (m.releaseInfo || "—");
        const poster = m.poster
          ? `<img src="${esc(m.poster)}" alt="${esc(m.name)}" loading="lazy">`
          : `<div class="poster-fallback">${esc(m.name)}</div>`;
        const rate = m.imdbRating
          ? `<span class="poster-rate">★ ${esc(m.imdbRating)}</span>`
          : "";
        return `<div class="poster-item"><div class="poster-box">${poster}${rate}</div>` +
          `<div class="poster-title" title="${esc(m.name)}">${esc(m.name)}</div>` +
          `<div class="poster-meta"><span>${esc(rel)}</span>` +
          `<code>${esc(m.id)}</code></div></div>`;
      }).join("")
    : "<div class='sub'>No matching items yet.</div>";
  if (scroll) {
    document.getElementById("shelfCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function copyUrl() {
  navigator.clipboard.writeText(document.getElementById("addonUrl").value);
  notify("Addon URL copied");
}

loadHealth();
load();
</script>
</body>
</html>
"""


@router.get("/", response_class=HTMLResponse)
@router.get("/admin", response_class=HTMLResponse)
async def admin_page():
    return ADMIN_HTML


@router.get("/api/catalogs")
async def api_list_catalogs(request: Request):
    return {
        "addon_url": request.app.state.settings.addon_url,
        "allowed_chats": request.app.state.telegram.allowed_chats,
        "catalogs": await request.app.state.db.list_catalogs(),
    }


@router.post("/api/catalogs")
async def api_save_catalog(request: Request, payload: CatalogPayload):
    if payload.media_type not in {"movie", "series"}:
        raise HTTPException(400, "media_type must be 'movie' or 'series'")
    if payload.sort_by not in {"posted_at", "release_desc"}:
        raise HTTPException(400, "sort_by must be 'posted_at' or 'release_desc'")
    if payload.source not in {"telegram", "imdb", "both"}:
        raise HTTPException(400, "source must be 'telegram', 'imdb', or 'both'")
    if not CATALOG_ID_RE.fullmatch(payload.id):
        raise HTTPException(400, "id must match [a-z0-9][a-z0-9_-]{0,63}")
    await request.app.state.db.upsert_catalog(payload.model_dump())
    saved = await request.app.state.db.get_catalog(payload.media_type, payload.id)
    return {"ok": True, "catalog": saved}


@router.post("/api/catalogs/reorder")
async def api_reorder_catalogs(request: Request, items: list[ReorderItem]):
    await request.app.state.db.reorder_catalogs([(item.media_type, item.id) for item in items])
    return {"ok": True}


@router.delete("/api/catalogs/{media_type}/{catalog_id}")
async def api_delete_catalog(request: Request, media_type: str, catalog_id: str):
    await request.app.state.db.delete_catalog(media_type, catalog_id)
    return {"ok": True}


@router.get("/api/catalogs/{media_type}/{catalog_id}/preview")
async def api_preview_catalog(request: Request, media_type: str, catalog_id: str):
    cat = await request.app.state.db.get_catalog(media_type, catalog_id)
    if cat is None:
        raise HTTPException(404, "Catalog not found")
    source = cat.get("source", "telegram")
    use_imdb = bool(cat["use_imdb_id"])
    local_metas = []
    if source in {"telegram", "both"}:
        records = await request.app.state.db.catalog(
            request.app.state.telegram.allowed_chats,
            "",
            0,
            media_type,
            keywords=cat["keywords"],
            chat_ids=cat["chat_ids"],
            sort_by=cat["sort_by"],
            dedupe_imdb=use_imdb,
            limit=20,
        )
        local_metas = [meta_for(record, use_imdb_id=use_imdb) for record in records]
    ext_metas = []
    metadata = getattr(request.app.state, "metadata", None)
    if source in {"imdb", "both"} and metadata is not None:
        tmdb_key = request.app.state.settings.tmdb_api_key.get_secret_value()
        ext_metas, _ = await metadata.catalog(
            media_type, catalog_id, cat["sort_by"], cat["keywords"], "", 0,
            tmdb_api_key=tmdb_key,
        )
    seen = {item["id"] for item in local_metas}
    metas = list(local_metas) + [item for item in ext_metas if item["id"] not in seen]
    return {"metas": metas[:20]}
