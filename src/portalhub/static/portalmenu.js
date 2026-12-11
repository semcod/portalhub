/* portalmenu 0.1.0 - embeddable PortalHub menu (no dependencies) */
(function () {
  const CSS = `
  :host{font:13px/1.4 system-ui,Segoe UI,Roboto,Arial;color:#e6edf3}
  *{box-sizing:border-box}
  .btn{position:fixed;right:16px;bottom:16px;z-index:2147483000;background:#121923;color:#e6edf3;
       border:1px solid #2d3b4d;border-radius:10px;padding:9px 13px;cursor:pointer;box-shadow:0 6px 24px #0008}
  .panel{position:fixed;right:16px;bottom:60px;z-index:2147483000;width:360px;max-width:92vw;max-height:70vh;
         overflow:auto;background:#0f1620;border:1px solid #2d3b4d;border-radius:12px;padding:12px;box-shadow:0 10px 40px #000a}
  .panel.inline{position:static;width:auto;max-height:none;box-shadow:none;margin:8px 0}
  h3{margin:0 0 8px;font-size:13px;letter-spacing:.6px;text-transform:uppercase;color:#8b98a5}
  input{width:100%;background:#0b1118;border:1px solid #2d3b4d;color:#e6edf3;border-radius:8px;padding:6px 9px;margin-bottom:8px}
  .grp{font-size:11px;text-transform:uppercase;color:#8b98a5;margin:10px 0 4px}
  a.row{display:flex;align-items:center;gap:8px;color:#e6edf3;text-decoration:none;padding:5px 6px;border-radius:7px}
  a.row:hover{background:#18212d}.dot{width:8px;height:8px;border-radius:50%;flex:0 0 auto}
  .ok{background:#3fb950}.warn{background:#d29922}.bad{background:#f85149}.idle{background:#30363d}
  .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.meta{margin-left:auto;color:#8b98a5;font-size:11px}
  .health{color:#8b98a5;font-size:11px;margin-top:8px;border-top:1px solid #1f2a37;padding-top:8px}
  `;
  const pick = urls => {
    if (!urls || !urls.length) return null;
    const local = location.hostname === 'localhost' || location.hostname === '127.0.0.1';
    const pref = local ? urls.find(u => u.label === 'localhost') : urls.find(u => u.label !== 'localhost');
    return (pref || urls[0]).url;
  };
  class PortalMenu extends HTMLElement {
    connectedCallback() {
      this.hub = (this.getAttribute('data-portalmenu-hub') || this.getAttribute('hub') || window.PORTAHUB_URL || '').replace(/\/$/, '');
      this.inline = this.getAttribute('data-inline') === '1' || this.hasAttribute('inline');
      this.kinds = (this.getAttribute('data-kinds') || '').split(',').map(s => s.trim()).filter(Boolean);
      if (!this.hub) return;
      const root = this.attachShadow({ mode: 'open' });
      const style = document.createElement('style'); style.textContent = CSS; root.appendChild(style);
      this.panel = document.createElement('div'); this.panel.className = 'panel' + (this.inline ? ' inline' : '');
      this.panel.hidden = !this.inline;
      this.button = document.createElement('button'); this.button.className = 'btn';
      this.button.textContent = this.getAttribute('data-title') || 'Portale';
      this.button.hidden = this.inline;
      this.button.onclick = () => { this.panel.hidden = !this.panel.hidden; if (!this.panel.hidden) this.load(); };
      root.append(this.button, this.panel);
      this.load();
      setInterval(() => { if (!this.panel.hidden) this.load(); }, 30000);
    }
    async load() {
      try {
        let res = await fetch(this.hub + '/api/portal/menu', { cache: 'no-store' });
        if (!res.ok) res = await fetch(this.hub + '/api/menu', { cache: 'no-store' });
        this.data = await res.json();
        this.render();
      } catch (e) {
        this.panel.innerHTML = '<h3>PortalHub</h3><div class="meta">brak połączenia: ' + this.hub + '</div>';
      }
    }
    render() {
      const d = this.data || {}; const portals = (d.portals || []).filter(p => !this.kinds.length || this.kinds.includes(p.kind));
      const rows = k => portals.filter(p => p.kind === k).map(p => {
        const url = pick(p.urls); const st = !p.status ? 'idle' : p.status < 400 ? 'ok' : 'warn';
        return '<a class="row" href="' + (url || '#') + '" target="_blank" rel="noreferrer"><span class="dot ' + st + '"></span><span class="nm">' + p.name + '</span><span class="meta">:' + p.port + '</span></a>';
      }).join('');
      const groups = [['ui', 'Portale'], ['api', 'API'], ['ctl', 'Sterowanie']].map(([k, label]) => rows(k) ? '<div class="grp">' + label + '</div>' + rows(k) : '').join('');
      const h = d.health || {}; const vms = d.vms || {};
      this.panel.innerHTML = '<h3>' + (this.getAttribute('data-title') || 'Portale') + '</h3><input placeholder="Filtruj…" oninput="this.getRootNode().host.filter(this.value)">' + groups +
        '<div class="health">VMs: ' + (vms.count || 0) + (vms.pressure ? ' · pressure: ' + vms.pressure : '') + ' · load ' + (h.load1 ?? '?') + ' · RAM ' + (h.mem_percent ?? '?') + '% · dysk ' + (h.disk_free_gib ?? '?') + ' GiB</div>';
    }
    filter(q) {
      q = (q || '').toLowerCase();
      this.panel.querySelectorAll('a.row').forEach(a => { a.style.display = a.textContent.toLowerCase().includes(q) ? '' : 'none'; });
    }
  }
  if (!customElements.get('portal-menu')) customElements.define('portal-menu', PortalMenu);
  window.PortalMenu = { version: '0.1.0', create(options) {
    const el = document.createElement('portal-menu');
    if (options.hub) el.setAttribute('data-portalmenu-hub', options.hub);
    if (options.inline) el.setAttribute('data-inline', '1');
    document.body.appendChild(el); return el;
  }};
  function auto() {
    document.querySelectorAll('script[data-portalmenu-hub]').forEach(script => {
      if (script.dataset.portalmenuDone) return;
      script.dataset.portalmenuDone = '1';
      const el = document.createElement('portal-menu');
      ['data-portalmenu-hub', 'data-position', 'data-theme', 'data-title', 'data-inline', 'data-kinds'].forEach(attr => {
        if (script.getAttribute(attr)) el.setAttribute(attr, script.getAttribute(attr));
      });
      document.body.appendChild(el);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', auto); else auto();
})();
