/* portalmenu - embeddable PersonAuth navigation */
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
  .panel[hidden],.btn[hidden],a.row[hidden]{display:none}
  a.row{display:block;color:#e6edf3;text-decoration:none;padding:5px 6px;border-radius:7px}
  a.row:hover{background:#18212d}
  .panel.header{margin:0;border-radius:0}
  .panel.header h3,.panel.header input,.status:empty{display:none}
  .panel.header .links{display:flex;flex-wrap:wrap;gap:4px}
  .status{color:#8b98a5}
  `;
  const MENU_URL = 'https://personauth.com/api/v1/portal/menu';
  const scriptNonce = document.currentScript?.nonce;

  function element(tag, text = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  }

  function portalLink(portal) {
    if (typeof portal?.name !== 'string' || !portal.name.trim() || !Array.isArray(portal.urls)) return null;
    const address = portal.urls.find(entry => entry?.label === 'tls')?.url;
    let url;
    try {
      url = new URL(address);
    } catch {
      return null;
    }
    if (url.protocol !== 'https:' || url.username || url.password) return null;
    const link = element('a', portal.name);
    link.className = 'row';
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noreferrer';
    if (url.origin === location.origin) link.setAttribute('aria-current', 'page');
    return link;
  }

  async function loadLinks(menuPath, kinds = []) {
    let url = MENU_URL;
    const options = { credentials: 'omit' };
    if (menuPath !== null && menuPath !== undefined) {
      const local = new URL(menuPath, location.origin);
      if (!menuPath.startsWith('/') || local.origin !== location.origin || local.username || local.password) {
        throw new Error('Expected a same-origin menu path');
      }
      url = local.href;
      options.redirect = 'error';
    }
    const response = await fetch(url, options);
    if (!response.ok) throw new Error('Menu unavailable');
    const menu = await response.json();
    if (menu.schema !== 'wellmanifest.portal/menu/v1' || !Array.isArray(menu.portals)) throw new Error('Invalid menu');
    return menu.portals
      .filter(portal => !kinds.length || kinds.includes(portal?.kind))
      .map(portalLink)
      .filter(Boolean);
  }

  class PortalMenu extends HTMLElement {
    connectedCallback() {
      if (!this.shadowRoot) this.mount();
      if (!this.panel.hidden) this.load();
      this.refresh = setInterval(() => { if (!this.panel.hidden) this.load(); }, 300000);
    }

    disconnectedCallback() {
      clearInterval(this.refresh);
    }

    mount() {
      const inline = this.getAttribute('data-inline') === '1' || this.hasAttribute('inline');
      const title = this.getAttribute('data-title') || 'Portale';
      this.kinds = (this.getAttribute('data-kinds') || '').split(',').map(kind => kind.trim()).filter(Boolean);
      const root = this.attachShadow({ mode: 'open' });
      const style = element('style', CSS);
      const nonce = this.nonce || scriptNonce;
      if (nonce) style.nonce = nonce;
      this.button = element('button', title);
      this.button.type = 'button';
      this.button.className = 'btn';
      this.button.hidden = inline;
      this.button.setAttribute('aria-expanded', String(inline));
      this.button.setAttribute('aria-controls', 'portal-menu-list');

      this.panel = element('nav');
      this.panel.id = 'portal-menu-list';
      this.panel.className = inline ? 'panel inline' : 'panel';
      if (inline && this.getAttribute('data-layout') === 'header') this.panel.classList.add('header');
      this.panel.hidden = !inline;
      this.panel.setAttribute('aria-label', title);
      this.button.addEventListener('click', () => {
        this.panel.hidden = !this.panel.hidden;
        this.button.setAttribute('aria-expanded', String(!this.panel.hidden));
        if (!this.panel.hidden) this.load();
      });

      this.search = element('input');
      this.search.type = 'search';
      this.search.placeholder = 'Filtruj…';
      this.search.setAttribute('aria-label', 'Filtruj portale');
      this.search.addEventListener('input', () => this.filter(this.search.value));
      this.links = element('div');
      this.links.className = 'links';
      this.status = element('p', 'Ładowanie portali…');
      this.status.className = 'status';
      this.status.setAttribute('role', 'status');
      this.panel.append(element('h3', title), this.search, this.links, this.status);
      root.append(style, this.button, this.panel);
    }

    async load() {
      if (this.loading) return;
      this.loading = true;
      try {
        const links = await loadLinks(this.getAttribute('data-menu-path'), this.kinds);
        this.links.replaceChildren(...links);
        this.filter(this.search.value);
        this.status.textContent = links.length ? '' : 'Brak portali.';
      } catch {
        this.status.textContent = 'Katalog PersonAuth jest chwilowo niedostępny.';
      } finally {
        this.loading = false;
      }
    }

    filter(query) {
      const term = query.trim().toLowerCase();
      for (const link of this.links.children) link.hidden = !link.textContent.toLowerCase().includes(term);
    }
  }
  if (!customElements.get('portal-menu')) customElements.define('portal-menu', PortalMenu);
  window.PortalMenu = { version: '0.1.0', loadLinks, create(options = {}) {
    const el = document.createElement('portal-menu');
    if (options.hub) el.setAttribute('data-portalmenu-hub', options.hub);
    if (options.inline) el.setAttribute('data-inline', '1');
    if (options.layout) el.setAttribute('data-layout', options.layout);
    if (options.title) el.setAttribute('data-title', options.title);
    if (options.menuPath !== undefined) el.setAttribute('data-menu-path', options.menuPath);
    document.body.appendChild(el); return el;
  }};
  function auto() {
    document.querySelectorAll('script[data-portalmenu], script[data-portalmenu-hub]').forEach(script => {
      if (script.dataset.portalmenuDone) return;
      script.dataset.portalmenuDone = '1';
      const el = document.createElement('portal-menu');
      ['data-portalmenu-hub', 'data-position', 'data-theme', 'data-title', 'data-inline', 'data-layout', 'data-kinds', 'data-menu-path'].forEach(attr => {
        if (script.hasAttribute(attr)) el.setAttribute(attr, script.getAttribute(attr));
      });
      if (script.nonce) el.nonce = script.nonce;
      document.body.appendChild(el);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', auto); else auto();
})();
