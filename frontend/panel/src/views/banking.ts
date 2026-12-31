import { html, nothing, type TemplateResult } from "lit";
import { tr } from "../i18n";
import { fmtDate, fmtEur, fmtPct, formatAccountCategory } from "../utils/format";
import { renderBankingReviewView } from "./banking-review";
import type { PanelViewContext } from "./types";

export function renderBankingView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const bkSub = String(ctx.uiState.bankingSub || "transactions");
  const reviewCount = Number(snap.unclear_queue?.total_count ?? 0);
  const renderSubTabs = () => html`
    <div class="chip-strip" style="margin-bottom:10px;">
      <button type="button" class="sm ${bkSub === "transactions" ? "active" : ""}" @click=${() => ctx.setUiState({ bankingSub: "transactions" })}>${tr(lang, "bk_sub_tx")}</button>
      <button type="button" class="sm ${bkSub === "review" ? "active" : ""}" @click=${() => ctx.setUiState({ bankingSub: "review" })}>
        ${tr(lang, "bk_sub_review")}${reviewCount > 0 ? html` <span class="pill warn">${reviewCount}</span>` : nothing}
      </button>
    </div>
  `;
  if (bkSub === "review") {
    return html`${renderSubTabs()}${renderBankingReviewView(ctx)}`;
  }
  const hiddenSet = new Set((snap.hidden_accounts ?? []).map((a) => String(a).toLowerCase()));
  const showHidden = Boolean(ctx.uiState.showHiddenAccs);
  const p = snap.portfolio;
  const banks = ctx.allBanks();
  const cashAccs = (p?.cash_accounts ?? []).filter((a) => {
    if (!ctx.matchesBank(a.broker || a.name)) return false;
    const aid = String((a as { id?: string; account_id?: string }).id || (a as { account_id?: string }).account_id || "").toLowerCase();
    return showHidden || !aid || !hiddenSet.has(aid);
  });
  const depots = (p?.depots_list ?? []).filter((d) => {
    if (d.kind !== "depot" || !ctx.matchesBank(d.broker || d.name)) return false;
    const did = String((d as { id?: string }).id || "").toLowerCase();
    return showHidden || !did || !hiddenSet.has(did);
  });
  const positions = (p?.all_positions ?? []).filter((pos) => ctx.matchesBank(pos.broker));
  const txs = (snap.transactions ?? []).filter((t) => {
    if (!ctx.globalBank) return true;
    return `${t.applicant_name || ""} ${t.purpose || ""} ${t.account_id || ""}`
      .toLowerCase()
      .includes(ctx.globalBank.toLowerCase());
  });

  // Account Drill-Down Detail View (activates Back button in topbar)
  const rawActive = ctx.bankingAcc;
  if (rawActive) {
    const acc = rawActive;
    const isDepot = acc.kind === "depot";
    const accBroker = String(acc.broker || acc.name || "").toLowerCase();
    const accIban = String((acc as { iban?: string }).iban || "").toLowerCase().replace(/\s+/g, "");
    const accId = String((acc as { id?: string; account_id?: string }).id || (acc as { account_id?: string }).account_id || "").toLowerCase();
    const accPositions = positions.filter((pos) => {
      const b = String(pos.broker || "").toLowerCase();
      const pid = String((pos as { account_id?: string }).account_id || "").toLowerCase();
      return (accId && pid === accId) || (accBroker && (b.includes(accBroker) || accBroker.includes(b)));
    });
    const accTxs = txs.filter((t) => {
      const tIban = String((t as { iban?: string }).iban || "").toLowerCase().replace(/\s+/g, "");
      const tAcc = String(t.account_id || "").toLowerCase();
      if (accIban && tIban) return tIban === accIban;
      if (accId && tAcc) return tAcc === accId || tAcc.includes(accId);
      return accBroker ? tAcc.includes(accBroker) || String(t.purpose || "").toLowerCase().includes(accBroker) : true;
    });
    return html`
      <div class="card">
        <div class="card-head">
          <span style="display:flex;align-items:center;gap:10px;">
            ${ctx.renderBankBadge(acc.broker || acc.name)}
            <span>
              <h3 class="card-title" style="margin:0;">${acc.name}</h3>
              <div class="sub">
                ${acc.broker || "Bank"} · ${formatAccountCategory(acc.account_category || acc.kind, lang)}
                ${acc.interest_rate ? ` · ${Number(acc.interest_rate).toFixed(2).replace(".", locale.startsWith("de") ? "," : ".")}% p.a.` : ""}
              </div>
            </span>
          </span>
        </div>
        <div class="hero faserf-num privacy-val">${fmtEur(acc.balance, 2, locale)}</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
          <button type="button" class="primary sm" @click=${() => ctx.openAddBooking()}>${tr(lang, "add_booking")}</button>
          <button type="button" class="sm" @click=${() => ctx.setTab("more", "interest")}>% ${tr(lang, "interest")}</button>
          ${accId ? html`<button type="button" class="sm" @click=${() => void ctx.callAction({ type: "finance_hub/toggle_account_hidden", account_id: accId, hidden: !hiddenSet.has(accId) }, tr(lang, hiddenSet.has(accId) ? "unhide_account" : "hide_account"))}>${tr(lang, hiddenSet.has(accId) ? "unhide_account" : "hide_account")}</button>` : nothing}
          <button type="button" class="sm" @click=${() => ctx.setState({ _bankingAcc: null })}>${tr(lang, "close")}</button>
        </div>
      </div>

      ${isDepot
        ? html`
            <div class="card">
              <div class="card-head"><h3 class="card-title">${tr(lang, "holdings")} (${accPositions.length})</h3></div>
              ${accPositions.length === 0
                ? html`<div class="empty">${lang === "de" ? "Keine Positionen für dieses Depot gefunden." : "No holdings found for this depot."}</div>`
                : accPositions.map((pos) => {
                const val = Number(pos.market_value ?? pos.value ?? 0);
                const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
                return html`
                  <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.openSecurityDetail(pos)} @keydown=${(e: KeyboardEvent) => {
                    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.openSecurityDetail(pos); }
                  }}>
                    <span style="display:flex;align-items:center;gap:9px;min-width:0;">
                      ${ctx.renderLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
                      <span style="min-width:0;">
                        <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${pos.display_name || pos.name || pos.isin}</div>
                        <div class="sub">${pos.isin || ""}</div>
                      </span>
                    </span>
                    <span class="row-amount" style="flex-direction:column;align-items:flex-end;gap:1px;">
                      <strong class="privacy-val">${fmtEur(val, 2, locale)}</strong>
                      <span class="${pnlPct >= 0 ? "pos" : "neg"}" style="font-size:0.74rem;">${fmtPct(pnlPct, true, locale)}</span>
                    </span>
                  </div>
                `;
              })}
            </div>
          `
        : html`
            <div class="card">
              <div class="card-head"><h3 class="card-title">${tr(lang, "recent_transfers")} (${accTxs.length})</h3></div>
              ${accTxs.length === 0
                ? html`<div class="empty">${lang === "de" ? "Keine Buchungen für dieses Konto." : "No transactions for this account."}</div>`
                : accTxs.slice(0, 20).map((t) => html`
                <div class="row-item">
                  <span style="display:flex;align-items:center;gap:9px;min-width:0;flex:1;">
                    ${t.logo_url ? ctx.renderLogo(t.display_name || t.applicant_name || "", t.logo_url) : nothing}
                    <span style="min-width:0;">
                      <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${t.display_name || t.applicant_name || t.purpose || "—"}</div>
                      <div class="sub">${fmtDate(t.date, locale)} · <span class="pill">${t.category || tr(lang, "other")}</span></div>
                    </span>
                  </span>
                  <span class="row-amount ${Number(t.amount || 0) >= 0 ? "pos" : "neg"} privacy-val">
                    <strong>${fmtEur(t.amount, 2, locale)}</strong>
                  </span>
                </div>
              `)}
            </div>
          `}
    `;
  }

  const totalCash = cashAccs.reduce((s, a) => s + Number(a.balance || 0), 0);
  const totalDepot = depots.reduce((s, d) => s + Number(d.balance || 0), 0);
  const totalAll = totalCash + totalDepot;

  // Separate active accounts from 0 € inactive accounts (collapsed by default)
  const activeCash = cashAccs.filter((a) => Math.abs(Number(a.balance || 0)) >= 0.01);
  const zeroCash = cashAccs.filter((a) => Math.abs(Number(a.balance || 0)) < 0.01);
  const activeDepots = depots.filter((d) => Math.abs(Number(d.balance || 0)) >= 0.01);
  const zeroDepots = depots.filter((d) => Math.abs(Number(d.balance || 0)) < 0.01);
  const zeroAll = [...zeroCash, ...zeroDepots];

  const renderCashRow = (a: (typeof cashAccs)[number]) => html`
    <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.setState({ _bankingAcc: a })} @keydown=${(e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.setState({ _bankingAcc: a }); }
    }}>
      <span style="display:flex;align-items:center;gap:10px;min-width:0;">
        ${ctx.renderBankBadge(a.broker || a.name)}
        <span style="min-width:0;">
          <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${a.name}</div>
          <div class="sub">
            ${a.broker || "Bank"} · ${formatAccountCategory(a.account_category || a.account_type, lang)}
            ${a.interest_rate ? ` · ${Number(a.interest_rate).toFixed(2).replace(".", locale.startsWith("de") ? "," : ".")}% p.a.` : ""}
          </div>
        </span>
      </span>
      <span class="row-amount privacy-val"><strong>${fmtEur(a.balance, 2, locale)}</strong><span class="sub">›</span></span>
    </div>
  `;

  const renderDepotRow = (d: (typeof depots)[number]) => html`
    <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.setState({ _bankingAcc: d })} @keydown=${(e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.setState({ _bankingAcc: d }); }
    }}>
      <span style="display:flex;align-items:center;gap:10px;min-width:0;">
        ${ctx.renderBankBadge(d.broker || d.name)}
        <span style="min-width:0;">
          <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${d.name}</div>
          <div class="sub">${d.broker || "Depot"} · ${formatAccountCategory("depot", lang)}</div>
        </span>
      </span>
      <span class="row-amount privacy-val"><strong>${fmtEur(d.balance, 2, locale)}</strong><span class="sub">›</span></span>
    </div>
  `;

  return html`
    ${renderSubTabs()}
    <div class="chip-strip">
      <button type="button" class="sm ${!ctx.globalBank ? "active" : ""}" @click=${() => ctx.setState({ _globalBank: "" })}>
        ${tr(lang, "all_banks_short")}
      </button>
      ${banks.map((b) => html`
        <button type="button" class="sm ${ctx.globalBank === b ? "active" : ""}" @click=${() => ctx.setState({ _globalBank: ctx.globalBank === b ? "" : b })}>
          ${b}
        </button>
      `)}
    </div>

    <div class="card" style="background:linear-gradient(135deg, color-mix(in srgb, var(--accent) 16%, var(--surface)), var(--surface));">
      <div class="k">${ctx.globalBank || tr(lang, "all_banks_short")}</div>
      <div class="hero faserf-num privacy-val">${fmtEur(totalAll, 2, locale)}</div>
      <div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:12px;font-size:0.84rem;">
        <span><span class="sub">${tr(lang, "liquid_cash")}:</span> <strong class="privacy-val">${fmtEur(totalCash, 2, locale)}</strong></span>
        <span><span class="sub">${tr(lang, "invested_depot")}:</span> <strong class="privacy-val">${fmtEur(totalDepot, 2, locale)}</strong></span>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button type="button" class="primary sm" @click=${() => ctx.openAddBooking()}>${tr(lang, "add_booking")}</button>
        <button type="button" class="sm" @click=${() => ctx.setTab("more", "interest")}>% ${tr(lang, "interest")}</button>
        <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.callAction({ type: "finance_hub/sync_now" }, tr(lang, "sync_now"))}>↻ ${tr(lang, "sync_now")}</button>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "accounts_pockets")} (${activeCash.length + activeDepots.length})</h3>
          ${hiddenSet.size > 0
            ? html`<button type="button" class="sm ${showHidden ? "active" : ""}" @click=${() => ctx.setUiState({ showHiddenAccs: !showHidden })}>${showHidden ? (lang === "de" ? "Ausgeblendete verbergen" : "Hide hidden") : `${lang === "de" ? "Ausgeblendete" : "Hidden"} (${hiddenSet.size})`}</button>`
            : nothing}
        </div>
        ${activeCash.map(renderCashRow)}
        ${activeDepots.map(renderDepotRow)}
        ${zeroAll.length
          ? html`
              <details class="ha-disclosure">
                <summary>${tr(lang, "inactive_zero_accs")} (${zeroAll.length})</summary>
                <div>
                  ${zeroCash.map(renderCashRow)}
                  ${zeroDepots.map(renderDepotRow)}
                </div>
              </details>
            `
          : nothing}
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "recent_transfers")}</h3>
          <button type="button" class="sm" @click=${() => ctx.setTab("cashflow")}>${tr(lang, "open_label")} ›</button>
        </div>
        ${txs.slice(0, 12).map((t) => {
          const isIn = Number(t.amount || 0) > 0;
          const isReimb = Boolean(t.id && snap.reimbursements?.[t.id]);
          return html`
          <div class="row-item">
            <span style="display:flex;align-items:center;gap:9px;min-width:0;flex:1;">
              ${t.logo_url ? ctx.renderLogo(t.display_name || t.applicant_name || "", t.logo_url) : nothing}
              <span style="min-width:0;">
                <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${t.display_name || t.applicant_name || t.purpose || "—"}</div>
                <div class="sub">${fmtDate(t.date, locale)} · <span class="pill">${t.category || tr(lang, "other")}</span>${isReimb ? html` <span class="pill ok">${tr(lang, "reimbursement_toggle")}</span>` : nothing}</div>
              </span>
            </span>
            <span style="display:flex;align-items:center;gap:6px;">
              ${isIn && t.id ? html`<button type="button" class="sm ${isReimb ? "active" : ""}" @click=${() => void ctx.callAction({ type: "finance_hub/tx_reimbursement", tx_id: t.id, enabled: !isReimb, category: t.category || "Other" }, tr(lang, "reimbursement_toggle"))}>↩</button>` : nothing}
              <span class="row-amount ${isIn ? "pos" : "neg"} privacy-val">
                <strong>${fmtEur(t.amount, 2, locale)}</strong>
              </span>
            </span>
          </div>
        `;
        })}
      </div>
    </div>
  `;
}
