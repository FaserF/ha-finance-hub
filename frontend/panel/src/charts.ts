import { html, svg, type TemplateResult } from "lit";
import type { PortfolioHistoryPoint, SnapshotPoint } from "../../shared/types";
import { type Lang, tr } from "./i18n";
import { fmtCompactEur, fmtDate, fmtEur, fmtPct } from "./utils/format";

export { fmtCompactEur, fmtDate, fmtEur, fmtPct };

export const infoTip = (text: string): TemplateResult => html`
  <button
    type="button"
    class="info-btn"
    title=${text}
    aria-label=${text}
    @click=${(e: Event) => {
      e.stopPropagation();
      const btn = e.currentTarget as HTMLElement;
      const existing = btn.parentElement?.querySelector(".info-pop");
      if (existing) {
        existing.remove();
        return;
      }
      const pop = document.createElement("div");
      pop.className = "info-pop";
      pop.textContent = text;
      btn.insertAdjacentElement("afterend", pop);
    }}
  >i</button>
`;

export interface DonutSegment {
  label: string;
  value: number;
  color: string;
}

export type ChartRange = "7D" | "30D" | "90D" | "YTD" | "1Y" | "MAX";

export function sliceSnapshots(pts: SnapshotPoint[], range: ChartRange): SnapshotPoint[] {
  if (!pts.length) return [];
  if (range === "MAX") return pts;
  if (range === "YTD") {
    const year = new Date().getFullYear().toString();
    const ytd = pts.filter((p) => (p.date || "").startsWith(year));
    return ytd.length >= 2 ? ytd : pts;
  }
  const daysMap: Record<string, number> = { "7D": 7, "30D": 30, "90D": 90, "1Y": 365 };
  return pts.slice(-(daysMap[range] ?? 90));
}

export function slicePortfolioHistory(
  pts: PortfolioHistoryPoint[],
  range: Exclude<ChartRange, "7D">,
): PortfolioHistoryPoint[] {
  if (!pts.length) return [];
  if (range === "MAX") return pts;
  if (range === "YTD") {
    const year = new Date().getFullYear().toString();
    const ytd = pts.filter((p) => (p.date || "").startsWith(year));
    return ytd.length >= 2 ? ytd : pts;
  }
  const daysMap: Record<string, number> = { "30D": 22, "90D": 65, "1Y": 252 };
  return pts.slice(-(daysMap[range] ?? 252));
}

/**
 * Fritsch-Carlson monotone cubic Hermite interpolation (never overshoots min/max or 0).
 */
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

export interface NetWorthSeriesToggle {
  net_worth: boolean;
  depot: boolean;
  cash: boolean;
}

export function renderNetWorthChart(
  slice: SnapshotPoint[],
  hoverIdx: number | null,
  onHover: (idx: number | null) => void,
  series: NetWorthSeriesToggle = { net_worth: true, depot: false, cash: false },
  onToggleSeries?: (key: keyof NetWorthSeriesToggle) => void,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  if (slice.length < 2) {
    return html`<div class="empty">${tr(lang, "not_enough_snaps")}</div>`;
  }
  const activeVals: number[] = [];
  if (series.net_worth || (!series.depot && !series.cash)) {
    activeVals.push(...slice.map((p) => Number(p.net_worth || 0)));
  }
  if (series.depot) activeVals.push(...slice.map((p) => Number(p.total_depot || 0)));
  if (series.cash) activeVals.push(...slice.map((p) => Number(p.total_cash || 0)));

  const rawMin = Math.min(...activeVals);
  const rawMax = Math.max(...activeVals);
  const padVal = Math.max((rawMax - rawMin) * 0.06, rawMax * 0.005 || 1);
  const min = Math.max(0, rawMin - padVal);
  const max = rawMax + padVal;
  const span = max - min || 1;
  const w = 740;
  const h = 196;
  const padL = 56;
  const padR = 10;
  const padY = 16;
  const plotW = w - padL - padR;

  const toXY = (getter: (p: SnapshotPoint) => number) =>
    slice.map((p, i) => ({
      x: padL + (i / (slice.length - 1)) * plotW,
      y: h - ((getter(p) - min) / span) * (h - padY * 2) - padY,
      p,
    }));

  const nwXY = toXY((p) => Number(p.net_worth || 0));
  const depXY = toXY((p) => Number(p.total_depot || 0));
  const cashXY = toXY((p) => Number(p.total_cash || 0));

  const primaryXY = series.net_worth ? nwXY : series.depot ? depXY : cashXY;
  const nwLine = monotonePath(nwXY);
  const nwArea = `${nwLine} L ${nwXY[nwXY.length - 1].x.toFixed(1)},${h - padY} L ${padL},${h - padY} Z`;
  const depLine = monotonePath(depXY);
  const cashLine = monotonePath(cashXY);

  const activeIdx =
    hoverIdx !== null && hoverIdx >= 0 && hoverIdx < primaryXY.length
      ? hoverIdx
      : primaryXY.length - 1;
  const active = primaryXY[activeIdx];
  const baseNw = Number(slice[0].net_worth || 0);
  const curNw = Number(active.p.net_worth || 0);
  const ptDelta = curNw - baseNw;
  const ptDeltaPct = baseNw > 0 ? (ptDelta / baseNw) * 100 : 0;

  const handleMove = (ev: PointerEvent | MouseEvent) => {
    const target = ev.currentTarget as SVGSVGElement;
    const rect = target.getBoundingClientRect();
    if (!rect.width) return;
    const relX = ((ev.clientX - rect.left) / rect.width) * w;
    const ratio = Math.max(0, Math.min(1, (relX - padL) / plotW));
    onHover(Math.round(ratio * (primaryXY.length - 1)));
  };

  return html`
    <div class="chart-wrap">
      <div class="chart-meta-row">
        <div class="chart-tooltip-inline">
          <strong>${fmtDate(active.p.date, locale)}</strong>
          <span class="privacy-val">${fmtEur(active.p.net_worth, 2, locale)}</span>
          <span class="${ptDelta >= 0 ? "pos" : "neg"} privacy-val">${ptDelta >= 0 ? "+" : ""}${fmtEur(ptDelta, 0, locale)} (${fmtPct(ptDeltaPct, true, locale)})</span>
          ${active.p.interpolated ? html`<span class="pill warn" style="font-size:0.68rem;">${tr(lang, "interpolated")}</span>` : ""}
        </div>
        ${onToggleSeries
          ? html`
              <div class="ha-seg-group">
                <button type="button" class="ha-seg-btn ${series.net_worth ? "active" : ""}" @click=${() => onToggleSeries("net_worth")}>${tr(lang, "net_worth_lbl")}</button>
                <button type="button" class="ha-seg-btn ${series.depot ? "active" : ""}" @click=${() => onToggleSeries("depot")}>${tr(lang, "depot_lbl")}</button>
                <button type="button" class="ha-seg-btn ${series.cash ? "active" : ""}" @click=${() => onToggleSeries("cash")}>${tr(lang, "cash_lbl")}</button>
              </div>
            `
          : ""}
      </div>
      ${svg`
        <svg class="chart touch-chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"
          @pointerdown=${(e: PointerEvent) => { (e.currentTarget as Element).setPointerCapture?.(e.pointerId); handleMove(e); }}
          @pointermove=${handleMove}
          @pointerup=${() => onHover(null)}
          @pointercancel=${() => onHover(null)}
          @mouseleave=${() => onHover(null)}>
          <defs>
            <linearGradient id="fhGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.30" />
              <stop offset="70%" stop-color="var(--accent)" stop-opacity="0.06" />
              <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.0" />
            </linearGradient>
          </defs>
          ${[
            { y: padY, val: max },
            { y: h / 2, val: (max + min) / 2 },
            { y: h - padY, val: min },
          ].map(
            (g) => svg`
              <line x1="${padL}" y1="${g.y}" x2="${w - padR}" y2="${g.y}" stroke="var(--border)" stroke-dasharray="4 4" />
              <text x="${padL - 6}" y="${g.y + 3}" text-anchor="end" fill="var(--muted)" font-size="10">${fmtCompactEur(g.val, locale)}</text>
            `,
          )}
          ${series.net_worth ? svg`<path d=${nwArea} fill="url(#fhGrad)" /><path d=${nwLine} fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />` : ""}
          ${series.depot ? svg`<path d=${depLine} fill="none" stroke="#10b981" stroke-width="2" stroke-dasharray="${series.net_worth ? "5 3" : "none"}" stroke-linejoin="round" />` : ""}
          ${series.cash ? svg`<path d=${cashLine} fill="none" stroke="#06b6d4" stroke-width="2" stroke-dasharray="${series.net_worth ? "3 3" : "none"}" stroke-linejoin="round" />` : ""}
          <line x1="${active.x}" y1="${padY}" x2="${active.x}" y2="${h - padY}" stroke="var(--accent)" stroke-opacity="0.42" stroke-dasharray="3 3" />
          <circle cx="${active.x}" cy="${active.y}" r="8" fill="var(--accent)" fill-opacity="0.16" />
          <circle cx="${active.x}" cy="${active.y}" r="4.5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" />
        </svg>
      `}
      <div class="chart-axis-x" style="padding-left:${padL}px;">
        <span>${fmtDate(slice[0].date, locale)}</span>
        <span>${fmtDate(slice[Math.floor(slice.length / 2)].date, locale)}</span>
        <span>${fmtDate(slice[slice.length - 1].date, locale)}</span>
      </div>
    </div>
  `;
}

export function renderDonutChart(
  segments: DonutSegment[],
  centerLabel: string,
  centerValue: string,
  selectedIdx: number | null = null,
  onSelect?: (idx: number | null) => void,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  const positive = segments.filter((s) => s.value > 0);
  const total = positive.reduce((acc, s) => acc + s.value, 0);
  if (total <= 0) {
    return html`<div class="empty">${tr(lang, "no_data")}</div>`;
  }
  const r = 56;
  const circ = 2 * Math.PI * r;
  let offset = 0;
  const activeSeg =
    selectedIdx !== null && selectedIdx >= 0 && selectedIdx < positive.length
      ? positive[selectedIdx]
      : null;
  const displayLabel = activeSeg ? activeSeg.label : centerLabel;
  const displayValue = activeSeg
    ? `${fmtEur(activeSeg.value, 0, locale)} (${((activeSeg.value / total) * 100).toFixed(1)}%)`
    : centerValue;

  const toggleSeg = (idx: number) => {
    if (!onSelect) return;
    onSelect(selectedIdx === idx ? null : idx);
  };

  return html`
    <div class="donut-layout">
      ${svg`
        <svg width="154" height="154" viewBox="0 0 158 158" style="flex-shrink:0;touch-action:manipulation;cursor:${onSelect ? "pointer" : "default"};"
          @click=${() => onSelect && onSelect(null)}>
          <circle cx="79" cy="79" r="${r}" fill="none" stroke="var(--surface-2)" stroke-width="18" />
          ${positive.map((seg, idx) => {
            const frac = seg.value / total;
            const dash = frac * circ;
            const curOffset = offset;
            offset += dash;
            const isSel = selectedIdx === idx;
            const dim = selectedIdx !== null && !isSel;
            return svg`
              <circle cx="79" cy="79" r="${r}" fill="none"
                stroke="${seg.color}" stroke-width="${isSel ? 23 : 18}"
                opacity="${dim ? 0.42 : 1}"
                style="transition:stroke-width 0.16s ease, opacity 0.16s ease;"
                stroke-dasharray="${dash.toFixed(2)} ${(circ - dash).toFixed(2)}"
                stroke-dashoffset="${(-curOffset).toFixed(2)}"
                transform="rotate(-90 79 79)"
                @click=${(e: Event) => { e.stopPropagation(); toggleSeg(idx); }} />
            `;
          })}
          <text x="79" y="73" text-anchor="middle" fill="currentColor" opacity="0.68" font-size="10">${displayLabel.slice(0, 18)}</text>
          <text x="79" y="92" text-anchor="middle" fill="currentColor" font-size="12" font-weight="700">${displayValue}</text>
        </svg>
      `}
      <div class="donut-legend">
        ${positive.map(
          (seg, idx) => html`
            <button type="button"
              class="legend-row touch-legend ${selectedIdx === idx ? "active" : ""}"
              @click=${() => toggleSeg(idx)}>
              <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;"><span class="dot" style="background:${seg.color}"></span>${seg.label}</span>
              <span class="faserf-num nowrap"><strong class="privacy-val">${fmtEur(seg.value, 0, locale)}</strong> <span class="sub">(${((seg.value / total) * 100).toFixed(1)}%)</span></span>
            </button>
          `,
        )}
      </div>
    </div>
  `;
}

export function renderHorizontalBars(
  items: Array<{ label: string; pct: number; value?: number }>,
  color = "var(--accent)",
  onSelect?: (label: string) => void,
  lang: Lang = "de",
  locale = "de-DE",
): TemplateResult {
  if (!items.length) return html`<div class="empty">${tr(lang, "no_breakdown")}</div>`;
  const maxPct = Math.max(...items.map((i) => i.pct), 1);
  return html`
    ${items.slice(0, 12).map(
      (item) => html`
        <div
          class="bar-row ${onSelect ? "bar-row-clickable" : ""}"
          role=${onSelect ? "button" : "presentation"}
          tabindex=${onSelect ? "0" : "-1"}
          @click=${() => onSelect?.(item.label)}
          @keydown=${(e: KeyboardEvent) => {
            if (onSelect && (e.key === "Enter" || e.key === " ")) {
              e.preventDefault();
              onSelect(item.label);
            }
          }}
        >
          <div class="bar-head">
            <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${item.label}</span>
            <span class="faserf-num nowrap">
              ${item.value !== undefined ? html`<strong class="privacy-val">${fmtEur(item.value, 0, locale)}</strong> · ` : ""}
              <span class="sub">${item.pct.toFixed(1).replace(".", locale.startsWith("de") ? "," : ".")}%</span>
            </span>
          </div>
          <div class="bar-track">
            <div class="bar-fill" style="width:${Math.min(100, (item.pct / maxPct) * 100).toFixed(1)}%;background:${color};"></div>
          </div>
        </div>
      `,
    )}
  `;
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
        <span class="${net >= 0 ? "pos" : "neg"}">Netto: <strong class="privacy-val">${fmtEur(net, 0, locale)}</strong> (${savRate.toFixed(1)}%)</span>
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
        <svg class="chart touch-chart" style="height:142px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"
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
