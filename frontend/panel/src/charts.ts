import { html, svg, type TemplateResult } from "lit";
import type { PortfolioHistoryPoint, SnapshotPoint } from "../../types";
import { type Lang, tr } from "./i18n";
import {
  monotonePath,
  renderDividendCalendarChart,
  renderIncomeExpenseBars,
  renderTwrorChart,
} from "./charts-extra";
import { fmtCompactEur, fmtDate, fmtEur, fmtPct } from "./utils/format";

export {
  fmtCompactEur,
  fmtDate,
  fmtEur,
  fmtPct,
  monotonePath,
  renderDividendCalendarChart,
  renderIncomeExpenseBars,
  renderTwrorChart,
};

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
        <svg class="chart touch-chart" role="img" aria-label=${tr(lang, "total_net_worth")} viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid meet"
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
          ${series.depot ? svg`<path d=${depLine} fill="none" stroke="var(--ok, var(--faserf-ok))" stroke-width="2" stroke-dasharray="${series.net_worth ? "5 3" : "none"}" stroke-linejoin="round" />` : ""}
          ${series.cash ? svg`<path d=${cashLine} fill="none" stroke="var(--info, var(--faserf-info))" stroke-width="2" stroke-dasharray="${series.net_worth ? "3 3" : "none"}" stroke-linejoin="round" />` : ""}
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
        <svg role="img" aria-label=${`${centerLabel}: ${centerValue}`} width="154" height="154" viewBox="0 0 158 158" style="flex-shrink:0;touch-action:manipulation;cursor:${onSelect ? "pointer" : "default"};"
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
