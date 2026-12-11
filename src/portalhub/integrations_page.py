INTEGRATIONS_HTML = """<!doctype html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Integracje portalmenu — portalhub</title>
<style>:root{--bg:#0b0f14;--panel:#121923;--line:#1f2a37;--tx:#e6edf3;--dim:#8b98a5;--acc:#58a6ff}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 system-ui,Segoe UI,Roboto,Arial}header{padding:14px 18px;border-bottom:1px solid var(--line);display:flex;gap:14px;align-items:center}a{color:var(--acc)}h1{font-size:18px;margin:0}main{padding:18px;max-width:1300px;margin:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:10px}.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px}
.nm{font-weight:650}.meta{color:var(--dim);font-size:11px}code{display:block;white-space:pre-wrap;background:#0b1118;border:1px solid var(--line);border-radius:8px;padding:8px;font-size:11px;margin:6px 0}
button{background:#1b2634;border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:3px 8px;cursor:pointer}button:hover{border-color:var(--acc)}</style></head><body>
<header><a href="/">← portalhub</a><h1>Integracje portalmenu</h1><span class="meta">jedna linia do layoutu każdego UI</span></header>
<main><p>Widget jest serwowany przez ten hub pod <code style="display:inline">/portalmenu.js</code>. Wklej snippet do layoutu portalu; API nie potrzebują widgetu (korzystają z <code style="display:inline">GET /api/menu</code>).</p><div id="app" class="meta">Ładowanie…</div></main>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
fetch('/api/menu').then(r=>r.json()).then(d=>{
 const hub=location.origin; const portals=(d.portals||[]).filter(p=>p.kind==='ui');
 const tag=`<script src="${hub}/portalmenu.js" data-portalmenu-hub="${hub}" data-position="bottom-right" defer><\\/script>`;
 document.getElementById('app').innerHTML=portals.map(p=>`<div class="card"><div class="nm">${esc(p.name)} <span class="meta">:${p.port}</span></div><div class="meta">${esc((p.urls||[]).map(u=>u.url).join(' · '))}</div><code>${esc(tag)}</code><button onclick="navigator.clipboard.writeText(${JSON.stringify(tag)});this.textContent='skopiowano'">Kopiuj</button> <a href="${esc((p.urls||[])[0]?.url||'#')}" target="_blank">otwórz</a></div>`).join('');
}).catch(e=>document.getElementById('app').textContent='błąd: '+e);
</script></body></html>"""
