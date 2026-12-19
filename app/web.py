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
<title>Telegram Stremio Catalogs — OTT Studio</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #07090f; --bg-elev: #0e1320; --card: rgba(18, 24, 38, 0.86);
    --card-solid: #121826; --card-2: #0b0f19; --border: rgba(255, 255, 255, 0.08);
    --border-hi: rgba(99, 132, 255, 0.45);
    --text: #f3f6fc; --muted: #8e9bb0; --accent: #6384ff; --accent-2: #a855f7;
    --crimson: #e50914; --danger: #ff5c6c; --ok: #2ee58a; --gold: #f5c518;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; color: var(--text); min-height: 100vh; line-height: 1.45;
    font-family: Inter, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background:
      radial-gradient(900px 420px at 10% -10%, rgba(99, 132, 255, 0.16), transparent 60%),
      radial-gradient(700px 380px at 90% -5%, rgba(229, 9, 20, 0.12), transparent 60%),
      var(--bg);
  }
  .topbar {
    position: sticky; top: 0; z-index: 40;
    backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px);
    background: rgba(7, 9, 15, 0.78); border-bottom: 1px solid var(--border);
  }
  .topbar-in {
    max-width: 1180px; margin: 0 auto; padding: 12px 16px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .logo {
    width: 36px; height: 36px; border-radius: 10px; display: grid; place-items: center;
    background: linear-gradient(135deg, var(--crimson), var(--accent));
    box-shadow: 0 6px 20px rgba(229, 9, 20, 0.35); font-size: 1rem; color: #fff;
  }
  .brand h1 { margin: 0; font-size: clamp(1.05rem, 2vw, 1.25rem); letter-spacing: -0.02em; }
  .brand .tag { font-size: 0.76rem; color: var(--muted); }
  .top-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .status-dot {
    display: inline-flex; align-items: center; gap: 7px; padding: 6px 11px;
    border-radius: 999px; background: rgba(255,255,255,0.04); border: 1px solid var(--border);
    font-size: 0.78rem; color: var(--muted);
  }
  .dot {
    width: 8px; height: 8px; border-radius: 50%; background: var(--ok);
    box-shadow: 0 0 10px var(--ok);
  }
  .dot.off { background: var(--danger); box-shadow: 0 0 10px var(--danger); }
  .wrap { max-width: 1180px; margin: 0 auto; padding: 20px 16px 72px; }
  .kpi-grid {
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 18px;
  }
  .kpi {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 16px; backdrop-filter: blur(12px);
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
  }
  .kpi-lbl {
    font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.06em;
    color: var(--muted); margin-bottom: 6px;
  }
  .kpi-val { font-size: 1.45rem; font-weight: 700; letter-spacing: -0.02em; }
  .kpi-sub { font-size: 0.76rem; color: var(--muted); margin-top: 2px; }
  .card {
    background: var(--card); border: 1px solid var(--border); border-radius: 16px;
    padding: 18px; margin-bottom: 18px; backdrop-filter: blur(14px);
    box-shadow: 0 14px 36px rgba(0, 0, 0, 0.34);
  }
  .card-head {
    display: flex; justify-content: space-between; align-items: center;
    gap: 10px; flex-wrap: wrap; margin-bottom: 14px;
  }
  .card-head h2, .card-head h3 { margin: 0; font-size: 1.05rem; letter-spacing: -0.01em; }
  .sub { color: var(--muted); font-size: 0.86rem; margin: 0; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .url-box {
    flex: 1; min-width: 220px; padding: 10px 13px; border-radius: 10px;
    border: 1px solid var(--border); background: rgba(7, 9, 15, 0.72); color: #dbeafe;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.84rem;
  }
  button, a.btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    background: linear-gradient(135deg, var(--accent), #4f6ef7); color: #fff;
    border: 0; border-radius: 10px; padding: 9px 15px; min-height: 40px;
    font-weight: 600; cursor: pointer; font-size: 0.86rem; text-decoration: none;
    transition: transform 0.08s, filter 0.15s, box-shadow 0.15s;
    box-shadow: 0 4px 14px rgba(99, 132, 255, 0.28);
  }
  button:hover, a.btn:hover { filter: brightness(1.1); }
  button:active { transform: translateY(1px); }
  button:disabled { opacity: 0.4; cursor: not-allowed; box-shadow: none; }
  button.sec, a.btn.sec {
    background: rgba(255, 255, 255, 0.06); color: var(--text);
    border: 1px solid var(--border); box-shadow: none;
  }
  button.sec:hover, a.btn.sec:hover { background: rgba(255, 255, 255, 0.11); }
  button.del {
    background: rgba(255, 92, 108, 0.12); color: #ff8a96; box-shadow: none;
    border: 1px solid rgba(255, 92, 108, 0.28);
  }
  button.del:hover { background: rgba(255, 92, 108, 0.24); }
  button.chip {
    border-radius: 999px; padding: 6px 13px; min-height: 32px; font-size: 0.79rem;
    background: rgba(99, 132, 255, 0.12); color: #c7d2fe; box-shadow: none;
    border: 1px solid rgba(99, 132, 255, 0.28);
  }
  button.chip:hover { background: rgba(99, 132, 255, 0.24); }
  button.sm { padding: 6px 10px; min-height: 32px; font-size: 0.79rem; border-radius: 8px; }
  label {
    display: block; font-size: 0.78rem; color: var(--muted);
    margin-bottom: 6px; font-weight: 500;
  }
  input[type=text], input[type=number], select {
    width: 100%; padding: 10px 12px; min-height: 42px; border-radius: 10px;
    border: 1px solid var(--border); background: var(--card-2); color: var(--text);
    font-size: 0.92rem; outline: none; transition: border-color 0.15s, box-shadow 0.15s;
  }
  input[type=text]:focus, input[type=number]:focus, select:focus {
    border-color: var(--border-hi); box-shadow: 0 0 0 3px rgba(99, 132, 255, 0.14);
  }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(215px, 1fr)); gap: 12px; }
  .presets { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
  .presets span { font-size: 0.78rem; color: var(--muted); }
  .checks { display: flex; gap: 20px; flex-wrap: wrap; margin: 16px 0; }
  .switch-lbl {
    display: inline-flex; align-items: center; gap: 10px; color: var(--text);
    margin: 0; cursor: pointer; font-size: 0.87rem;
  }
  .switch-lbl input {
    appearance: none; -webkit-appearance: none; width: 40px; height: 22px;
    background: #242c3f; border-radius: 999px; position: relative; cursor: pointer;
    border: 1px solid var(--border); transition: background 0.2s; flex-shrink: 0;
  }
  .switch-lbl input::after {
    content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px;
    border-radius: 50%; background: #cbd5e1; transition: transform 0.2s, background 0.2s;
  }
  .switch-lbl input:checked { background: var(--accent); border-color: var(--accent); }
  .switch-lbl input:checked::after { transform: translateX(18px); background: #fff; }
  .table-wrap { width: 100%; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.87rem; }
  th, td {
    text-align: left; padding: 12px 9px; border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }
  th {
    color: var(--muted); font-weight: 600; font-size: 0.74rem;
    text-transform: uppercase; letter-spacing: 0.06em;
  }
  tbody tr { transition: background 0.15s; }
  tbody tr:hover { background: rgba(255, 255, 255, 0.025); }
  .badge {
    display: inline-flex; align-items: center; gap: 4px; padding: 3px 9px;
    border-radius: 999px; font-size: 0.73rem; font-weight: 600;
    background: rgba(255, 255, 255, 0.07); color: #cbd5e1;
  }
  .badge.ok { background: rgba(46, 229, 138, 0.14); color: var(--ok); }
  .badge.off { background: rgba(255, 92, 108, 0.14); color: #ff8a96; }
  .badge.ott { background: rgba(99, 132, 255, 0.16); color: #a5b4fc; }
  .badge.imdb { background: rgba(245, 197, 24, 0.14); color: var(--gold); }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .drag-handle {
    cursor: grab; color: var(--muted); user-select: none;
    font-size: 1.05rem; padding: 2px 6px; display: inline-block;
  }
  .drag-handle:active { cursor: grabbing; }
  tr.dragging { opacity: 0.45; }
  tr.drag-over { outline: 2px dashed var(--accent); outline-offset: -2px; }
  .kw {
    max-width: 200px; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; color: var(--muted);
  }
  .shelf-tabs {
    display: flex; gap: 8px; overflow-x: auto;
    padding-bottom: 6px; margin-bottom: 12px;
  }
  .shelf-tab {
    white-space: nowrap; border-radius: 999px; padding: 7px 14px; min-height: 34px;
    font-size: 0.8rem; background: rgba(255,255,255,0.05); color: var(--muted);
    border: 1px solid var(--border); box-shadow: none;
  }
  .shelf-tab.active {
    background: linear-gradient(135deg, var(--crimson), #b81d24);
    color: #fff; border-color: transparent;
  }
  .poster-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(152px, 1fr));
    gap: 14px;
  }
  .poster-card {
    position: relative; border-radius: 12px; overflow: hidden; background: var(--card-2);
    border: 1px solid var(--border); aspect-ratio: 2 / 3;
    transition: transform 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
  }
  .poster-card:hover {
    transform: translateY(-4px) scale(1.02); border-color: var(--border-hi);
    box-shadow: 0 14px 28px rgba(0, 0, 0, 0.55);
  }
  .poster-card img {
    width: 100%; height: 100%; object-fit: cover; display: block;
    background: linear-gradient(135deg, #182032, #0d111a);
  }
  .poster-fallback {
    width: 100%; height: 100%; padding: 14px; display: flex; align-items: center;
    justify-content: center; text-align: center; font-weight: 700; font-size: 0.9rem;
    background: radial-gradient(circle at top, #1f2a44, #0c1018); color: #cbd5e1;
  }
  .poster-top {
    position: absolute; top: 8px; left: 8px; right: 8px;
    display: flex; justify-content: space-between; align-items: center; gap: 4px;
  }
  .poster-pill {
    padding: 2px 7px; border-radius: 6px; font-size: 0.7rem; font-weight: 700;
    background: rgba(7, 9, 15, 0.78); backdrop-filter: blur(8px); color: #f8fafc;
    border: 1px solid rgba(255,255,255,0.12);
  }
  .poster-pill.star { color: var(--gold); }
  .poster-grad {
    position: absolute; inset: auto 0 0 0; padding: 34px 10px 10px;
    background: linear-gradient(to top, rgba(7,9,15,0.96) 28%, rgba(7,9,15,0.55) 75%, transparent);
  }
  .poster-title {
    font-weight: 700; font-size: 0.85rem; line-height: 1.25; margin-bottom: 4px;
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }
  .poster-sub {
    display: flex; justify-content: space-between; align-items: center;
    gap: 6px; font-size: 0.73rem; color: var(--muted);
  }
  .toast {
    position: fixed; bottom: 20px; right: 20px; z-index: 60;
    background: rgba(18, 24, 38, 0.95); color: var(--text);
    border: 1px solid var(--border-hi); padding: 11px 16px; border-radius: 11px;
    font-size: 0.86rem; font-weight: 600; backdrop-filter: blur(12px);
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.5); display: none;
  }
  .err { font-size: 0.85rem; color: #ff8a96; margin-top: 8px; }

  @media (max-width: 900px) {
    .kpi-grid { grid-template-columns: repeat(2, 1fr); }
  }
  @media (max-width: 760px) {
    .wrap { padding: 14px 10px 72px; }
    .card { padding: 14px 12px; border-radius: 14px; }
    .kpi-grid { grid-template-columns: repeat(2, 1fr); gap: 8px; }
    .kpi { padding: 11px 12px; }
    .kpi-val { font-size: 1.2rem; }
    input[type=text], input[type=number], select { font-size: 16px; }
    .poster-grid { grid-template-columns: repeat(2, 1fr); gap: 10px; }
    table, thead, tbody, th, td, tr { display: block; }
    thead { display: none; }
    tbody tr {
      background: var(--card-2); border: 1px solid var(--border);
      border-radius: 12px; padding: 10px 12px; margin-bottom: 10px;
    }
    tbody td {
      display: flex; justify-content: space-between; align-items: center;
      gap: 10px; padding: 7px 0; border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    }
    tbody td:last-child { border-bottom: 0; padding-top: 10px; }
    tbody td::before {
      content: attr(data-label); font-size: 0.72rem; color: var(--muted);
      font-weight: 600; text-transform: uppercase; flex-shrink: 0;
    }
    tbody td.actions::before { display: none; }
    tbody td.actions { width: 100%; justify-content: stretch; }
    tbody td.actions button { flex: 1; min-height: 38px; }
    .kw { max-width: 60%; text-align: right; }
  }
</style>
</head>
<body>
<header class="topbar">
  <div class="topbar-in">
    <div class="brand">
      <div class="logo">▶</div>
      <div>
        <h1>Telegram Stremio Catalogs</h1>
        <div class="tag">OTT Catalog Studio • Live Addon Control</div>
      </div>
    </div>
    <div class="top-actions">
      <span class="status-dot">
        <span id="connDot" class="dot"></span>
        <span id="connText">Connecting...</span>
      </span>
      <button type="button" class="sm" onclick="copyUrl()">Copy Addon URL</button>
    </div>
  </div>
</header>

<div class="wrap">
  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-lbl">Indexed Media</div>
      <div class="kpi-val" id="statFiles">-</div>
      <div class="kpi-sub">Telegram videos</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Active Catalogs</div>
      <div class="kpi-val" id="statEnabled">0</div>
      <div class="kpi-sub">of <span id="statTotal">0</span> configured</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Allowed Chats</div>
      <div class="kpi-val" id="statChats">0</div>
      <div class="kpi-sub">Channels & groups</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">Live Search</div>
      <div class="kpi-val" id="statLive">-</div>
      <div class="kpi-sub">Cross-addon lookup</div>
    </div>
  </div>

  <div class="card">
    <div class="card-head">
      <h3>Addon Install URL</h3>
      <a id="manifestLink" class="btn sec sm" href="manifest.json" target="_blank">Open JSON</a>
    </div>
    <div class="row">
      <input id="addonUrl" class="url-box" type="text" readonly>
      <button type="button" onclick="copyUrl()">Copy URL</button>
    </div>
  </div>

  <div class="card" id="shelfCard">
    <div class="card-head">
      <h3 id="previewTitle">Catalog Showcase</h3>
      <span class="sub">Click any tab or row Preview to inspect posters</span>
    </div>
    <div class="shelf-tabs" id="shelfTabs"></div>
    <div class="poster-grid" id="previewList"></div>
  </div>

  <div class="card">
    <div class="card-head">
      <h3 id="formTitle">Create / Edit Catalog</h3>
      <button type="button" class="sec sm" onclick="resetForm()">New / Clear</button>
    </div>
    <div class="presets">
      <span>Quick presets:</span>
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
            <option value="imdb">IMDb / Cinemeta Only</option>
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

  <div class="card">
    <div class="card-head">
      <h3>Configured Catalogs</h3>
      <span class="sub">Drag rows (or use ↑/↓) to reorder</span>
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
    document.getElementById("connText").textContent = ok ? "Telegram Connected" : "Disconnected";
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
    const isAct = activePreview === key;
    btn.className = "shelf-tab" + (isAct ? " active" : "");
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
    const srcClass = src === "both" ? "ott" : (src === "imdb" ? "imdb" : "");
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
      <td data-label="Source"><span class="badge ${srcClass}">${srcLabel}</span></td>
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
    notify("Order updated!");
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
  document.getElementById("formTitle").textContent = "Create / Edit Catalog";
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
  notify("Catalog saved!");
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
  list.innerHTML = "<div class='sub'>Loading posters...</div>";
  const t = encodeURIComponent(type), cid = encodeURIComponent(id);
  const res = await fetch(`${base}/api/catalogs/${t}/${cid}/preview`);
  const data = await res.json();
  document.getElementById("previewTitle").textContent = `Preview: ${name} (${data.metas.length})`;
  list.innerHTML = data.metas.length
    ? data.metas.map(m => {
        const rel = m.released ? m.released.slice(0, 10) : (m.releaseInfo || "");
        const poster = m.poster
          ? `<img src="${esc(m.poster)}" alt="${esc(m.name)}" loading="lazy">`
          : `<div class="poster-fallback">${esc(m.name)}</div>`;
        const rate = m.imdbRating
          ? `<span class="poster-pill star">★ ${esc(m.imdbRating)}</span>`
          : "<span></span>";
        return `<div class="poster-card">${poster}` +
          `<div class="poster-top"><span class="poster-pill">${esc(m.type || type)}</span>` +
          `${rate}</div><div class="poster-grad"><div class="poster-title">${esc(m.name)}</div>` +
          `<div class="poster-sub"><span>${esc(rel || "—")}</span>` +
          `<code>${esc(m.id)}</code></div></div></div>`;
      }).join("")
    : "<div class='sub'>No matching items yet.</div>";
  if (scroll) {
    document.getElementById("shelfCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function copyUrl() {
  navigator.clipboard.writeText(document.getElementById("addonUrl").value);
  notify("Addon URL copied!");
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
