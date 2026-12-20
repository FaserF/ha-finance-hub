import { html, svg, type TemplateResult } from "lit";
import type { SnapshotPoint } from "../../shared/types";

export const fmtEur = (n: number | undefined | null, decimals = 0): string =>
  new Intl.NumberFormat("de-DE", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Number(n || 0));

export const fmtPct = (n: number | undefined | null, signed = true): string => {
  const v = Number(n || 0);
  const sign = signed && v > 0 ? "+" : "";
  return `${sign}${v.toFixed(2)}%`;
};

export const fmtDate = (iso: string | undefined | null, locale = "de-DE"): string => {
  if (!iso) return "—";
  const raw = String(iso).slice(0, 10);
  const parts = raw.split("-");
  if (parts.length !== 3) return raw;
  const dt = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  if (Number.isNaN(dt.getTime())) return raw;
  return new Intl.DateTimeFormat(locale || "de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(dt);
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

export function sliceSnapshots(pts: SnapshotPoint[], range: "7D" | "30D" | "90D" | "YTD" | "1Y" | "MAX"): SnapshotPoint[] {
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

export const fmtCompactEur = (n: number): string => {
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M €`;
  if (abs >= 1_000) return `${(n / 1_000).toFixed(abs >= 100_000 ? 0 : 1)}k €`;
  return `${Math.round(n)} €`;
};

function smoothPath(pts: Array<{ x: number; y: number }>): string {
  if (pts.length < 2) return "";
  if (pts.length === 2) return `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)} L ${pts[1].x.toFixed(1)},${pts[1].y.toFixed(1)}`;
  let d = `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[Math.min(pts.length - 1, i + 2)];
    const c1x = p1.x + (p2.x - p0.x) / 6;
    const c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6;
    const c2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C ${c1x.toFixed(1)},${c1y.toFixed(1)} ${c2x.toFixed(1)},${c2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
  }
  return d;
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
): TemplateResult {
  if (slice.length < 2) {
    return html`<div class="empty">Not enough daily history snapshots yet (at least 2 days needed for chart).</div>`;
  }
  const activeVals: number[] = [];
  if (series.net_worth || (!series.depot && !series.cash)) activeVals.push(...slice.map((p) => Number(p.net_worth || 0)));
  if (series.depot) activeVals.push(...slice.map((p) => Number(p.total_depot || 0)));
  if (series.cash) activeVals.push(...slice.map((p) => Number(p.total_cash || 0)));

  const min = Math.min(...activeVals);
  const max = Math.max(...activeVals);
  const span = max - min || 1;
  const w = 740;
  const h = 196;
  const padL = 54;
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
  const nwLine = smoothPath(nwXY);
  const nwArea = `${nwLine} L ${nwXY[nwXY.length - 1].x.toFixed(1)},${h - padY} L ${padL},${h - padY} Z`;
  const depLine = smoothPath(depXY);
  const cashLine = smoothPath(cashXY);

  const activeIdx = hoverIdx !== null && hoverIdx >= 0 && hoverIdx < primaryXY.length ? hoverIdx : primaryXY.length - 1;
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
      <div class="chart-tooltip" style="justify-content:space-between;">
        <div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;">
          <strong>${fmtDate(active.p.date)}</strong>
          <span>Net Worth: <strong>${fmtEur(active.p.net_worth, 2)}</strong></span>
          <span class="${ptDelta >= 0 ? "pos" : "neg"}">(${ptDelta >= 0 ? "+" : ""}${fmtEur(ptDelta, 0)} / ${fmtPct(ptDeltaPct)})</span>
          ${active.p.total_depot !== undefined ? html`<span style="color:#10b981;">Depot: <strong>${fmtEur(active.p.total_depot)}</strong></span>` : ""}
          ${active.p.total_cash !== undefined ? html`<span style="color:#06b6d4;">Cash: <strong>${fmtEur(active.p.total_cash)}</strong></span>` : ""}
          ${active.p.interpolated ? html`<span class="pill warn" style="font-size:0.68rem;">Interpoliert</span>` : active.p.backfilled ? html`<span class="pill" style="font-size:0.68rem;">Backfill</span>` : ""}
        </div>
        ${onToggleSeries
          ? html`
              <div style="display:flex;gap:4px;">
                <button type="button" class="sm ${series.net_worth ? "active" : ""}" @click=${() => onToggleSeries("net_worth")}>Net Worth</button>
                <button type="button" class="sm ${series.depot ? "active" : ""}" @click=${() => onToggleSeries("depot")}>Depot</button>
                <button type="button" class="sm ${series.cash ? "active" : ""}" @click=${() => onToggleSeries("cash")}>Cash</button>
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
              <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.34" />
              <stop offset="65%" stop-color="var(--accent)" stop-opacity="0.09" />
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
              <text x="${padL - 6}" y="${g.y + 3}" text-anchor="end" fill="var(--muted)" font-size="10">${fmtCompactEur(g.val)}</text>
            `,
          )}
          ${series.net_worth ? svg`<path d=${nwArea} fill="url(#fhGrad)" /><path d=${nwLine} fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" />` : ""}
          ${series.depot ? svg`<path d=${depLine} fill="none" stroke="#10b981" stroke-width="2.1" stroke-dasharray="${series.net_worth ? "5 3" : "none"}" stroke-linejoin="round" />` : ""}
          ${series.cash ? svg`<path d=${cashLine} fill="none" stroke="#06b6d4" stroke-width="2.1" stroke-dasharray="${series.net_worth ? "3 3" : "none"}" stroke-linejoin="round" />` : ""}
          <line x1="${active.x}" y1="${padY}" x2="${active.x}" y2="${h - padY}" stroke="var(--accent)" stroke-opacity="0.5" stroke-dasharray="3 3" />
          <line x1="${padL}" y1="${active.y}" x2="${w - padR}" y2="${active.y}" stroke="var(--accent)" stroke-opacity="0.22" stroke-dasharray="3 3" />
          <circle cx="${active.x}" cy="${active.y}" r="8" fill="var(--accent)" fill-opacity="0.18" />
          <circle cx="${active.x}" cy="${active.y}" r="4.5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" />
        </svg>
      `}
      <div style="display:flex;justify-content:space-between;font-size:0.74rem;color:var(--muted);margin-top:4px;padding-left:${padL}px;">
        <span>${fmtDate(slice[0].date)}</span>
        <span>${fmtDate(slice[Math.floor(slice.length / 2)].date)}</span>
        <span>${fmtDate(slice[slice.length - 1].date)}</span>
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
): TemplateResult {
  const positive = segments.filter((s) => s.value > 0);
  const total = positive.reduce((acc, s) => acc + s.value, 0);
  if (total <= 0) {
    return html`<div class="empty">No allocation data available yet.</div>`;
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
    ? `${fmtEur(activeSeg.value)} (${((activeSeg.value / total) * 100).toFixed(1)}%)`
    : centerValue;

  const toggleSeg = (idx: number) => {
    if (!onSelect) return;
    onSelect(selectedIdx === idx ? null : idx);
  };

  return html`
    <div class="donut-layout">
      ${svg`
        <svg width="158" height="158" viewBox="0 0 158 158" style="flex-shrink:0;touch-action:manipulation;cursor:${onSelect ? "pointer" : "default"};"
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
          <text x="79" y="73" text-anchor="middle" fill="currentColor" opacity="0.7" font-size="10">${displayLabel.slice(0, 18)}</text>
          <text x="79" y="92" text-anchor="middle" fill="currentColor" font-size="12" font-weight="700">${displayValue}</text>
        </svg>
      `}
      <div class="donut-legend">
        ${positive.map(
          (seg, idx) => html`
            <button type="button"
              class="legend-row touch-legend ${selectedIdx === idx ? "active" : ""}"
              @click=${() => toggleSeg(idx)}>
              <span><span class="dot" style="background:${seg.color}"></span>${seg.label}</span>
              <span><strong>${fmtEur(seg.value)}</strong> <span class="sub">(${((seg.value / total) * 100).toFixed(1)}%)</span></span>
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
): TemplateResult {
  if (!items.length) return html`<div class="empty">No breakdown data available.</div>`;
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
            <span>${item.label}</span>
            <span class="faserf-num">
              ${item.value !== undefined ? html`<strong class="privacy-val">${fmtEur(item.value)}</strong> · ` : ""}
              <span class="sub">${item.pct.toFixed(1)}%</span>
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
): TemplateResult {
  const months = Array.from(new Set([...Object.keys(dividendsByMonth), ...Object.keys(interestByMonth)]))
    .sort()
    .slice(-12);
  if (!months.length) return html`<div class="empty">No dividend or interest payouts recorded yet.</div>`;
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
          <div title="${m}: Div ${fmtEur(div, 2)} · Int ${fmtEur(intr, 2)}" style="display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end;">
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
      <span><span class="dot" style="background:var(--accent)"></span>Dividends</span>
      <span><span class="dot" style="background:var(--pos)"></span>Interest</span>
    </div>
  `;
}

export function renderIncomeExpenseBars(
  series: Array<{ month: string; income: number; expenses: number }>,
  selectedIdx: number | null = null,
  onSelect?: (idx: number | null) => void,
): TemplateResult {
  if (!series.length) return html`<div class="empty">No monthly cashflow history yet.</div>`;
  const maxVal = Math.max(...series.flatMap((s) => [s.income, s.expenses]), 1);
  const activeIdx = selectedIdx !== null && selectedIdx >= 0 && selectedIdx < series.length ? selectedIdx : series.length - 1;
  const active = series[activeIdx];
  const net = active.income - active.expenses;
  const savRate = active.income > 0 ? (net / active.income) * 100 : 0;
  const scrollable = series.length > 14;
  return html`
    <div>
      <div class="chart-tooltip" style="margin-bottom:6px;">
        <strong>${active.month}</strong>
        <span style="color:var(--pos);">In: <strong>${fmtEur(active.income, 2)}</strong></span>
        <span style="color:var(--neg);">Out: <strong>${fmtEur(active.expenses, 2)}</strong></span>
        <span class="${net >= 0 ? "pos" : "neg"}">Net: <strong>${fmtEur(net, 2)}</strong> (${savRate.toFixed(1)}%)</span>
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
                style="background:${isSel ? "rgba(99,102,241,0.08)" : "transparent"};border:none;border-radius:8px;padding:3px 2px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end;opacity:${isSel ? 1 : 0.76};touch-action:manipulation;">
                <div style="display:flex;gap:3px;align-items:flex-end;height:100px;width:100%;justify-content:center;">
                  <div title="Einnahmen: ${fmtEur(s.income, 2)}" style="width:13px;height:${incH}%;background:linear-gradient(180deg,var(--pos),rgba(16,185,129,0.65));border-radius:4px 4px 0 0;transition:height 0.2s ease;"></div>
                  <div title="Ausgaben: ${fmtEur(s.expenses, 2)}" style="width:13px;height:${expH}%;background:linear-gradient(180deg,var(--neg),rgba(239,68,68,0.65));border-radius:4px 4px 0 0;transition:height 0.2s ease;"></div>
                </div>
                <span class="sub" style="font-size:0.7rem;font-weight:${isSel ? 700 : 400};">${s.month.slice(5)}/${s.month.slice(2, 4)}</span>
              </button>
            `;
          })}
        </div>
      </div>
    </div>
  `;
}

export function renderTwrorChart(
  snapshots: SnapshotPoint[],
  hoverIdx: number | null = null,
  onHover?: (idx: number | null) => void,
): TemplateResult {
  const pts = snapshots.filter((s) => Number(s.total_depot || 0) > 0);
  if (pts.length < 2) {
    return html`<div class="empty">At least 2 days of depot snapshots needed for TWROR chart.</div>`;
  }
  const base = Number(pts[0].total_depot || 1);
  const vals = pts.map((p) => ((Number(p.total_depot || 0) - base) / base) * 100);
  const min = Math.min(...vals, 0);
  const max = Math.max(...vals, 0.1);
  const span = max - min || 1;
  const w = 600;
  const h = 110;
  const xy = vals.map((v, i) => ({
    x: (i / (vals.length - 1)) * w,
    y: h - ((v - min) / span) * (h - 16) - 8,
    v,
    p: pts[i],
  }));
  const zeroY = h - ((0 - min) / span) * (h - 16) - 8;
  const line = smoothPath(xy);
  const area = `${line} L ${w},${zeroY.toFixed(1)} L 0,${zeroY.toFixed(1)} Z`;
  const activeIdx = hoverIdx !== null && hoverIdx >= 0 && hoverIdx < xy.length ? hoverIdx : xy.length - 1;
  const active = xy[activeIdx];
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
      <div class="chart-tooltip">
        <strong>${fmtDate(active.p.date)}</strong>
        <span>TWROR: <strong>${fmtPct(active.v)}</strong></span>
        <span>Depot: <strong>${fmtEur(active.p.total_depot)}</strong></span>
      </div>
      ${svg`
        <svg class="chart touch-chart" style="height:120px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"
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
      <div style="display:flex;justify-content:space-between;font-size:0.74rem;color:var(--muted);">
        <span>${fmtDate(pts[0].date)}</span>
        <span>Min: ${fmtPct(min)} · Max: ${fmtPct(max)}</span>
        <span>${fmtDate(pts[pts.length - 1].date)}</span>
      </div>
    </div>
  `;
}
