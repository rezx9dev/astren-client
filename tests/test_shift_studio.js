// Offline behavioural smoke test of the LIVE AstrenShifter v1.0 studio renderer.
//
// The legacy v2.4 "Shift GUI Studio" (SHIFT_GUI_META / renderShiftGuiStudio) was
// dead code: none of its `shiftgui-*` DOM ids exist in ui/index.html, so it could
// never render. This test now guards the replacement:
//   1. the legacy studio must stay removed, and
//   2. renderShifterStudio() must render exactly the backend catalog (no more,
//      no fewer) and must replace cards on every refresh instead of appending.
const fs = require('fs'), vm = require('vm'), assert = require('assert');

const source = fs.readFileSync('ui/app.js', 'utf8');

/* ---- 1. legacy studio must be gone ------------------------------------- */
assert(!source.includes('SHIFT_GUI_META'), 'legacy SHIFT_GUI_META must be removed');
assert(!source.includes('renderShiftGuiStudio'), 'legacy renderShiftGuiStudio must be removed');
assert(!source.includes('shiftgui-'), 'legacy shiftgui-* DOM ids must be removed');
assert(source.includes('renderShifterStudio'), 'live shifter studio renderer must exist');

/* ---- 2. minimal DOM ----------------------------------------------------- */
class Node {
  constructor(tag = '') {
    this.tag = tag; this.children = []; this.style = {}; this.attrs = {};
    this.dataset = {}; this.textContent = ''; this.value = ''; this.type = '';
    this.checked = false; this.title = ''; this.className = '';
    this._html = '';
    const self = this;
    this.classList = {
      _set: new Set(),
      add(c) { this._set.add(c); },
      remove(c) { this._set.delete(c); },
      toggle(c, force) {
        const on = force === undefined ? !this._set.has(c) : Boolean(force);
        on ? this._set.add(c) : this._set.delete(c);
        return on;
      },
      contains(c) { return this._set.has(c); },
    };
    Object.defineProperty(this, 'classListProxy', { value: this.classList });
  }
  get innerHTML() { return this._html; }
  set innerHTML(v) { this._html = v; if (v === '') this.children = []; }
  appendChild(x) {
    if (x && x.tag === '#fragment') this.children.push(...x.children);
    else this.children.push(x);
    return x;
  }
  append(...xs) { xs.forEach((x) => this.appendChild(x)); }
  replaceChildren(...xs) { this.children = []; this.append(...xs); }
  removeChild(x) { const i = this.children.indexOf(x); if (i >= 0) this.children.splice(i, 1); }
  remove() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  addEventListener() {}
  removeEventListener() {}
  getAttribute(k) { return this.attrs[k]; }
  setAttribute(k, v) { this.attrs[k] = v; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; }
}

const elIds = [
  'shifter-compat-pill', 'shifter-active-counter', 'shifter-enabled-toggle',
  'shifter-snap-toggle', 'shifter-f3-toggle', 'shifter-border-toggle',
  'shifter-opacity-slider', 'shifter-opacity-val', 'shifter-menu-key-label',
  'shifter-accent-swatches', 'shifter-hud-stage', 'shifter-hud-layer',
  'shifter-guide-x', 'shifter-guide-y', 'shifter-module-grid',
  'shifter-inspector', 'shifter-inspector-body', 'shifter-inspector-name',
  'shifter-inspector-desc', 'shifter-search-input',
];
const els = Object.fromEntries(elIds.map((id) => [id, new Node()]));

const context = {
  console, setTimeout, clearTimeout,
  state: { config: { language: 'en' } },
  $: (id) => els[id] || null,
  api: () => null,
  t: (key, fallback) => fallback || key,
  escapeHtml: (s) => String(s == null ? '' : s),
  showToast: () => {},
  document: {
    createElement: (tag) => new Node(tag),
    createDocumentFragment: () => new Node('#fragment'),
    getElementById: (id) => els[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    documentElement: { getAttribute: () => null },
  },
  window: { addEventListener: () => {}, removeEventListener: () => {} },
};
vm.createContext(context);

const start = source.indexOf('// ASTRENSHIFTER v1.0 STUDIO');
assert(start > 0, 'shifter studio section not found');
vm.runInContext(source.slice(start), context);

/* ---- 3. render against a backend-shaped catalog ------------------------- */
const fixture = `
shifterState.data = {
  enabled: true, menu_key: 'RSHIFT', active_profile: 'pvp',
  accent_color: '#C8F560', bg_opacity: 0.86, show_border: true,
  snap_grid: true, grid_size: 4, hide_in_f3: true, zoom_fov: 24,
  support: { supported: true },
  instance_loader: 'fabric', instance_mc: '1.21.4',
  catalog: {
    swatches: ['#C8F560', '#7DD3FC'],
    modules: [
      { id: 'fps', name: 'FPS Counter', desc: 'Live frame rate', category: 'hud', hud: true,
        settings: [{ key: 'show_low', label: 'Show 1% Low', kind: 'toggle', default: true }] },
      { id: 'cps', name: 'CPS Counter', desc: 'Clicks per second', category: 'pvp', hud: true, settings: [] },
      { id: 'fullbright', name: 'Fullbright', desc: 'Max gamma', category: 'visuals', hud: false, settings: [] },
    ],
  },
  modules: {
    fps: { enabled: true, x: 0.02, y: 0.03, scale: 1.0, show_background: true, settings: { show_low: true } },
    cps: { enabled: true, x: 0.02, y: 0.10, scale: 1.0, show_background: true, settings: {} },
    fullbright: { enabled: false, x: 0.5, y: 0.5, scale: 1.0, show_background: true, settings: {} },
  },
};
renderShifterStudio();
renderShifterStudio();
`;
vm.runInContext(fixture, context);

const grid = els['shifter-module-grid'];
assert.strictEqual(grid.children.length, 3,
  `refresh must replace cards (expected 3, got ${grid.children.length})`);

const counter = els['shifter-active-counter'];
assert.strictEqual(counter.textContent, '2 / 3 ON',
  `active counter mismatch: ${counter.textContent}`);

const layer = els['shifter-hud-layer'];
assert.strictEqual(layer.children.length, 2,
  `only enabled HUD modules should get a chip (expected 2, got ${layer.children.length})`);

const pill = els['shifter-compat-pill'];
assert(pill.textContent.includes('FABRIC 1.21.4'), `compat pill: ${pill.textContent}`);

assert(els['shifter-inspector'].classList.contains('hidden'),
  'inspector must stay hidden while no module is selected');

/* ---- 4. search filter must narrow the grid ------------------------------ */
vm.runInContext(`shifterState.search = 'fullbright'; renderShifterStudio();`, context);
assert.strictEqual(grid.children.length, 1, 'search filter must narrow the module grid');
vm.runInContext(`shifterState.search = ''; shifterState.inspectId = 'fps'; renderShifterStudio();`, context);
assert(!els['shifter-inspector'].classList.contains('hidden'), 'inspector opens for selected module');
assert.strictEqual(els['shifter-inspector-name'].textContent, 'FPS Counter — Settings');

console.log('Shifter studio renderer: catalog parity, refresh, filter and inspector passed');
