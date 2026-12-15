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

export function renderNetWorthChart(
  slice: SnapshotPoint[],
  hoverIdx: number | null,
  onHover: (idx: number | null) => void,
): TemplateResult {
  if (slice.length < 2) {
    return html`<div class="empty">Not enough daily history snapshots yet (at least 2 days needed for chart).</div>`;
  }
  const vals = slice.map((p) => Number(p.net_worth || 0));
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const w = 720;
  const h = 180;
  const padY = 14;

  const xy = slice.map((p, i) => ({
    x: (i / (slice.length - 1)) * w,
    y: h - ((Number(p.net_worth || 0) - min) / span) * (h - padY * 2) - padY,
    p,
  }));

  const line = `M ${xy.map((pt) => `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" L ")}`;
  const area = `${line} L ${w},${h} L 0,${h} Z`;
  const activeIdx = hoverIdx !== null && hoverIdx >= 0 && hoverIdx < xy.length ? hoverIdx : xy.length - 1;
  const active = xy[activeIdx];

  const handleMove = (ev: PointerEvent | MouseEvent) => {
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
        <span>Net Worth: <strong>${fmtEur(active.p.net_worth, 2)}</strong></span>
        ${active.p.total_depot !== undefined ? html`<span>Depot: <strong>${fmtEur(active.p.total_depot)}</strong></span>` : ""}
        ${active.p.total_cash !== undefined ? html`<span>Cash: <strong>${fmtEur(active.p.total_cash)}</strong></span>` : ""}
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
              <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.01" />
            </linearGradient>
          </defs>
          <line x1="0" y1="${padY}" x2="${w}" y2="${padY}" stroke="var(--border)" stroke-dasharray="4 4" />
          <line x1="0" y1="${h / 2}" x2="${w}" y2="${h / 2}" stroke="var(--border)" stroke-dasharray="4 4" />
          <line x1="0" y1="${h - padY}" x2="${w}" y2="${h - padY}" stroke="var(--border)" stroke-dasharray="4 4" />
          <path d=${area} fill="url(#fhGrad)" />
          <path d=${line} fill="none" stroke="var(--accent)" stroke-width="2.6" stroke-linejoin="round" />
          <line x1="${active.x}" y1="0" x2="${active.x}" y2="${h}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="3 3" />
          <circle cx="${active.x}" cy="${active.y}" r="5" fill="var(--accent)" stroke="var(--surface)" stroke-width="2" />
        </svg>
      `}
      <div style="display:flex;justify-content:space-between;font-size:0.74rem;color:var(--muted);margin-top:4px;">
        <span>${fmtDate(slice[0].date)}</span>
        <span>Min: ${fmtEur(min)} · Max: ${fmtEur(max)}</span>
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
): TemplateResult {
  if (!items.length) return html`<div class="empty">No breakdown data available.</div>`;
  const maxPct = Math.max(...items.map((i) => i.pct), 1);
  return html`
    ${items.slice(0, 12).map(
      (item) => html`
        <div class="bar-row">
          <div class="bar-head">
            <span>${item.label}</span>
            <span>
              ${item.value !== undefined ? html`<strong>${fmtEur(item.value)}</strong> · ` : ""}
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

export function renderIncomeExpenseBars(
  series: Array<{ month: string; income: number; expenses: number }>,
  selectedIdx: number | null = null,
  onSelect?: (idx: number | null) => void,
): TemplateResult {
  if (!series.length) return html`<div class="empty">No monthly cashflow history yet.</div>`;
  const maxVal = Math.max(...series.flatMap((s) => [s.income, s.expenses]), 1);
  const activeIdx = selectedIdx !== null && selectedIdx >= 0 && selectedIdx < series.length ? selectedIdx : series.length - 1;
  const active = series[activeIdx];
  return html`
    <div>
      <div class="chart-tooltip" style="margin-bottom:6px;">
        <strong>${active.month}</strong>
        <span style="color:var(--pos);">In: <strong>${fmtEur(active.income, 2)}</strong></span>
        <span style="color:var(--neg);">Out: <strong>${fmtEur(active.expenses, 2)}</strong></span>
        <span>Net: <strong>${fmtEur(active.income - active.expenses, 2)}</strong></span>
      </div>
      <div style="display:grid;grid-template-columns:repeat(${series.length},minmax(0,1fr));gap:8px;align-items:end;height:132px;padding-top:8px;">
        ${series.map((s, idx) => {
          const incH = Math.max(4, Math.round((s.income / maxVal) * 100));
          const expH = Math.max(4, Math.round((s.expenses / maxVal) * 100));
          const isSel = idx === activeIdx;
          return html`
            <button type="button"
              @click=${() => onSelect && onSelect(selectedIdx === idx ? null : idx)}
              style="background:transparent;border:none;padding:2px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:4px;height:100%;justify-content:flex-end;opacity:${isSel ? 1 : 0.72};touch-action:manipulation;">
              <div style="display:flex;gap:4px;align-items:flex-end;height:98px;width:100%;justify-content:center;">
                <div title="Einnahmen: ${fmtEur(s.income, 2)}" style="width:14px;height:${incH}%;background:var(--pos);border-radius:4px 4px 0 0;"></div>
                <div title="Ausgaben: ${fmtEur(s.expenses, 2)}" style="width:14px;height:${expH}%;background:var(--neg);border-radius:4px 4px 0 0;"></div>
              </div>
              <span class="sub" style="font-size:0.72rem;font-weight:${isSel ? 700 : 400};">${s.month.slice(5)}/${s.month.slice(2, 4)}</span>
            </button>
          `;
        })}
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
  const line = `M ${xy.map((pt) => `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" L ")}`;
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
