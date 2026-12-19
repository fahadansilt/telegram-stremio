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
<title>Telegram Stremio — Catalog Settings</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0b0e14; --card: #141923; --card-2: #0f131c; --border: #252d3d;
    --text: #edf1f7; --muted: #93a0b4; --accent: #6384ff; --accent-hover: #7a96ff;
    --danger: #e55353; --ok: #3fb950; --warn: #d29922;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    background: radial-gradient(circle at top, #131a29 0%, var(--bg) 55%);
    color: var(--text); min-height: 100vh; line-height: 1.45;
  }
  .wrap { max-width: 1080px; margin: 0 auto; padding: 20px 14px 56px; }
  .header {
    display: flex; justify-content: space-between; align-items: flex-end;
    gap: 12px; flex-wrap: wrap; margin-bottom: 18px;
  }
  h1 { margin: 0 0 4px; font-size: clamp(1.25rem, 2.5vw, 1.65rem); letter-spacing: -0.01em; }
  .sub { color: var(--muted); font-size: 0.9rem; margin: 0; }
  .stats { display: flex; gap: 8px; flex-wrap: wrap; }
  .pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 10px;
    border-radius: 999px; background: var(--card); border: 1px solid var(--border);
    font-size: 0.8rem; color: var(--muted);
  }
  .pill b { color: var(--text); }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px; margin-bottom: 16px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.22);
  }
  .card-head {
    display: flex; justify-content: space-between; align-items: center;
    gap: 10px; flex-wrap: wrap; margin-bottom: 12px;
  }
  .card-head h3 { margin: 0; font-size: 1.05rem; }
  .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .url-box {
    flex: 1; min-width: 220px; padding: 10px 12px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--card-2); color: var(--text);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem;
  }
  button {
    background: var(--accent); color: #fff; border: 0; border-radius: 8px;
    padding: 9px 14px; min-height: 38px; font-weight: 600; cursor: pointer;
    font-size: 0.88rem; transition: background 0.15s, transform 0.05s;
  }
  button:hover { background: var(--accent-hover); }
  button:active { transform: translateY(1px); }
  button.sec { background: #222a3a; color: var(--text); border: 1px solid var(--border); }
  button.sec:hover { background: #2b3549; }
  button.del {
    background: rgba(229, 83, 83, 0.16); color: #ff8080;
    border: 1px solid rgba(229, 83, 83, 0.35);
  }
  button.del:hover { background: rgba(229, 83, 83, 0.28); }
  button.chip {
    border-radius: 999px; padding: 6px 12px; min-height: 32px; font-size: 0.8rem;
    background: #1a2130; color: #c7d2fe; border: 1px solid #2e3a54;
  }
  button.chip:hover { background: #242e44; }
  button.sm { padding: 6px 10px; min-height: 32px; font-size: 0.8rem; }
  label {
    display: block; font-size: 0.8rem; color: var(--muted);
    margin-bottom: 5px; font-weight: 500;
  }
  input[type=text], input[type=number], select {
    width: 100%; padding: 9px 11px; min-height: 40px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--card-2); color: var(--text);
    font-size: 0.94rem; outline: none; transition: border-color 0.15s;
  }
  input[type=text]:focus, input[type=number]:focus, select:focus { border-color: var(--accent); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
  .presets { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
  .presets span { font-size: 0.8rem; color: var(--muted); }
  .checks { display: flex; gap: 18px; flex-wrap: wrap; margin: 14px 0; }
  .checks label {
    display: flex; align-items: center; gap: 8px; color: var(--text);
    margin: 0; cursor: pointer; font-size: 0.88rem;
  }
  .checks input[type=checkbox] { width: 17px; height: 17px; accent-color: var(--accent); }
  .table-wrap { width: 100%; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
  th, td {
    text-align: left; padding: 11px 8px; border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }
  th {
    color: var(--muted); font-weight: 600; font-size: 0.76rem;
    text-transform: uppercase; letter-spacing: 0.04em;
  }
  .badge {
    display: inline-block; padding: 2px 8px; border-radius: 999px;
    font-size: 0.74rem; background: #222a3a; color: var(--muted);
  }
  .badge.ok { background: rgba(63,185,80,0.16); color: var(--ok); }
  .badge.off { background: rgba(229,83,83,0.16); color: #ff8080; }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .drag-handle {
    cursor: grab; color: var(--muted); user-select: none;
    font-size: 1.05rem; padding: 2px 6px; display: inline-block;
  }
  .drag-handle:active { cursor: grabbing; }
  tr.dragging { opacity: 0.45; }
  tr.drag-over { outline: 2px dashed var(--accent); outline-offset: -2px; }
  .kw {
    max-width: 220px; overflow: hidden; text-overflow: ellipsis;
    white-space: nowrap; color: var(--muted);
  }
  .preview-list {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr));
    gap: 10px; margin-top: 10px;
  }
  .preview-item {
    background: var(--card-2); border: 1px solid var(--border);
    border-radius: 9px; padding: 11px; font-size: 0.82rem;
  }
  .preview-item b { display: block; margin-bottom: 6px; font-size: 0.9rem; }
  .preview-meta {
    color: var(--muted); display: flex; justify-content: space-between;
    gap: 6px; flex-wrap: wrap;
  }
  .toast {
    position: fixed; bottom: 18px; right: 18px; z-index: 50;
    background: #1b2436; color: var(--text); border: 1px solid var(--accent);
    padding: 10px 16px; border-radius: 9px; font-size: 0.88rem; font-weight: 500;
    box-shadow: 0 10px 28px rgba(0,0,0,0.4); display: none;
  }
  .err { font-size: 0.85rem; color: #ff8080; margin-top: 8px; }

  @media (max-width: 760px) {
    .wrap { padding: 14px 10px 64px; }
    .card { padding: 14px 12px; }
    input[type=text], input[type=number], select { font-size: 16px; }
    table, thead, tbody, th, td, tr { display: block; }
    thead { display: none; }
    tbody tr {
      background: var(--card-2); border: 1px solid var(--border);
      border-radius: 10px; padding: 10px 12px; margin-bottom: 10px;
    }
    tbody td {
      display: flex; justify-content: space-between; align-items: center;
      gap: 10px; padding: 6px 0; border-bottom: 1px solid rgba(37, 45, 61, 0.55);
    }
    tbody td:last-child { border-bottom: 0; padding-top: 10px; }
    tbody td::before {
      content: attr(data-label); font-size: 0.75rem; color: var(--muted);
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
<div class="wrap">
  <div class="header">
    <div>
      <h1>Telegram Stremio Catalogs</h1>
      <p class="sub">Manage catalogs served on your existing Stremio addon URL.</p>
    </div>
    <div class="stats">
      <span class="pill">Catalogs: <b id="statTotal">0</b></span>
      <span class="pill">Enabled: <b id="statEnabled">0</b></span>
      <span class="pill">Chats: <b id="statChats">0</b></span>
    </div>
  </div>

  <div class="card">
    <label>Addon Manifest URL (unchanged)</label>
    <div class="row">
      <input id="addonUrl" class="url-box" type="text" readonly>
      <button type="button" onclick="copyUrl()">Copy URL</button>
    </div>
  </div>

  <div class="card">
    <div class="card-head">
      <h3 id="formTitle">Add / Edit Catalog</h3>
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
        <label>
          <input id="fImdb" type="checkbox" checked>
          Use IMDb ID (tt...) so every Stremio addon can retrieve streams
        </label>
        <label><input id="fEnabled" type="checkbox" checked> Enabled</label>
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

  <div class="card" id="previewCard" style="display:none">
    <div class="card-head">
      <h3 id="previewTitle">Preview</h3>
      <button type="button" class="sec sm" onclick="closePreview()">Close</button>
    </div>
    <div class="preview-list" id="previewList"></div>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
const base = window.location.pathname.replace(/\\/(admin)?$/, "");
let state = { catalogs: [], allowed_chats: [] };
let toastTimer = null;

function notify(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.style.display = "none"; }, 2200);
}

async function load() {
  const res = await fetch(base + "/api/catalogs");
  state = await res.json();
  document.getElementById("addonUrl").value = state.addon_url;
  document.getElementById("statTotal").textContent = state.catalogs.length;
  document.getElementById("statEnabled").textContent =
    state.catalogs.filter(c => c.enabled).length;
  document.getElementById("statChats").textContent = state.allowed_chats.length;
  document.getElementById("chatsHint").textContent =
    "Allowed chat IDs: " + (state.allowed_chats.length ? state.allowed_chats.join(", ") : "none");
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
      ? '<span class="badge ok">tt...</span>'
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
          onclick='previewCat(${args}, ${JSON.stringify(c.name)})'>Preview</button>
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
  window.scrollTo({ top: 0, behavior: "smooth" });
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
  notify("Catalog saved!");
  resetForm();
  await load();
}

async function delCat(type, id) {
  const url = `${base}/api/catalogs/${encodeURIComponent(type)}/${encodeURIComponent(id)}`;
  await fetch(url, { method: "DELETE" });
  notify("Catalog deleted");
  await load();
}

async function previewCat(type, id, name) {
  const t = encodeURIComponent(type), cid = encodeURIComponent(id);
  const res = await fetch(`${base}/api/catalogs/${t}/${cid}/preview`);
  const data = await res.json();
  document.getElementById("previewTitle").textContent = `Preview: ${name} (${data.metas.length})`;
  const list = document.getElementById("previewList");
  list.innerHTML = data.metas.length
    ? data.metas.map(m => {
        const rel = m.released ? m.released.slice(0, 10) : (m.releaseInfo || "");
        return `<div class="preview-item"><b>${esc(m.name)}</b>` +
          `<div class="preview-meta"><code>${esc(m.id)}</code>` +
          `<span>${rel ? esc(rel) : ""}</span></div></div>`;
      }).join("")
    : "<div class='sub'>No matching indexed items yet.</div>";
  const card = document.getElementById("previewCard");
  card.style.display = "block";
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function closePreview() {
  document.getElementById("previewCard").style.display = "none";
}

function copyUrl() {
  navigator.clipboard.writeText(document.getElementById("addonUrl").value);
  notify("Addon URL copied!");
}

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
