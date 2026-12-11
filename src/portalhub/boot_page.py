BOOT_HTML = """<!doctype html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Start &amp; Cron — portalhub</title>
<style>
:root{--bg:#0b0f14;--panel:#121923;--line:#1f2a37;--tx:#e6edf3;--dim:#8b98a5;--acc:#58a6ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 system-ui,Segoe UI,Roboto,Arial}
header{padding:14px 18px;border-bottom:1px solid var(--line);display:flex;gap:14px;align-items:center}
a{color:var(--acc)}h1{font-size:18px;margin:0}main{padding:18px;max-width:1400px;margin:auto}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.8px;color:var(--dim);margin:24px 0 8px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
td,th{padding:6px 9px;border-bottom:1px solid var(--line);font-size:12px;text-align:left}th{color:var(--dim);font-weight:500}
button{background:#1b2634;border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:3px 7px;cursor:pointer;margin:1px}
button:hover{border-color:var(--acc)}input,select{background:#0f1620;border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:6px 8px}
.meta{color:var(--dim);font-size:11px}.err{color:#ffb3ad}.ok{color:#9be9a8}.row{display:flex;gap:8px;align-items:center;margin:8px 0}
</style></head><body>
<header><a href="/">← portalhub</a><h1>Start &amp; Cron</h1><span class="meta" id="stamp"></span></header>
<main>
<div class="row"><input id="filter" placeholder="Filtruj usługi / cron…" style="min-width:260px"><span class="meta" id="ctrl"></span></div>
<div id="app"><div class="meta">Ładowanie…</div></div>
</main>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let data=null, q='';
function unitRows(items){return (items||[]).filter(u=>!q||(u.unit+' '+u.state).toLowerCase().includes(q)).map(u=>`<tr><td>${esc(u.unit)}</td><td class="meta">${esc(u.state)}</td><td>${['start','stop','restart','enable','disable','mask','unmask'].map(a=>`<button onclick="act('${u.scope}','${esc(u.unit)}','${a}')">${a}</button>`).join('')}</td></tr>`).join('')}
function cronRows(items){return (items||[]).filter(c=>!q||c.text.toLowerCase().includes(q)).map(c=>`<tr><td class="meta">${esc(c.source)}</td><td>${esc(c.text)}</td><td>${c.managed?`<button onclick="editCron('${c.source==='user crontab'?'user':'system'}',${c.line},${JSON.stringify(c.text)})">Zmień</button><button onclick="delCron('${c.source==='user crontab'?'user':'system'}',${c.line})">Usuń</button>`:'<span class="meta">read-only</span>'}</td></tr>`).join('')}
function render(){if(!data)return;const s=data.services||{},c=data.cron||{};
 document.getElementById('stamp').textContent='akt. '+data.generated_at;
 document.getElementById('ctrl').textContent=data.system_control?'system control: ON':'system control: OFF (PORTALHUB_SYSTEM_CONTROL=1)';
 const err=(data.errors||[]).map(e=>`<div class="err">${esc(e)}</div>`).join('');
 document.getElementById('app').innerHTML=`${err}
 <h2>Usługi startowe user (${(s.user||[]).length})</h2><table><tr><th>Unit</th><th>Stan</th><th>Akcje</th></tr>${unitRows(s.user)}</table>
 <h2>Usługi startowe system (${(s.system||[]).length})</h2><table><tr><th>Unit</th><th>Stan</th><th>Akcje</th></tr>${unitRows(s.system)}</table>
 <h2>Cron user (${(c.user||[]).length})</h2><table><tr><th>Źródło</th><th>Wpis</th><th>Akcje</th></tr>${cronRows(c.user)}</table>
 <h2>Cron system (${(c.system||[]).length}) — edycja tylko managed</h2><table><tr><th>Źródło</th><th>Wpis</th><th>Akcje</th></tr>${cronRows(c.system)}</table>
 <div class="row"><select id="scope"><option value="user">user</option><option value="system">system</option></select><input id="newline" placeholder="* * * * * /usr/bin/echo hello (system: +user)" style="min-width:420px"><button onclick="addCron()">Dodaj</button><span class="meta" id="managed">${esc(c.managed||'')}</span></div>`;
}
async function load(){try{data=await (await fetch('/api/boot')).json();render()}catch(e){document.getElementById('app').textContent='błąd: '+e}}
async function post(url,payload){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,confirm:true})});return r.json()}
async function act(scope,unit,action){if(!confirm(scope+' '+action+' '+unit+'?'))return;alert(JSON.stringify(await post('/api/boot/action',{scope,unit,action})));load()}
async function delCron(scope,index){if(!confirm('Usunąć wpis #'+index+'?'))return;alert(JSON.stringify(await post('/api/cron/action',{scope,action:'delete',index})));load()}
async function editCron(scope,index,text){const line=prompt('Nowy wpis cron:',text);if(line===null)return;alert(JSON.stringify(await post('/api/cron/action',{scope,action:'update',index,line})));load()}
async function addCron(){const scope=document.getElementById('scope').value;const line=document.getElementById('newline').value;if(!line)return;alert(JSON.stringify(await post('/api/cron/action',{scope,action:'add',line})));document.getElementById('newline').value='';load()}
document.getElementById('filter').addEventListener('input',e=>{q=e.target.value.toLowerCase();render()});
load();setInterval(load,10000);
</script></body></html>"""
