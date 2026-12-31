import { html, nothing, svg, type TemplateResult } from "lit";
import type { PositionItem } from "../../types";
import { type Lang, tr } from "./i18n";
import { fmtEur, fmtPct, getBankBrand } from "./utils/format";

export function renderAssetLogo(name?: string, logoUrl?: string): TemplateResult {
  const label = (name || "?").trim();
  const initials = label.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase() || "?";
  return html`<span class="asset-logo-wrap"><span>${initials}</span>${logoUrl ? html`<img src=${logoUrl} alt="" loading="lazy" style="position:absolute;inset:0;" @error=${(e: Event) => { (e.target as HTMLImageElement).style.display = "none"; }} />` : nothing}</span>`;
}

export function renderBankBadgeEl(name?: string): TemplateResult {
  const b = getBankBrand(name);
  return html`<span class="ha-brand-badge" style="background:${b.bg};color:${b.fg};">${b.initials}</span>`;
}

export interface BookingModalProps {
  open: boolean;
  lang: Lang;
  busy: boolean;
  txEditId: string;
  txType: "expense" | "income" | "transfer";
  txAmt: string;
  txDate: string;
  txCat: string;
  txAcc: string;
  txPaymentMethod: string;
  txNote: string;
  onClose: () => void;
  onPatch: (patch: Record<string, unknown>) => void;
  onNoteInput?: (note: string) => void;
  onSave: () => Promise<void>;
}

let _suggestTimer: number | undefined;
export function scheduleCategorySuggest(host: any, text: string): void {
  if (_suggestTimer) window.clearTimeout(_suggestTimer);
  const q = text.trim();
  if (q.length < 3 || !host?.hass?.callWS || host._txEditId) return;
  _suggestTimer = window.setTimeout(() => {
    void host.hass.callWS({ type: "finance_hub/suggest_category", text: q, tx_type: host._txType })
      .then((res: { category?: string | null }) => { if (res?.category && !host._txEditId) host._txCat = res.category; })
      .catch(() => undefined);
  }, 250);
}

export function renderBookingModal(p: BookingModalProps): TemplateResult | typeof nothing {
  if (!p.open) return nothing;
  const { lang } = p;
  const modalTitle = p.txEditId ? tr(lang, "edit_booking") : tr(lang, "new_booking");
  const catLbl = lang === "de" ? "Kategorie" : "Category";
  const accLbl = lang === "de" ? "Konto" : "Account";
  const payLbl = lang === "de" ? "Zahlungsart" : "Payment Method";
  const noteLbl = lang === "de" ? "Notiz / Empfänger" : "Note / Recipient";
  const dateLbl = lang === "de" ? "Datum" : "Date";
  const amtLbl = lang === "de" ? "Betrag (€)" : "Amount (€)";
  return html`
    <div class="pwa-modal-backdrop" @click=${p.onClose}>
      <div class="pwa-modal" role="dialog" aria-modal="true" aria-label=${modalTitle} @click=${(e: Event) => e.stopPropagation()}>
        <div class="card-head">
          <h3 class="card-title">${modalTitle}</h3>
          <button type="button" class="sm" aria-label=${tr(lang, "close")} @click=${p.onClose}>✕</button>
        </div>
        <div class="ha-seg-group" style="margin-bottom:10px;">
          <button type="button" class="ha-seg-btn ${p.txType === "expense" ? "active" : ""}" @click=${() => p.onPatch({ _txType: "expense" })}>${tr(lang, "expense_lbl")}</button>
          <button type="button" class="ha-seg-btn ${p.txType === "income" ? "active" : ""}" @click=${() => p.onPatch({ _txType: "income" })}>${tr(lang, "income_lbl")}</button>
          <button type="button" class="ha-seg-btn ${p.txType === "transfer" ? "active" : ""}" @click=${() => p.onPatch({ _txType: "transfer" })}>${tr(lang, "transfer_lbl")}</button>
        </div>
        <div class="form-stack" style="margin-top:0;">
          <div class="form-grid" style="margin-top:0;">
            <input type="date" aria-label=${dateLbl} .value=${p.txDate} @input=${(e: Event) => p.onPatch({ _txDate: (e.target as HTMLInputElement).value })} />
            <input type="number" step="0.01" aria-label=${amtLbl} placeholder="€" .value=${p.txAmt} @input=${(e: Event) => p.onPatch({ _txAmt: (e.target as HTMLInputElement).value })} />
          </div>
          <input aria-label=${catLbl} placeholder=${catLbl} .value=${p.txCat} @input=${(e: Event) => p.onPatch({ _txCat: (e.target as HTMLInputElement).value })} />
          <input aria-label=${accLbl} placeholder=${accLbl} .value=${p.txAcc} @input=${(e: Event) => p.onPatch({ _txAcc: (e.target as HTMLInputElement).value })} />
          <input aria-label=${payLbl} placeholder=${payLbl} .value=${p.txPaymentMethod} @input=${(e: Event) => p.onPatch({ _txPaymentMethod: (e.target as HTMLInputElement).value })} />
          <input aria-label=${noteLbl} placeholder=${noteLbl} .value=${p.txNote} @input=${(e: Event) => { const v = (e.target as HTMLInputElement).value; p.onPatch({ _txNote: v }); p.onNoteInput?.(v); }} />
          <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:4px;">
            <button type="button" class="sm" @click=${p.onClose}>${tr(lang, "cancel")}</button>
            <button type="button" class="primary sm" ?disabled=${p.busy || !p.txAmt} @click=${p.onSave}>${tr(lang, "save_lbl")}</button>
          </div>
        </div>
      </div>
    </div>
  `;
}

export interface DetailModalProps {
  pos: PositionItem | null;
  lang: Lang;
  locale: string;
  secChartRange: "1d" | "5d" | "1mo" | "3mo" | "1y";
  secDetailBusy: boolean;
  yahooDetail: Record<string, any> | null;
  informerDetail: Record<string, any> | null;
  onClose: () => void;
  onRangeChange: (pos: PositionItem, r: "1d" | "5d" | "1mo" | "3mo" | "1y") => void;
  onOpenInBookings: (pos: PositionItem) => void;
}

export function renderDetailModal(p: DetailModalProps): TemplateResult | typeof nothing {
  const { pos, lang, locale } = p;
  if (!pos) return nothing;
  const val = Number(pos.market_value ?? pos.value ?? 0);
  const pnl = Number(pos.profit_loss || 0);
  const pct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
  const yah = p.yahooDetail;
  const pts = (yah?.chart_points ?? []) as Array<{ ts: number; close: number }>;
  const spark = pts.length >= 2 ? (() => {
    const mn = Math.min(...pts.map((x) => x.close));
    const mx = Math.max(...pts.map((x) => x.close));
    const sp = mx - mn || 1;
    const d = pts.map((pt, i) => `${i === 0 ? "M" : "L"}${((i / (pts.length - 1)) * 560).toFixed(1)},${(102 - ((pt.close - mn) / sp) * 90).toFixed(1)}`).join(" ");
    return svg`<svg viewBox="0 0 560 110" aria-hidden="true" style="width:100%;height:110px;display:block;margin:6px 0;"><path d="${d}" fill="none" stroke="${pts[pts.length - 1].close >= pts[0].close ? "var(--pos)" : "var(--neg)"}" stroke-width="2.2" /></svg>`;
  })() : nothing;

  const detailTitle = pos.display_name || pos.name || pos.isin || tr(lang, "detail_title");
  return html`
    <div class="pwa-modal-backdrop" @click=${p.onClose}>
      <div class="detail-modal" role="dialog" aria-modal="true" aria-label=${detailTitle} @click=${(e: Event) => e.stopPropagation()}>
        <div class="card-head">
          <div style="display:flex;align-items:center;gap:10px;min-width:0;">
            ${renderAssetLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
            <div style="min-width:0;">
              <h3 class="card-title">${detailTitle}</h3>
              <div class="sub">${pos.isin || pos.ticker || "—"} · ${pos.broker || "—"}</div>
            </div>
          </div>
          <button type="button" class="sm" aria-label=${tr(lang, "close")} @click=${p.onClose}>✕</button>
        </div>
        <div class="grid">
          <div class="kpi"><div class="k">${tr(lang, "value")}</div><div class="v privacy-val">${fmtEur(val, 2, locale)}</div></div>
          <div class="kpi"><div class="k">PnL</div><div class="v ${pnl >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(pnl, 2, locale)}</div><div class="v-sub">${fmtPct(pct, true, locale)}</div></div>
        </div>
        <div class="card" style="padding:10px;background:var(--surface-2);">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <strong class="sub">${tr(lang, "price_chart")}</strong>
            <div class="ha-seg-group">
              ${(["1d", "5d", "1mo", "3mo", "1y"] as const).map((r) => html`<button type="button" class="ha-seg-btn ${p.secChartRange === r ? "active" : ""}" @click=${() => p.onRangeChange(pos, r)}>${r.toUpperCase()}</button>`)}
            </div>
          </div>
          ${p.secDetailBusy ? html`<div class="sub" style="padding:8px 0;">…</div>` : spark}
          <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:6px;">
            ${p.informerDetail?.url ? html`<a href=${p.informerDetail.url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : pos.isin ? html`<a href=${`https://www.finanzfluss.de/informer/suche/?q=${pos.isin}`} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : nothing}
            ${yah?.yahoo_url ? html`<a href=${yah.yahoo_url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_yahoo")}</a>` : nothing}
          </div>
        </div>
        <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:10px;">
          <button type="button" class="sm" @click=${() => p.onOpenInBookings(pos)}>${tr(lang, "open_in_bookings")}</button>
          <button type="button" class="primary sm" @click=${p.onClose}>${tr(lang, "close")}</button>
        </div>
      </div>
    </div>
  `;
}

export function renderPwaModal(
  open: boolean,
  lang: Lang,
  onClose: () => void,
  onInstall: (url: string) => Promise<void>,
): TemplateResult | typeof nothing {
  if (!open) return nothing;
  const url = `${window.location.origin}/api/finance_hub/pwa/`;
  return html`
    <div class="pwa-modal-backdrop" @click=${onClose}>
      <div class="pwa-modal" role="dialog" aria-modal="true" aria-label=${tr(lang, "pwa_shortcut")} @click=${(e: Event) => e.stopPropagation()}>
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "pwa_shortcut")}</h3>
          <button type="button" class="sm" aria-label=${tr(lang, "close")} @click=${onClose}>✕</button>
        </div>
        <div class="form-stack">
          <button type="button" class="primary" @click=${() => void onInstall(url)}>${tr(lang, "pwa_shortcut")}</button>
          <input readonly aria-label=${lang === "de" ? "PWA-URL" : "PWA URL"} .value=${url} />
        </div>
      </div>
    </div>
  `;
}
