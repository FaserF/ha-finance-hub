import { html, svg, type TemplateResult } from "lit";
import { type Lang, tr } from "./i18n";
import { fmtDate, fmtEur, fmtPct } from "./utils/format";

export function monotonePath(pts: ReadonlyArray<{ x: number; y: number }>): string {
  const n = pts.length;
  if (n < 2) return "";
  if (n === 2) {
    return `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)} L ${pts[1].x.toFixed(1)},${pts[1].y.toFixed(1)}`;
  }
  const dx: number[] = new Array(n - 1);
  const d: number[] = new Array(n - 1);
  for (let i = 0; i < n - 1; i++) {
    dx[i] = pts[i + 1].x - pts[i].x;
    d[i] = dx[i] !== 0 ? (pts[i + 1].y - pts[i].y) / dx[i] : 0;
  }
  const m: number[] = new Array(n);
  m[0] = d[0];
  m[n - 1] = d[n - 2];
  for (let i = 1; i < n - 1; i++) {
    m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2;
  }
  for (let i = 0; i < n - 1; i++) {
    if (Math.abs(d[i]) < 1e-12) {
      m[i] = 0;
      m[i + 1] = 0;
      continue;
    }
    const alpha = m[i] / d[i];
    const beta = m[i + 1] / d[i];
    const sq = alpha * alpha + beta * beta;
    if (sq > 9) {
      const tau = 3 / Math.sqrt(sq);
      m[i] = tau * alpha * d[i];
      m[i + 1] = tau * beta * d[i];
    }
  }
  let path = `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    const c1x = pts[i].x + h;
    const c1y = pts[i].y + m[i] * h;
    const c2x = pts[i + 1].x - h;
    const c2y = pts[i + 1].y - m[i + 1] * h;
    path += ` C ${c1x.toFixed(1)},${c1y.toFixed(1)} ${c2x.toFixed(1)},${c2y.toFixed(1)} ${pts[i + 1].x.toFixed(1)},${pts[i + 1].y.toFixed(1)}`;
  }
  return path;
}

export function renderDividendCalendarChart(
  dividendsByMonth: Record<string, number>,
  interestByMonth: Record<string, number>,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  const months = Array.from(new Set([...Object.keys(dividendsByMonth), ...Object.keys(interestByMonth)]))
    .sort()
    .slice(-12);
  if (!months.length) return html`<div class="empty">${tr(lang, "no_data")}</div>`;
  const totals = months.map((m) => (dividendsByMonth[m] || 0) + (interestByMonth[m] || 0));
  const maxVal = Math.max(...totals, 1);
  return html`
    <div style="display:grid;grid-template-columns:repeat(${months.length},minmax(0,1fr));gap:6px;align-items:end;height:132px;padding-top:10px;">
      ${months.map((m) => {
        const div = Number(dividendsByMonth[m] || 0);
        const intr = Number(interestByMonth[m] || 0);
        const divH = Math.round((div / maxVal) * 92);
        const intH = Math.round((intr / maxVal) * 92);
        return html`
          <div title="${m}: ${fmtEur(div, 2, locale)} / ${fmtEur(intr, 2, locale)}" style="display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end;">
            <div style="display:flex;flex-direction:column-reverse;gap:2px;width:100%;max-width:26px;align-items:center;">
              ${div > 0 ? html`<div style="width:100%;height:${Math.max(4, divH)}px;background:var(--accent);border-radius:3px;"></div>` : ""}
              ${intr > 0 ? html`<div style="width:100%;height:${Math.max(4, intH)}px;background:var(--pos);border-radius:3px;"></div>` : ""}
            </div>
            <span class="sub faserf-num" style="font-size:0.66rem;">${m.slice(5)}/${m.slice(2, 4)}</span>
          </div>
        `;
      })}
    </div>
    <div style="display:flex;gap:14px;font-size:0.74rem;color:var(--muted);margin-top:8px;">
      <span><span class="dot" style="background:var(--accent)"></span>${tr(lang, "dividends")}</span>
      <span><span class="dot" style="background:var(--pos)"></span>${tr(lang, "interest")}</span>
    </div>
  `;
}

export function renderIncomeExpenseBars(
  series: Array<{ month: string; income: number; expenses: number }>,
  selectedIdx: number | null = null,
  onSelect?: (idx: number | null) => void,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  if (!series.length) return html`<div class="empty">${tr(lang, "no_data")}</div>`;
  const maxVal = Math.max(...series.flatMap((s) => [s.income, s.expenses]), 1);
  const activeIdx =
    selectedIdx !== null && selectedIdx >= 0 && selectedIdx < series.length
      ? selectedIdx
      : series.length - 1;
  const active = series[activeIdx];
  const net = active.income - active.expenses;
  const savRate = active.income > 0 ? (net / active.income) * 100 : 0;
  const scrollable = series.length > 14;
  return html`
    <div>
      <div class="chart-tooltip">
        <strong>${active.month}</strong>
        <span style="color:var(--pos);">${tr(lang, "income")}: <strong class="privacy-val">${fmtEur(active.income, 0, locale)}</strong></span>
        <span style="color:var(--neg);">${tr(lang, "expenses")}: <strong class="privacy-val">${fmtEur(active.expenses, 0, locale)}</strong></span>
        <span class="${net >= 0 ? "pos" : "neg"}">${lang === "de" ? "Netto" : "Net"}: <strong class="privacy-val">${fmtEur(net, 0, locale)}</strong> (${savRate.toFixed(1)}%)</span>
      </div>
      <div style="overflow-x:auto;padding-bottom:4px;">
        <div style="display:grid;grid-template-columns:repeat(${series.length},${scrollable ? "minmax(42px,1fr)" : "minmax(0,1fr)"});gap:6px;align-items:end;height:138px;padding-top:8px;${scrollable ? `min-width:${series.length * 46}px;` : ""}">
          ${series.map((s, idx) => {
            const incH = Math.max(4, Math.round((s.income / maxVal) * 100));
            const expH = Math.max(4, Math.round((s.expenses / maxVal) * 100));
            const isSel = idx === activeIdx;
            return html`
              <button type="button"
                @click=${() => onSelect && onSelect(selectedIdx === idx ? null : idx)}
                style="background:${isSel ? "color-mix(in srgb, var(--accent) 12%, transparent)" : "transparent"};border:none;border-radius:8px;padding:3px 2px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end;opacity:${isSel ? 1 : 0.72};touch-action:manipulation;">
                <div style="display:flex;gap:3px;align-items:flex-end;height:100px;width:100%;justify-content:center;">
                  <div style="width:12px;height:${incH}%;background:var(--pos);border-radius:4px 4px 0 0;"></div>
                  <div style="width:12px;height:${expH}%;background:var(--neg);border-radius:4px 4px 0 0;"></div>
                </div>
                <span class="sub faserf-num" style="font-size:0.68rem;font-weight:${isSel ? 700 : 400};">${s.month.slice(5)}/${s.month.slice(2, 4)}</span>
              </button>
            `;
          })}
        </div>
      </div>
    </div>
  `;
}

export function renderTwrorChart(
  pts: Array<{ date: string; total_depot?: number; twror_pct?: number; source?: string }>,
  hoverIdx: number | null = null,
  onHover?: (idx: number | null) => void,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  const valid = pts.filter((s) => Number(s.total_depot || 0) > 0);
  if (valid.length < 2) {
    return html`<div class="empty">${tr(lang, "not_enough_snaps")}</div>`;
  }
  const base = Number(valid[0].total_depot || 1);
  const vals = valid.map((p) => ((Number(p.total_depot || 0) - base) / base) * 100);
  const rawMin = Math.min(...vals, 0);
  const rawMax = Math.max(...vals, 0.1);
  const pad = Math.max((rawMax - rawMin) * 0.08, 0.5);
  const min = rawMin - pad;
  const max = rawMax + pad;
  const span = max - min || 1;
  const w = 640;
  const h = 136;
  const xy = vals.map((v, i) => ({
    x: (i / (vals.length - 1)) * w,
    y: h - ((v - min) / span) * (h - 20) - 10,
    v,
    p: valid[i],
  }));
  const zeroY = h - ((0 - min) / span) * (h - 20) - 10;
  const line = monotonePath(xy);
  const area = `${line} L ${w},${zeroY.toFixed(1)} L 0,${zeroY.toFixed(1)} Z`;
  const activeIdx =
    hoverIdx !== null && hoverIdx >= 0 && hoverIdx < xy.length ? hoverIdx : xy.length - 1;
  const active = xy[activeIdx];
  const isMarket = valid.some(
    (p) => p.source === "market_reconstructed" || p.source === "yahoo_reconstructed",
  );

  const handleMove = (ev: PointerEvent | MouseEvent) => {
    if (!onHover) return;
    const target = ev.currentTarget as SVGSVGElement;
    const rect = target.getBoundingClientRect();
    if (!rect.width) return;
    const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    onHover(Math.round(ratio * (xy.length - 1)));
  };

  return html`
    <div class="chart-wrap">
      <div class="chart-meta-row">
        <div class="chart-tooltip-inline">
          <strong>${fmtDate(active.p.date, locale)}</strong>
          <span class="${active.v >= 0 ? "pos" : "neg"}"><strong>${fmtPct(active.v, true, locale)}</strong></span>
          <span class="sub privacy-val">${fmtEur(active.p.total_depot, 0, locale)}</span>
        </div>
        <span class="pill" style="font-size:0.68rem;">${isMarket ? tr(lang, "market_backfill_note") : tr(lang, "live_snaps_note")}</span>
      </div>
      ${svg`
        <svg class="chart touch-chart" role="img" aria-label=${tr(lang, "positions_twror")} style="height:auto;aspect-ratio:640/136;max-height:160px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet"
          @pointerdown=${(e: PointerEvent) => { (e.currentTarget as Element).setPointerCapture?.(e.pointerId); handleMove(e); }}
          @pointermove=${handleMove}
          @pointerup=${() => onHover && onHover(null)}
          @pointercancel=${() => onHover && onHover(null)}
          @mouseleave=${() => onHover && onHover(null)}>
          <defs>
            <linearGradient id="fhTwrorGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.28" />
              <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          <line x1="0" y1="${zeroY.toFixed(1)}" x2="${w}" y2="${zeroY.toFixed(1)}" stroke="var(--border)" stroke-dasharray="4 4" />
          <path d=${area} fill="url(#fhTwrorGrad)" />
          <path d=${line} fill="none" stroke="var(--accent)" stroke-width="2.4" stroke-linejoin="round" />
          <line x1="${active.x}" y1="0" x2="${active.x}" y2="${h}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="3 3" />
          <circle cx="${active.x}" cy="${active.y}" r="4.5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" />
        </svg>
      `}
      <div class="chart-axis-x">
        <span>${fmtDate(valid[0].date, locale)}</span>
        <span>Min: ${fmtPct(rawMin, true, locale)} · Max: ${fmtPct(rawMax, true, locale)}</span>
        <span>${fmtDate(valid[valid.length - 1].date, locale)}</span>
      </div>
    </div>
  `;
}
