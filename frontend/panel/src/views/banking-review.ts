import { html, nothing, type TemplateResult } from "lit";
import { tr } from "../i18n";
import { fmtDate, fmtEur } from "../utils/format";
import type { PanelViewContext } from "./types";

const QUICK_CATS = [
  "Groceries",
  "Dining",
  "Transport",
  "Housing",
  "Utilities",
  "Subscriptions",
  "Insurance",
  "Health",
  "Shopping",
  "Leisure",
  "Salary",
  "Investments",
];

export function renderBankingReviewView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const queue = snap.unclear_queue ?? {};
  const pairs = (queue.uncertain_transfers ?? []) as Array<Record<string, any>>;
  const merchants = (queue.uncategorized_merchants ?? []) as Array<Record<string, any>>;
  const hidden = (queue.hidden_merchants ?? []) as string[];

  if (!pairs.length && !merchants.length && !hidden.length) {
    return html`<div class="card"><div class="empty">${tr(lang, "review_all_clear")}</div></div>`;
  }

  return html`
    ${pairs.length
      ? html`
          <div class="card">
            <div class="card-head">
              <h3 class="card-title">${tr(lang, "review_uncertain_pairs")} (${pairs.length})</h3>
            </div>
            ${pairs.map(
              (p) => html`
                <div class="row-item">
                  <span style="min-width:0;flex:1;">
                    <div style="font-weight:600;">${p.out_name || "—"} → ${p.in_name || "—"}</div>
                    <div class="sub">${fmtDate(p.out_date, locale)} ↔ ${fmtDate(p.in_date, locale)} · Score ${p.score}</div>
                  </span>
                  <span style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
                    <strong class="privacy-val">${fmtEur(p.amount, 2, locale)}</strong>
                    <button type="button" class="primary sm" ?disabled=${ctx.busy}
                      @click=${() => void ctx.callAction({ type: "finance_hub/transfer_pair", action: "confirm", out_id: p.out_id, in_id: p.in_id }, tr(lang, "review_pair_btn"))}>
                      ${tr(lang, "review_pair_btn")}
                    </button>
                    <button type="button" class="sm" ?disabled=${ctx.busy}
                      @click=${() => void ctx.callAction({ type: "finance_hub/transfer_pair", action: "reject", out_id: p.out_id, in_id: p.in_id }, tr(lang, "review_not_transfer"))}>
                      ${tr(lang, "review_not_transfer")}
                    </button>
                  </span>
                </div>
              `,
            )}
          </div>
        `
      : nothing}

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "review_uncat_merchants")} (${merchants.length})</h3>
      </div>
      ${merchants.length
        ? merchants.map(
            (m) => html`
              <div class="row-item" style="flex-wrap:wrap;gap:8px;">
                <span style="min-width:140px;flex:1;">
                  <div style="font-weight:600;">${m.name || m.merchant_key}</div>
                  <div class="sub">${m.count}× · ${fmtDate(m.latest_date, locale)} · <span class="privacy-val">${fmtEur(m.total_amount, 2, locale)}</span></div>
                </span>
                <span style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <select aria-label="Category"
                    @change=${(e: Event) => {
                      const val = (e.target as HTMLSelectElement).value;
                      if (!val) return;
                      void ctx.callAction({ type: "finance_hub/unclear_action", merchant_key: m.merchant_key, action: "categorize", category: val }, val);
                    }}>
                    <option value="">${lang === "de" ? "Kategorie wählen…" : "Pick category…"}</option>
                    ${QUICK_CATS.map((cat) => html`<option value=${cat}>${cat}</option>`)}
                  </select>
                  <button type="button" class="sm" ?disabled=${ctx.busy}
                    @click=${() => void ctx.callAction({ type: "finance_hub/unclear_action", merchant_key: m.merchant_key, action: "hide" }, tr(lang, "review_hide_merchant"))}>
                    ${tr(lang, "review_hide_merchant")}
                  </button>
                </span>
              </div>
            `,
          )
        : html`<div class="empty">${tr(lang, "review_all_clear")}</div>`}
    </div>

    ${hidden.length
      ? html`
          <details class="card ha-disclosure">
            <summary>${tr(lang, "review_hidden_restore")} (${hidden.length})</summary>
            <div style="margin-top:8px;">
              ${hidden.map(
                (h) => html`
                  <div class="row-item">
                    <span>${h}</span>
                    <button type="button" class="sm" @click=${() => void ctx.callAction({ type: "finance_hub/unclear_action", merchant_key: h, action: "unhide" }, tr(lang, "review_restore"))}>${tr(lang, "review_restore")}</button>
                  </div>
                `,
              )}
            </div>
          </details>
        `
      : nothing}
  `;
}
