// Panel "Energa 24": koszt i zuzycie z faktur, cala historia konta.
// Jedna os na wykresie (koszt w zl), kwota nad kazdym slupkiem, kWh po dotknieciu miesiaca.
const MONTHS = ['sty', 'lut', 'mar', 'kwi', 'maj', 'cze', 'lip', 'sie', 'wrz', 'paź', 'lis', 'gru'];
const num = (v) => { const n = typeof v === 'number' ? v : parseFloat(String(v ?? '').replace(',', '.')); return Number.isFinite(n) ? n : null; };
const pl = (v, d = 0) => v == null ? '–' : v.toLocaleString('pl-PL', { minimumFractionDigits: d, maximumFractionDigits: d });
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mName = (m) => `${MONTHS[+m.slice(5) - 1]} ${m.slice(0, 4)}`;

class Energa24Panel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._year = null; // null = ostatnie 24 miesiace
    this._sel = null;
    this._acct = null;
    this._busy = false;
    this.shadowRoot.addEventListener('click', (ev) => this._click(ev));
  }

  set hass(hass) {
    this._hass = hass;
    const key = this._sources().map((s) => s.last_updated).join('|');
    if (key !== this._key) { this._key = key; this._render(); }
    if (this._menu) { this._menu.hass = hass; }
  }

  set narrow(v) { this._narrow = v; if (this._menu) this._menu.narrow = v; }

  _sources() {
    const h = this._hass;
    if (!h) return [];
    return Object.values(h.states).filter((s) => h.entities?.[s.entity_id]?.platform === 'energa24');
  }

  _accounts() {
    const by = {};
    for (const s of this._sources()) {
      const n = s.attributes.numer_konta;
      if (!n) continue;
      const a = (by[n] = by[n] || { number: n });
      if (Array.isArray(s.attributes.miesiace)) a.months = s.attributes.miesiace;
      if ('znaczenie_znaku' in s.attributes) a.balance = num(s.state);
      if ('suma_niezaplaconych' in s.attributes) a.next = s;
      if ('liczba_faktur' in s.attributes) a.year = s;
    }
    return Object.values(by);
  }

  _click(ev) {
    const el = ev.composedPath().find((n) => n.dataset && n.dataset.a);
    if (!el) return;
    const a = el.dataset.a;
    if (a === 'year') { this._year = el.dataset.y || null; this._sel = null; }
    else if (a === 'month') this._sel = el.dataset.m;
    else if (a === 'acct') { this._acct = el.dataset.n; this._sel = null; }
    else if (a === 'refresh') { this._refresh(); return; }
    this._render();
  }

  async _refresh() {
    if (this._busy) return;
    this._busy = true; this._render();
    try { await this._hass.callService('energa24', 'pobierz_historie', {}); }
    finally { this._busy = false; this._key = null; this._render(); }
  }

  _render() {
    if (!this._hass) return;
    const accts = this._accounts();
    const acct = accts.find((a) => a.number === this._acct) || accts[0];
    const head = `<header><span class="menu"></span><h1>Energa 24</h1>${accts.length > 1 ? `<div class="chips small">${accts.map((a) => `<button data-a="acct" data-n="${esc(a.number)}" class="${a === acct ? 'on' : ''}">${esc(a.number)}</button>`).join('')}</div>` : ''}<button class="refresh" data-a="refresh" ${this._busy ? 'disabled' : ''}>${this._busy ? 'Pobieram…' : 'Pobierz całą historię'}</button></header>`;
    let body;
    if (!acct) body = `<div class="empty">Brak danych z integracji Energa 24. Sprawdź, czy integracja jest skonfigurowana.</div>`;
    else body = this._summary(acct) + this._chart(acct);
    this.shadowRoot.innerHTML = `<style>${CSS}</style>${head}<main>${body}</main>`;
    const slot = this.shadowRoot.querySelector('.menu');
    if (slot) {
      if (!this._menu) this._menu = document.createElement('ha-menu-button');
      this._menu.hass = this._hass; this._menu.narrow = this._narrow;
      slot.appendChild(this._menu);
    }
  }

  _summary(a) {
    const nx = a.next, due = nx && /^\d{4}-\d{2}-\d{2}$/.test(nx.state) ? nx.state : null;
    const late = due && due < new Date().toISOString().slice(0, 10);
    const dueTxt = due ? `${due.slice(8)}.${due.slice(5, 7)}.${due.slice(0, 4)}` : '';
    const amount = nx ? num(nx.attributes.kwota) : null;
    const yr = a.year, n = yr ? num(yr.attributes.liczba_faktur) : null;
    return `<section class="tiles">
      <div class="tile"><span>Saldo</span><b>${pl(a.balance, 2)} zł</b></div>
      <div class="tile${late ? ' late' : ''}"><span>Najbliższa płatność</span><b>${amount == null ? 'brak' : pl(amount, 2) + ' zł'}</b><i>${due ? (late ? 'po terminie · ' : 'termin ') + dueTxt : 'nic do zapłaty'}</i></div>
      <div class="tile"><span>Faktury w ${new Date().getFullYear()}</span><b>${yr ? pl(num(yr.state), 2) + ' zł' : '–'}</b><i>${n == null ? '' : n + ' szt.'}</i></div>
    </section>`;
  }

  _chart(a) {
    const all = (a.months || []).filter((r) => r && /^\d{4}-\d{2}$/.test(r.miesiac)).map((r) => ({ m: r.miesiac, zl: num(r.koszt) || 0, kwh: num(r.kwh) || 0 }));
    if (!all.length) return `<div class="empty">Brak zużycia z faktur. Naciśnij „Pobierz całą historię”.</div>`;
    const yrs = {};
    for (const r of all) { const k = r.m.slice(0, 4); (yrs[k] = yrs[k] || { zl: 0, kwh: 0, n: 0 }).zl += r.zl; yrs[k].kwh += r.kwh; yrs[k].n++; }
    const year = this._year && yrs[this._year] ? this._year : null;
    const rows = year ? all.filter((r) => r.m.startsWith(year)) : all.slice(-24), n = rows.length;
    const sel = rows.find((r) => r.m === this._sel) || rows[n - 1];
    const sumZl = all.reduce((s, r) => s + r.zl, 0), sumK = all.reduce((s, r) => s + r.kwh, 0);
    const chip = (k, label, z, kw) => `<button data-a="year" data-y="${k}" class="${(year || '') === k ? 'on' : ''}"><span>${label}</span><b>${z == null ? 'widok domyślny' : pl(z) + ' zł'}</b><i>${kw == null ? '&nbsp;' : pl(kw) + ' kWh'}</i></button>`;
    const chips = chip('', 'Ostatnie 24 mies.', null, null) + Object.keys(yrs).sort().map((k) => chip(k, `${k}${yrs[k].n < 12 ? ` (${yrs[k].n} mies.)` : ''}`, yrs[k].zl, yrs[k].kwh)).join('');
    const W = 900, H = 260, L = 50, R = 6, T = 24, B = 42, bw = (W - L - R) / n, cw = Math.min(24, bw - 8);
    const step = (mx) => mx <= 600 ? 100 : mx <= 1500 ? 250 : 500;
    const peak = Math.max(1, ...rows.map((r) => r.zl)), st = step(peak), top = Math.ceil(peak / st) * st;
    const y = (v) => H - B - (v / top) * (H - T - B);
    let grid = '';
    for (let v = 0; v <= top; v += st) grid += `<line x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" class="grid"/><text x="${L - 8}" y="${(y(v) + 4).toFixed(1)}" class="axis" text-anchor="end">${pl(v)}${v === top ? ' zł' : ''}</text>`;
    const col = (x, yt, w, h) => { const r = Math.min(4, h, w / 2); return h <= 0 ? '' : `M${x},${H - B}V${yt + r}Q${x},${yt} ${x + r},${yt}H${x + w - r}Q${x + w},${yt} ${x + w},${yt + r}V${H - B}Z`; };
    const bars = rows.map((r, i) => {
      const cx = L + i * bw + bw / 2, yt = y(r.zl), on = r === sel;
      const yr = r.m.endsWith('-01') || i === 0 ? `<text x="${cx.toFixed(1)}" y="${H - 6}" class="axis strong" text-anchor="middle">${r.m.slice(0, 4)}</text>` : '';
      return `<g data-a="month" data-m="${r.m}" class="col${on ? ' on' : ''}"><rect x="${(L + i * bw).toFixed(1)}" y="0" width="${bw.toFixed(1)}" height="${H}" fill="transparent"/><path d="${col(cx - cw / 2, yt, cw, H - B - yt)}"/><text x="${cx.toFixed(1)}" y="${(yt - 6).toFixed(1)}" class="val" text-anchor="middle">${pl(r.zl)}</text><text x="${cx.toFixed(1)}" y="${H - B + 16}" class="axis" text-anchor="middle">${MONTHS[+r.m.slice(5) - 1]}</text>${yr}</g>`;
    }).join('');
    const readout = `<div class="readout"><b>${mName(sel.m)}</b><span><b>${pl(sel.zl)} zł</b></span><span>${pl(sel.kwh)} kWh</span><span>${sel.kwh ? pl(sel.zl / sel.kwh, 2) : '–'} zł/kWh</span><em>dotknij miesiąc, aby zobaczyć szczegóły</em></div>`;
    return `<section class="card"><h2>Koszt prądu z faktur, miesięcznie</h2><div class="chips">${chips}</div>${readout}<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Koszt prądu miesięcznie, ${year || 'ostatnie 24 miesiące'}">${grid}${bars}</svg>
      <p class="foot">Od ${mName(all[0].m)}: ${pl(sumK)} kWh, ${pl(sumZl)} zł (średnio ${pl(sumZl / Math.max(1, sumK), 2)} zł/kWh). Zużycie odczytane z faktur PDF i rozłożone na miesiące proporcjonalnie do dni.</p></section>`;
  }
}

const CSS = `
:host{display:block;min-height:100vh;background:var(--primary-background-color);color:var(--primary-text-color);font-family:var(--paper-font-body1_-_font-family, system-ui, sans-serif)}
header{display:flex;align-items:center;gap:12px;height:56px;padding:0 16px;background:var(--app-header-background-color, var(--primary-color));color:var(--app-header-text-color, #fff)}
header h1{font-size:20px;font-weight:500;margin:0;flex:1}
header .refresh{background:rgba(255,255,255,.18);color:inherit;border:0;border-radius:18px;padding:8px 16px;font:inherit;font-size:14px;cursor:pointer}
header .refresh[disabled]{opacity:.6;cursor:default}
main{max-width:1100px;margin:0 auto;padding:16px;display:grid;gap:16px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}
.tile,.card{background:var(--card-background-color);border-radius:var(--ha-card-border-radius,12px);box-shadow:var(--ha-card-box-shadow,none);border:1px solid var(--divider-color)}
.tile{padding:14px 16px;display:grid;gap:4px}
.tile span{font-size:13px;color:var(--secondary-text-color)}
.tile b{font-size:24px;font-weight:600}
.tile i{font-style:normal;font-size:13px;color:var(--secondary-text-color)}
.tile.late b,.tile.late i{color:var(--error-color,#db4437)}
.card{padding:16px}
.card h2{font-size:16px;font-weight:600;margin:0 0 12px}
.chips{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px;margin:0 0 14px}
.chips.small{display:flex;margin:0}
.chips button{display:grid;gap:2px;text-align:left;background:var(--secondary-background-color);color:var(--primary-text-color);border:0;border-radius:12px;padding:8px 10px;font:inherit;cursor:pointer;box-shadow:inset 0 0 0 1px var(--divider-color)}
.chips button span{font-size:12px;color:var(--secondary-text-color)}
.chips button b{font-size:15px;font-weight:600}
.chips button i{font-style:normal;font-size:12px;color:var(--secondary-text-color)}
.chips button.on{box-shadow:inset 0 0 0 2px #ff9f0a}
.readout{display:flex;flex-wrap:wrap;gap:14px;align-items:baseline;font-size:14px;color:var(--secondary-text-color);margin:0 0 4px}
.readout>b{font-size:16px;color:var(--primary-text-color)}
.readout span b{color:var(--primary-text-color)}
.readout em{margin-left:auto;font-style:normal;font-size:12px}
svg{width:100%;height:auto;display:block}
.grid{stroke:var(--divider-color);stroke-width:1}
.axis{font-size:12px;fill:var(--secondary-text-color)}
.axis.strong{font-weight:600}
.col{cursor:pointer}
.col path{fill:#ff9f0a;opacity:.75}
.col.on path{opacity:1}
.val{font-size:12px;fill:var(--secondary-text-color)}
.col.on .val,.col.on .axis{fill:var(--primary-text-color);font-weight:700}
.foot{font-size:13px;color:var(--secondary-text-color);margin:12px 0 0}
.empty{padding:24px;color:var(--secondary-text-color)}
`;

customElements.define('energa24-panel', Energa24Panel);
