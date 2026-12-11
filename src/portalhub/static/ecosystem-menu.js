/* ecosystem-menu 0.1.0 - enhance existing <nav class="heyasa-eco"> with SVG icons and layout prefs */
(function () {
  const KEY = 'wellmanifest.ecoMenu';
  const HOST_ICONS = { heyasa:'H', personauth:'P', lockerless:'L', tellmesh:'T', oqllm:'Q', cybermysz:'C' };
  const ICON_PATHS = {
    heyasa:'M12 2l8 5v10l-8 5-8-5V7z',
    personauth:'M8 11a3 3 0 100-6 3 3 0 000 6zM3 20a5 5 0 0110 0M17 8l3 3-3 3M20 11h-5',
    lockerless:'M6 11h12v9H6zM9 11V8a3 3 0 016 0v3',
    tellmesh:'M5 5h4v4H5zM15 15h4v4h-4zM15 5h4v4h-4zM9 7l6 10',
    oqllm:'M4 5h16v10H8l-4 4zM8 10h8M8 13h5',
    cybermysz:'M8 3h8v18H8zM12 3v7M8 10h8'
  };
  const safePath = p => p && /^[MmLlHhVvCcSsQqTtAaZz0-9.,\s-]+$/.test(p) ? p : null;
  const pathFor = href => {
    try { const h = new URL(href, location.href).hostname; for (const k of Object.keys(ICON_PATHS)) if (h.includes(k)) return ICON_PATHS[k]; } catch {}
    return null;
  };
  const iconFor = (href, explicit) => {
    if (explicit) return explicit;
    try { const h = new URL(href, location.href).hostname.replace(/^www\./, '').split('.')[0]; return HOST_ICONS[h] || h.slice(0,1).toUpperCase(); } catch { return '?'; }
  };
  const svg = (ch, path) => path ? `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><path d="${path}" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>` : `<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.6"/><text x="12" y="16" text-anchor="middle" font-size="10" font-weight="700" fill="currentColor" font-family="system-ui">${ch}</text></svg>`;
  const CSS = `
  nav.eco-menu{display:flex;align-items:center;gap:.35rem;flex-wrap:wrap;padding:.25rem .5rem}
  nav.eco-menu>a{display:inline-flex;align-items:center;gap:.42rem;padding:.3rem .55rem;border-radius:8px;text-decoration:none;color:inherit;white-space:nowrap}
  nav.eco-menu>a:hover{background:rgba(127,127,127,.16)}
  nav.eco-menu>a[aria-current="page"]{font-weight:700;box-shadow:inset 0 -2px 0 currentColor}
  nav.eco-menu .eco-label{display:inline}
  nav.eco-menu .eco-icon{display:inline-flex;flex:0 0 auto;opacity:.9}
  nav.eco-menu[data-eco-labels="hidden"] .eco-label{display:none}
  nav.eco-menu[data-eco-labels="hidden"]>a{padding:.35rem}
  nav.eco-menu .eco-controls{display:inline-flex;gap:.2rem;margin-left:auto}
  nav.eco-menu .eco-controls button{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border:1px solid rgba(127,127,127,.35);border-radius:7px;background:transparent;color:inherit;cursor:pointer}
  nav.eco-menu .eco-controls button:hover{border-color:currentColor}
  nav.eco-menu .eco-controls svg{width:15px;height:15px}
  nav.eco-menu[data-eco-orientation="left"]{position:fixed;left:0;top:0;bottom:0;width:64px;flex-direction:column;align-items:stretch;gap:.25rem;padding:.5rem .4rem;overflow:auto;z-index:2147482000;background:var(--eco-bg,#0f172a);border-right:1px solid rgba(127,127,127,.28);flex-wrap:nowrap}
  nav.eco-menu[data-eco-orientation="left"]>a{justify-content:center;padding:.45rem;border-radius:8px}
  nav.eco-menu[data-eco-orientation="left"] .eco-label{display:none}
  nav.eco-menu[data-eco-orientation="left"] .eco-controls{margin:auto 0 0;flex-direction:column}
  nav.eco-menu[data-eco-orientation="left"]~* { }
  body.eco-left{padding-left:72px}
  @media (max-width:760px){nav.eco-menu[data-eco-orientation="left"]{position:static;width:auto;flex-direction:row;flex-wrap:wrap}body.eco-left{padding-left:0}nav.eco-menu[data-eco-orientation="left"] .eco-label{display:inline}nav.eco-menu[data-eco-orientation="left"] .eco-controls{flex-direction:row;margin-left:auto}}
  `;
  const style = document.createElement('style');
  const nonce = (document.querySelector('script[nonce], style[nonce]') || {}).nonce;
  if (nonce) style.setAttribute('nonce', nonce);
  style.textContent = CSS; document.head.appendChild(style);
  const prefs = (() => { try { return JSON.parse(localStorage.getItem(KEY) || '{}'); } catch { return {}; } })();
  function save(p){ try { localStorage.setItem(KEY, JSON.stringify(p)); } catch {} }
  function syncLinks(nav){
    const orientation = nav.dataset.ecoOrientation, labels = nav.dataset.ecoLabels;
    nav.querySelectorAll('a[href]').forEach(a => {
      let u; try { u = new URL(a.getAttribute('href'), location.href); } catch { return; }
      if (!/^https?:$/.test(u.protocol)) return;
      if (orientation === 'left') u.searchParams.set('eco','left'); else u.searchParams.delete('eco');
      if (labels === 'hidden') u.searchParams.set('labels','0'); else u.searchParams.delete('labels');
      a.setAttribute('href', u.toString());
    });
  }

  function setup(nav){
    if (nav.dataset.ecoReady) return; nav.dataset.ecoReady = '1'; nav.classList.add('eco-menu');
    const url = new URL(location.href); const q = url.searchParams;
    const orientation = q.get('eco') || prefs.orientation || nav.dataset.ecoOrientation || 'top';
    const labels = q.get('labels') === '0' ? 'hidden' : q.get('labels') === '1' ? 'visible' : (prefs.labels || nav.dataset.ecoLabels || 'visible');
    nav.dataset.ecoOrientation = orientation === 'left' ? 'left' : 'top';
    nav.dataset.ecoLabels = labels === 'hidden' ? 'hidden' : 'visible';
    document.body.classList.toggle('eco-left', nav.dataset.ecoOrientation === 'left');
    nav.querySelectorAll('a').forEach(a => {
      if (a.querySelector('.eco-icon')) return;
      const text = a.textContent.trim(); if (!text) return;
      const icon = document.createElement('span'); icon.className='eco-icon'; icon.innerHTML = svg(iconFor(a.href, a.dataset.ecoIcon), safePath(a.dataset.ecoSvg) || pathFor(a.href));
      a.insertBefore(icon, a.firstChild);
      if (!a.querySelector('.eco-label')) { const label=document.createElement('span'); label.className='eco-label'; label.textContent=text; a.textContent=''; a.append(icon,label); }
      a.title = a.title || a.getAttribute('aria-label') || text;
      if (!a.getAttribute('aria-label')) a.setAttribute('aria-label', text);
    });
    const controls = document.createElement('div'); controls.className='eco-controls';
    const mk = (label, svgPath, handler) => { const b=document.createElement('button'); b.type='button'; b.title=label; b.setAttribute('aria-label',label); b.innerHTML=`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">${svgPath}</svg>`; b.addEventListener('click',handler); controls.appendChild(b); return b; };
    mk('Przełącz orientację (góra/lewo)', '<path d="M4 5h16M4 12h9M4 19h16"/><path d="M17 9l3 3-3 3"/>', () => {
      const next = nav.dataset.ecoOrientation === 'left' ? 'top' : 'left';
      nav.dataset.ecoOrientation = next; document.body.classList.toggle('eco-left', next === 'left'); prefs.orientation=next; save(prefs); syncLinks(nav);
    });
    mk('Pokaż/ukryj etykiety', '<path d="M3 6h18M3 12h12M3 18h18"/>', () => {
      const next = nav.dataset.ecoLabels === 'hidden' ? 'visible' : 'hidden';
      nav.dataset.ecoLabels = next; prefs.labels=next; save(prefs); syncLinks(nav);
    });
    nav.appendChild(controls);
    syncLinks(nav);
  }
  function boot(){ document.querySelectorAll('nav.heyasa-eco,nav[data-eco-menu]').forEach(setup); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
  function applyPrefs(nav, nextOrientation, nextLabels){
    if (nextOrientation) { nav.dataset.ecoOrientation = nextOrientation === 'left' ? 'left' : 'top'; document.body.classList.toggle('eco-left', nav.dataset.ecoOrientation === 'left'); prefs.orientation = nav.dataset.ecoOrientation; }
    if (nextLabels) { nav.dataset.ecoLabels = nextLabels === 'hidden' ? 'hidden' : 'visible'; prefs.labels = nav.dataset.ecoLabels; }
    save(prefs); syncLinks(nav);
  }
  window.EcoMenu = { setup: boot, key: KEY, set: opts => document.querySelectorAll('nav.heyasa-eco,nav[data-eco-menu]').forEach(nav => applyPrefs(nav, opts.orientation, opts.labels)) };
})();
