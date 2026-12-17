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
    use_imdb_id: bool = True
    enabled: bool = True
    position: int = 0


ADMIN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Telegram Stremio — Catalog Settings</title>
<style>
  :root {
    color-scheme: dark; --bg: #0f1117; --card: #181c26; --border: #2a3142;
    --text: #e6e9ef; --muted: #9aa3b2; --accent: #6c8cff; --danger: #e55353; --ok: #3fb950;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, sans-serif;
    background: var(--bg); color: var(--text);
  }
  .wrap { max-width: 980px; margin: 0 auto; padding: 24px 16px 48px; }
  h1 { margin: 0 0 6px; font-size: 1.5rem; }
  .sub { color: var(--muted); margin-bottom: 20px; font-size: 0.92rem; }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 10px; padding: 16px; margin-bottom: 16px;
  }
  .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .url-box {
    flex: 1; min-width: 240px; padding: 9px 12px; border-radius: 6px;
    border: 1px solid var(--border); background: #10131b; color: var(--text);
    font-family: monospace; font-size: 0.88rem;
  }
  button, .btn {
    background: var(--accent); color: #fff; border: 0; border-radius: 6px;
    padding: 9px 14px; font-weight: 600; cursor: pointer; font-size: 0.88rem;
  }
  button.sec { background: #262c3b; color: var(--text); }
  button.del { background: var(--danger); }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  label { display: block; font-size: 0.82rem; color: var(--muted); margin-bottom: 4px; }
  input[type=text], input[type=number], select {
    width: 100%; padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border);
    background: #10131b; color: var(--text); font-size: 0.9rem;
  }
  .grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px;
  }
  .checks { display: flex; gap: 18px; flex-wrap: wrap; margin: 12px 0; }
  .checks label {
    display: flex; align-items: center; gap: 6px; color: var(--text);
    margin: 0; cursor: pointer;
  }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
  th, td {
    text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border);
    vertical-align: middle;
  }
  th { color: var(--muted); font-weight: 600; font-size: 0.8rem; text-transform: uppercase; }
  .badge {
    display: inline-block; padding: 2px 8px; border-radius: 999px;
    font-size: 0.75rem; background: #262c3b;
  }
  .badge.ok { background: rgba(63,185,80,0.18); color: var(--ok); }
  .badge.off { background: rgba(229,83,83,0.18); color: var(--danger); }
  .actions { display: flex; gap: 6px; flex-wrap: wrap; }
  .preview-list {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 10px; margin-top: 12px;
  }
  .preview-item {
    background: #10131b; border: 1px solid var(--border);
    border-radius: 8px; padding: 10px; font-size: 0.82rem;
  }
  .preview-item b { display: block; margin-bottom: 4px; }
  .msg { font-size: 0.85rem; color: var(--ok); margin-left: 8px; }
  .err { font-size: 0.85rem; color: var(--danger); margin-top: 8px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Telegram Stremio Catalogs</h1>
  <div class="sub">Configure catalogs served on your existing Stremio addon URL.</div>

  <div class="card">
    <label>Addon Manifest URL (unchanged)</label>
    <div class="row">
      <input id="addonUrl" class="url-box" type="text" readonly>
      <button type="button" onclick="copyUrl()">Copy URL</button>
      <span id="copyMsg" class="msg"></span>
    </div>
  </div>

  <div class="card">
    <h3 style="margin-top:0" id="formTitle">Add / Edit Catalog</h3>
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
        <button type="button" class="sec" onclick="resetForm()">Clear</button>
        <button type="button" class="sec"
          onclick="fillPreset('malayalam','Malayalam Movies','malayalam,mal')">+ Malayalam</button>
        <button type="button" class="sec"
          onclick="fillPreset('tamil','Tamil Movies','tamil,tam')">+ Tamil</button>
        <button type="button" class="sec"
          onclick="fillPreset('hindi','Hindi Movies','hindi,hin')">+ Hindi</button>
        <button type="button" class="sec"
          onclick="fillPreset('telugu','Telugu Movies','telugu,tel')">+ Telugu</button>
        <button type="button" class="sec"
          onclick="fillPreset('latest-ott','Latest OTT Movies','web-dl,webrip,ott,amzn,nf')"
          >+ Latest OTT</button>
        <span id="saveMsg" class="msg"></span>
      </div>
      <div id="errMsg" class="err"></div>
      <div id="chatsHint" class="sub" style="margin:10px 0 0"></div>
    </form>
  </div>

  <div class="card">
    <h3 style="margin-top:0">Configured Catalogs</h3>
    <table>
      <thead>
        <tr>
          <th>Pos</th><th>Name</th><th>ID / Type</th><th>Keywords</th>
          <th>Sort</th><th>IMDb</th><th>Status</th><th>Actions</th>
        </tr>
      </thead>
      <tbody id="catRows"></tbody>
    </table>
  </div>

  <div class="card" id="previewCard" style="display:none">
    <div class="row" style="justify-content:space-between">
      <h3 style="margin:0" id="previewTitle">Preview</h3>
      <button type="button" class="sec" onclick="closePreview()">Close</button>
    </div>
    <div class="preview-list" id="previewList"></div>
  </div>
</div>

<script>
const base = window.location.pathname.replace(/\\/(admin)?$/, "");
let state = { catalogs: [], allowed_chats: [] };

async function load() {
  const res = await fetch(base + "/api/catalogs");
  state = await res.json();
  document.getElementById("addonUrl").value = state.addon_url;
  document.getElementById("chatsHint").textContent =
    "Allowed chat IDs: " + (state.allowed_chats.length ? state.allowed_chats.join(", ") : "none");
  const tbody = document.getElementById("catRows");
  tbody.innerHTML = "";
  for (const c of state.catalogs) {
    const tr = document.createElement("tr");
    const imdbBadge = c.use_imdb_id
      ? '<span class="badge ok">tt...</span>'
      : '<span class="badge">tg:...</span>';
    const statusBadge = c.enabled
      ? '<span class="badge ok">On</span>'
      : '<span class="badge off">Off</span>';
    const args = `${JSON.stringify(c.media_type)}, ${JSON.stringify(c.id)}`;
    tr.innerHTML = `
      <td>${c.position}</td>
      <td><b>${esc(c.name)}</b></td>
      <td><code>${esc(c.id)}</code> <span class="badge">${esc(c.media_type)}</span></td>
      <td>${esc(c.keywords || "All")}</td>
      <td>${c.sort_by === "release_desc" ? "IMDb/Year DESC" : "Posted DESC"}</td>
      <td>${imdbBadge}</td>
      <td>${statusBadge}</td>
      <td class="actions">
        <button type="button" class="sec" onclick='editCat(${JSON.stringify(c)})'>Edit</button>
        <button type="button" class="sec"
          onclick='previewCat(${args}, ${JSON.stringify(c.name)})'>Preview</button>
        <button type="button" class="del" onclick='delCat(${args})'>Delete</button>
      </td>`;
    tbody.appendChild(tr);
  }
}

function esc(s) {
  const map = { "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" };
  return String(s).replace(/[&<>"']/g, m => map[m]);
}

function editCat(c) {
  document.getElementById("fId").value = c.id;
  document.getElementById("fName").value = c.name;
  document.getElementById("fType").value = c.media_type;
  document.getElementById("fSort").value = c.sort_by;
  document.getElementById("fKeywords").value = c.keywords;
  document.getElementById("fChats").value = c.chat_ids;
  document.getElementById("fPos").value = c.position;
  document.getElementById("fImdb").checked = !!c.use_imdb_id;
  document.getElementById("fEnabled").checked = !!c.enabled;
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function resetForm() {
  document.getElementById("catForm").reset();
  document.getElementById("fImdb").checked = true;
  document.getElementById("fEnabled").checked = true;
  document.getElementById("errMsg").textContent = "";
}

function fillPreset(id, name, keywords) {
  document.getElementById("fId").value = id;
  document.getElementById("fName").value = name;
  document.getElementById("fType").value = "movie";
  document.getElementById("fSort").value = "release_desc";
  document.getElementById("fKeywords").value = keywords;
  document.getElementById("fPos").value = String(state.catalogs.length);
  document.getElementById("fImdb").checked = true;
  document.getElementById("fEnabled").checked = true;
}

async function saveCatalog(e) {
  e.preventDefault();
  document.getElementById("errMsg").textContent = "";
  const payload = {
    id: document.getElementById("fId").value.trim().toLowerCase(),
    name: document.getElementById("fName").value.trim(),
    media_type: document.getElementById("fType").value,
    sort_by: document.getElementById("fSort").value,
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
  document.getElementById("saveMsg").textContent = "Saved!";
  setTimeout(() => document.getElementById("saveMsg").textContent = "", 2000);
  resetForm();
  await load();
}

async function delCat(type, id) {
  const url = `${base}/api/catalogs/${encodeURIComponent(type)}/${encodeURIComponent(id)}`;
  await fetch(url, { method: "DELETE" });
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
          `<div>ID: <code>${esc(m.id)}</code></div>` +
          `<div>${rel ? "Released: " + esc(rel) : ""}</div></div>`;
      }).join("")
    : "<div class='sub'>No matching indexed items yet.</div>";
  document.getElementById("previewCard").style.display = "block";
}

function closePreview() {
  document.getElementById("previewCard").style.display = "none";
}

function copyUrl() {
  navigator.clipboard.writeText(document.getElementById("addonUrl").value);
  document.getElementById("copyMsg").textContent = "Copied!";
  setTimeout(() => document.getElementById("copyMsg").textContent = "", 2000);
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
    if not CATALOG_ID_RE.fullmatch(payload.id):
        raise HTTPException(400, "id must match [a-z0-9][a-z0-9_-]{0,63}")
    await request.app.state.db.upsert_catalog(payload.model_dump())
    saved = await request.app.state.db.get_catalog(payload.media_type, payload.id)
    return {"ok": True, "catalog": saved}


@router.delete("/api/catalogs/{media_type}/{catalog_id}")
async def api_delete_catalog(request: Request, media_type: str, catalog_id: str):
    await request.app.state.db.delete_catalog(media_type, catalog_id)
    return {"ok": True}


@router.get("/api/catalogs/{media_type}/{catalog_id}/preview")
async def api_preview_catalog(request: Request, media_type: str, catalog_id: str):
    cat = await request.app.state.db.get_catalog(media_type, catalog_id)
    if cat is None:
        raise HTTPException(404, "Catalog not found")
    records = await request.app.state.db.catalog(
        request.app.state.telegram.allowed_chats,
        "",
        0,
        media_type,
        keywords=cat["keywords"],
        chat_ids=cat["chat_ids"],
        sort_by=cat["sort_by"],
        dedupe_imdb=bool(cat["use_imdb_id"]),
        limit=20,
    )
    use_imdb = bool(cat["use_imdb_id"])
    return {"metas": [meta_for(record, use_imdb_id=use_imdb) for record in records]}
