import { html, nothing, type TemplateResult } from "lit";
import { renderSafeToSpendGauge } from "@faserf/ha-ui";
import { renderDonutChart, renderIncomeExpenseBars } from "../charts";
import { tr } from "../i18n";
import { fmtDate, fmtEur } from "../utils/format";
import { renderCashflowAreasView, renderCashflowTaxView } from "./cashflow-areas-tax";
import { renderCashflowContractsView } from "./cashflow-contracts";
import type { PanelViewContext } from "./types";

export function renderCashflowView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const cfSub = String(ctx.uiState.cashflowSub || "overview");
  const renderSubTabs = () => html`
    <div class="chip-strip" style="margin-bottom:10px;">
      ${(["overview", "contracts", "areas", "tax"] as const).map(
        (id) => html`<button type="button" class="sm ${cfSub === id ? "active" : ""}" @click=${() => ctx.setUiState({ cashflowSub: id })}>${tr(lang, `cf_sub_${id}`)}</button>`,
      )}
    </div>
  `;
  if (cfSub === "contracts") {
    return html`${renderSubTabs()}${renderCashflowContractsView(ctx)}`;
  }
  if (cfSub === "areas") {
    return html`${renderSubTabs()}${renderCashflowAreasView(ctx)}`;
  }
  if (cfSub === "tax") {
    return html`${renderSubTabs()}${renderCashflowTaxView(ctx)}`;
  }
  const a = snap.analytics;
  const inc30 = Number(a?.income_30d ?? a?.monthly_income ?? 0);
  const exp30 = Number(a?.expenses_30d ?? a?.monthly_expenses ?? 0);
  const net30 = Number(a?.net_cashflow_30d ?? a?.monthly_balance ?? inc30 - exp30);
  const sav30 = Number(
    a?.savings_rate_30d ??
      a?.monthly_savings_rate ??
      (inc30 > 0 ? ((inc30 - exp30) / inc30) * 100 : 0),
  );

  const avail = snap.plus?.available_income;
  const expIncome = Number(avail?.expected_income ?? avail?.income_month ?? 0);
  const incRatio = avail && expIncome > 0
    ? Math.max(0, Math.min(1, avail.available_to_month_end / expIncome))
    : 0;

  const subs = a?.subscriptions ?? [];
  const activeSubs = subs.filter((s) => s.is_active !== false);
  const olderSubs = subs.filter((s) => s.is_active === false);
  const buckets = a?.budget_buckets ?? a?.budgets ?? {};

  // Full-history category stats from backend (fixes 250-tx truncation bug)
  const catStats = a?.category_stats;
  const curYear = new Date().getFullYear().toString();
  const mode = ctx.statsMode;
  let catEntriesMap: Record<string, number> = {};
  if (catStats) {
    if (ctx.statsScope === "annually") {
      catEntriesMap = catStats.by_year?.[ctx.statsYear]?.[mode] ?? {};
    } else if (ctx.statsScope === "ytd") {
      catEntriesMap = catStats.ytd?.[mode] ?? {};
    } else {
      catEntriesMap = catStats.by_month?.[ctx.ledgerMonth]?.[mode] ?? {};
    }
  } else {
    catEntriesMap = a?.by_category ?? {};
  }
  const palette = ["var(--err)", "var(--warn)", "var(--accent)", "var(--ok)", "var(--info)", "var(--faserf-accent-300, var(--accent))", "var(--muted)", "var(--text)"];
  const catEntries = Object.entries(catEntriesMap).sort((x, y) => y[1] - x[1]);
  const catTotal = catEntries.reduce((s, [, v]) => s + Number(v || 0), 0);
  const top7 = catEntries.slice(0, 7);
  const restSum = catEntries.slice(7).reduce((s, [, v]) => s + Number(v || 0), 0);
  const donutSegs = (restSum > 0 ? [...top7, [tr(lang, "other"), restSum] as [string, number]] : top7)
    .map(([label, value], i) => ({ label, value, color: palette[i % palette.length] }));

  const q = ctx.txSearch.toLowerCase();
  const allTxs = snap.transactions ?? [];
  const txs = allTxs.filter((t) => {
    if (!ctx.showInternal && t.is_internal) return false;
    if (ctx.onlyUnreviewed && t.id && (snap.reviewed_tx_ids ?? []).includes(t.id)) return false;
    const hay = `${t.display_name || ""} ${t.applicant_name || ""} ${t.purpose || ""} ${t.category || ""} ${t.payment_method || ""}`.toLowerCase();
    return !q || hay.includes(q);
  });

  // Daily-grouped ledger filtered by selected month
  const monthTxs = txs.filter((t) => String(t.date || "").startsWith(ctx.ledgerMonth));
  const byDay: Record<string, typeof monthTxs> = {};
  let mInc = 0;
  let mExp = 0;
  for (const t of monthTxs) {
    const d = String(t.date || "").slice(0, 10);
    (byDay[d] = byDay[d] || []).push(t);
    const amt = Number(t.amount || 0);
    if (amt >= 0) mInc += amt;
    else mExp += Math.abs(amt);
  }
  const dayKeys = Object.keys(byDay).sort((x, y) => y.localeCompare(x));

  const renderSubRow = (s: (typeof subs)[number]) => html`
    <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.setState({ _txSearch: String(s.name || s.merchant || "") })} @keydown=${(e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.setState({ _txSearch: String(s.name || s.merchant || "") }); }
    }}>
      <span style="min-width:0;">
        <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${s.name || s.merchant}</div>
        <div class="sub">
          ${s.cadence || "monthly"}
          ${s.typical_day ? ` · ${tr(lang, "due_day_lbl", { d: s.typical_day })}` : ""}
          ${s.already_charged_this_month ? html` · <span class="pos">${tr(lang, "paid_this_mo")}</span>` : nothing}
          ${s.price_alert === "price_hike"
            ? html` · <span class="pill neg">${tr(lang, "price_hike_lbl")} +${Number(s.price_change_pct || 0).toFixed(1)}%</span>`
            : nothing}
        </div>
      </span>
      <span class="row-amount privacy-val"><strong>${fmtEur(s.monthly_cost ?? s.amount, 2, locale)}</strong><span class="sub">/mo</span></span>
    </div>
  `;

  return html`
    ${renderSubTabs()}
    <div class="card-head" style="margin-bottom:10px;">
      <h2 class="ha-greeting-title" style="font-size:1.18rem;">${tr(lang, "nav_cashflow")}</h2>
      <button type="button" class="primary sm" @click=${() => ctx.openAddBooking()}>${tr(lang, "add_booking")}</button>
    </div>

    <div class="grid" style="grid-template-columns:repeat(2,minmax(0,1fr));">
      <div class="kpi"><div class="k">${tr(lang, "income_30d")}</div><div class="v pos privacy-val">${fmtEur(inc30, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "expenses_30d")}</div><div class="v neg privacy-val">${fmtEur(exp30, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "net_cashflow")}</div><div class="v ${net30 >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(net30, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "savings_rate")}</div><div class="v">${sav30.toFixed(1).replace(".", locale.startsWith("de") ? "," : ".")}%</div></div>
    </div>

    ${avail
      ? html`
          <div class="card" style="padding:0;overflow:hidden;">
            ${renderSafeToSpendGauge({
              label: tr(lang, "avail_income"),
              availableText: fmtEur(avail.available_to_month_end, 2, locale),
              dailyText: `${fmtEur(avail.daily_budget, 2, locale)} ${tr(lang, "per_day")}`,
              daysLeftText: `${avail.days_remaining} ${tr(lang, "days_left")}`,
              ratio: incRatio,
              privacy: true,
            })}
            <div style="padding:0 16px 14px;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;font-size:0.78rem;">
              <div style="display:flex;flex-wrap:wrap;gap:12px;">
                <span class="sub">${tr(lang, "expected_lbl")}: <strong class="privacy-val">${fmtEur(expIncome, 0, locale)}</strong></span>
                <span class="sub">${tr(lang, "spent_lbl")}: <strong class="privacy-val">${fmtEur(avail.expenses_month, 0, locale)}</strong></span>
                <span class="sub">${tr(lang, "upcoming_fixed_lbl")}: <strong class="privacy-val">${fmtEur(avail.upcoming_fixed_costs ?? 0, 0, locale)}</strong></span>
              </div>
              <button type="button" class="sm" @click=${() => ctx.setState({ _stsEditOpen: !ctx.stsEditOpen })}>
                ${tr(lang, "adjust_forecast")}
              </button>
            </div>
            ${ctx.stsEditOpen
              ? html`
                  <div style="padding:0 16px 16px;border-top:1px solid var(--border);margin-top:4px;padding-top:12px;">
                    <div class="form-grid" style="margin-top:0;">
                      <input type="number" min="1" max="31" placeholder=${tr(lang, "salary_day_lbl")}
                        .value=${ctx.stsSalaryDay}
                        @input=${(e: Event) => ctx.setState({ _stsSalaryDay: (e.target as HTMLInputElement).value })} />
                      <input type="number" step="50" placeholder=${tr(lang, "monthly_inc_override")}
                        .value=${ctx.stsIncomeOverride}
                        @input=${(e: Event) => ctx.setState({ _stsIncomeOverride: (e.target as HTMLInputElement).value })} />
                      <button type="button" class="primary sm" ?disabled=${ctx.busy}
                        @click=${async () => {
                          const ok = await ctx.callAction({
                            type: "finance_hub/set_safe_to_spend_config",
                            salary_day: Math.max(1, Math.min(31, Number(ctx.stsSalaryDay || 28))),
                            monthly_income_override: ctx.stsIncomeOverride.trim() ? Number(ctx.stsIncomeOverride) : null,
                            payday_cycle_enabled: Boolean(ctx.uiState.paydayCycleDraft ?? avail.payday_cycle_enabled ?? false),
                          }, tr(lang, "save_lbl"));
                          if (ok) ctx.setState({ _stsEditOpen: false });
                        }}>${tr(lang, "save_lbl")}</button>
                    </div>
                    <label class="sub" style="display:flex;align-items:center;gap:6px;margin-top:8px;">
                      <input type="checkbox" .checked=${Boolean(ctx.uiState.paydayCycleDraft ?? avail.payday_cycle_enabled ?? false)}
                        @change=${(e: Event) => ctx.setUiState({ paydayCycleDraft: (e.target as HTMLInputElement).checked })} />
                      ${tr(lang, "payday_cycle_toggle")}
                    </label>
                  </div>
                `
              : nothing}
          </div>
          ${snap.plus?.payday_cycle
            ? html`
                <div class="card">
                  <div class="card-head">
                    <h3 class="card-title">${tr(lang, "payday_forecast_title")} <span class="fh-info-tip" title="90d non-contract/non-savings pace minus reimbursements">i</span></h3>
                    <span class="pill">${tr(lang, "payday_next_lbl")}: ${fmtDate(snap.plus.payday_cycle.next_payday, locale)} (${snap.plus.payday_cycle.days_until_payday}d)</span>
                  </div>
                  <div class="grid" style="grid-template-columns:repeat(3,minmax(0,1fr));">
                    <div class="kpi"><div class="k">${tr(lang, "payday_free_lbl")}</div><div class="v privacy-val">${fmtEur(snap.plus.payday_cycle.free_to_spend ?? 0, 2, locale)}</div></div>
                    <div class="kpi"><div class="k">${tr(lang, "payday_pace_90d")}</div><div class="v privacy-val">${fmtEur(snap.plus.payday_cycle.daily_pace_90d ?? 0, 2, locale)}</div></div>
                    <div class="kpi"><div class="k">${tr(lang, "payday_projected_end")}</div><div class="v ${Number(snap.plus.payday_cycle.projected_balance_at_payday ?? 0) >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(snap.plus.payday_cycle.projected_balance_at_payday ?? 0, 2, locale)}</div></div>
                  </div>
                  ${(lang === "de" ? snap.plus.payday_cycle.pattern_description_de : snap.plus.payday_cycle.pattern_description_en)
                    ? html`<div class="sub" style="margin-top:6px;">${lang === "de" ? snap.plus.payday_cycle.pattern_description_de : snap.plus.payday_cycle.pattern_description_en}</div>`
                    : nothing}
                </div>
              `
            : nothing}
        `
      : nothing}

    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "cat_stats")} (${ctx.statsScope === "annually" ? ctx.statsYear : ctx.statsScope === "ytd" ? curYear : ctx.ledgerMonth})</h3>
          <div style="display:flex;flex-wrap:wrap;gap:6px;">
            <div class="ha-seg-group">
              <button type="button" class="ha-seg-btn ${mode === "expense" ? "active" : ""}" @click=${() => ctx.setState({ _statsMode: "expense", _catDonutIdx: null })}>${tr(lang, "expenses")}</button>
              <button type="button" class="ha-seg-btn ${mode === "income" ? "active" : ""}" @click=${() => ctx.setState({ _statsMode: "income", _catDonutIdx: null })}>${tr(lang, "income")}</button>
            </div>
            <div class="ha-seg-group">
              <button type="button" class="ha-seg-btn ${ctx.statsScope === "monthly" ? "active" : ""}" @click=${() => ctx.setState({ _statsScope: "monthly", _catDonutIdx: null })}>${tr(lang, "month")}</button>
              <button type="button" class="ha-seg-btn ${ctx.statsScope === "ytd" ? "active" : ""}" @click=${() => ctx.setState({ _statsScope: "ytd", _catDonutIdx: null })}>${tr(lang, "ytd")}</button>
              <button type="button" class="ha-seg-btn ${ctx.statsScope === "annually" ? "active" : ""}" @click=${() => ctx.setState({ _statsScope: "annually", _catDonutIdx: null })}>${tr(lang, "year")}</button>
            </div>
          </div>
        </div>
        ${ctx.statsScope !== "ytd"
          ? html`
              <div style="display:flex;gap:8px;align-items:center;margin-bottom:10px;">
                <button type="button" class="sm" @click=${() => {
                  if (ctx.statsScope === "monthly") ctx.shiftLedgerMonth(-1);
                  else ctx.setState({ _statsYear: String(Number(ctx.statsYear) - 1) });
                }}>◀</button>
                <strong>${ctx.statsScope === "monthly" ? ctx.ledgerMonth : ctx.statsYear}</strong>
                <button type="button" class="sm" @click=${() => {
                  if (ctx.statsScope === "monthly") ctx.shiftLedgerMonth(1);
                  else ctx.setState({ _statsYear: String(Number(ctx.statsYear) + 1) });
                }}>▶</button>
              </div>
            `
          : nothing}
        ${renderDonutChart(
          donutSegs,
          mode === "expense" ? tr(lang, "expenses") : tr(lang, "income"),
          fmtEur(catTotal, 0, locale),
          ctx.catDonutIdx,
          (idx) => ctx.setState({ _catDonutIdx: idx }),
          lang,
          locale,
        )}
        <div style="margin-top:10px;max-height:220px;overflow-y:auto;">
          ${catEntries.map(([cat, val], i) => {
            const pct = catTotal > 0 ? (val / catTotal) * 100 : 0;
            return html`
              <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.setState({ _txSearch: cat })} @keydown=${(e: KeyboardEvent) => {
                if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.setState({ _txSearch: cat }); }
              }}>
                <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                  <span class="dot" style="background:${palette[Math.min(i, palette.length - 1)]};margin-right:0;"></span>
                  <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${cat}</span>
                </span>
                <span class="row-amount privacy-val"><strong>${fmtEur(val, 0, locale)}</strong> <span class="sub">(${pct.toFixed(1)}%)</span></span>
              </div>
            `;
          })}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "contracts_fixed")}</h3>
          <span class="pill accent privacy-val">${fmtEur(a?.monthly_fixed_total ?? 0, 2, locale)}/mo</span>
        </div>
        ${activeSubs.length ? activeSubs.map(renderSubRow) : html`<div class="empty">${tr(lang, "no_subs")}</div>`}
        ${olderSubs.length
          ? html`
              <details class="ha-disclosure">
                <summary>${tr(lang, "subs_older")} (${olderSubs.length})</summary>
                <div>${olderSubs.map(renderSubRow)}</div>
              </details>
            `
          : nothing}

        <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
        <div class="k" style="margin-bottom:8px;">${tr(lang, "budgets_lbl")}</div>
        ${Object.entries(buckets).length
          ? Object.entries(buckets).map(([cat, b]) => {
              const pct = b.limit > 0 ? Math.min(100, (b.spent / b.limit) * 100) : 0;
              return html`
                <div class="bar-row">
                  <div class="bar-head"><span><strong>${cat}</strong></span><span class="privacy-val">${fmtEur(b.spent, 0, locale)} / ${fmtEur(b.limit, 0, locale)}</span></div>
                  <div class="bar-track"><div class="bar-fill ${b.spent > b.limit ? "over" : ""}" style="width:${pct.toFixed(1)}%"></div></div>
                </div>
              `;
            })
          : html`<div class="empty">${tr(lang, "no_budgets")}</div>`}
        <div class="form-grid">
          <input aria-label=${tr(lang, "category_rule_pattern")} placeholder=${lang === "de" ? "Kategorie" : "Category"} .value=${ctx.budgetCat} @input=${(e: Event) => ctx.setState({ _budgetCat: (e.target as HTMLInputElement).value })} />
          <input type="number" aria-label="Limit €" placeholder="Limit €" .value=${ctx.budgetLimit} @input=${(e: Event) => ctx.setState({ _budgetLimit: (e.target as HTMLInputElement).value })} />
          <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.budgetCat || !ctx.budgetLimit}
            @click=${async () => {
              if (await ctx.callAction({ type: "finance_hub/set_budget", category: ctx.budgetCat, monthly_limit: Number(ctx.budgetLimit) }, tr(lang, "save_budget"))) {
                ctx.setState({ _budgetCat: "", _budgetLimit: "" });
              }
            }}>${tr(lang, "save_budget")}</button>
        </div>
        <div class="form-grid" style="margin-top:8px;">
          <input aria-label=${tr(lang, "category_rule_pattern")} placeholder=${tr(lang, "category_rule_pattern")} .value=${ctx.rulePat} @input=${(e: Event) => ctx.setState({ _rulePat: (e.target as HTMLInputElement).value })} />
          <input aria-label=${lang === "de" ? "Zielkategorie" : "Target category"} placeholder=${lang === "de" ? "Zielkategorie" : "Target category"} .value=${ctx.ruleCat} @input=${(e: Event) => ctx.setState({ _ruleCat: (e.target as HTMLInputElement).value })} />
          <button type="button" class="sm" ?disabled=${ctx.busy || !ctx.rulePat || !ctx.ruleCat}
            @click=${async () => {
              if (await ctx.callAction({ type: "finance_hub/set_category_rule", pattern: ctx.rulePat, category: ctx.ruleCat }, tr(lang, "category_rule_add"))) {
                ctx.setState({ _rulePat: "", _ruleCat: "" });
              }
            }}>${tr(lang, "category_rule_add")}</button>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "income_exp_chart")}</h3>
        <div class="ha-seg-group">
          <button type="button" class="ha-seg-btn ${ctx.barRange === "12M" ? "active" : ""}" @click=${() => ctx.setState({ _barRange: "12M", _barMonthIdx: null })}>12M</button>
          <button type="button" class="ha-seg-btn ${ctx.barRange === "ALL" ? "active" : ""}" @click=${() => ctx.setState({ _barRange: "ALL", _barMonthIdx: null })}>${tr(lang, "total_range")}</button>
        </div>
      </div>
      ${renderIncomeExpenseBars(
        ctx.barRange === "12M" ? (a?.monthly_series ?? []).slice(-12) : (a?.monthly_series ?? []),
        ctx.barMonthIdx,
        (idx) => ctx.setState({ _barMonthIdx: idx }),
        lang,
        locale,
      )}
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "tx_ledger")} (${monthTxs.length})</h3>
        <div class="filters">
          <button type="button" class="sm" @click=${() => ctx.shiftLedgerMonth(-1)}>◀</button>
          <input type="month" .value=${ctx.ledgerMonth} @change=${(e: Event) => ctx.setState({ _ledgerMonth: (e.target as HTMLInputElement).value })} />
          <button type="button" class="sm" @click=${() => ctx.shiftLedgerMonth(1)}>▶</button>
          <input type="search" placeholder=${tr(lang, "search_tx")} .value=${ctx.txSearch}
            @input=${(e: Event) => ctx.setState({ _txSearch: (e.target as HTMLInputElement).value })} />
          <label class="sub" style="display:flex;align-items:center;gap:5px;">
            <input type="checkbox" .checked=${ctx.showInternal} @change=${(e: Event) => ctx.setState({ _showInternal: (e.target as HTMLInputElement).checked })} />
            ${tr(lang, "show_internal")}
          </label>
          <label class="sub" style="display:flex;align-items:center;gap:5px;">
            <input type="checkbox" .checked=${ctx.onlyUnreviewed} @change=${(e: Event) => ctx.setState({ _onlyUnreviewed: (e.target as HTMLInputElement).checked })} />
            ${tr(lang, "only_unreviewed")}
          </label>
        </div>
      </div>
      <div class="grid" style="margin-bottom:10px;">
        <div class="kpi"><div class="k">${tr(lang, "income")}</div><div class="v pos privacy-val">${fmtEur(mInc, 2, locale)}</div></div>
        <div class="kpi"><div class="k">${tr(lang, "expenses")}</div><div class="v neg privacy-val">${fmtEur(mExp, 2, locale)}</div></div>
        <div class="kpi"><div class="k">${lang === "de" ? "Saldo" : "Balance"}</div><div class="v ${mInc - mExp >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(mInc - mExp, 2, locale)}</div></div>
      </div>
      ${dayKeys.length
        ? dayKeys.map((d) => {
            const items = byDay[d];
            const dInc = items.filter((x) => Number(x.amount || 0) >= 0).reduce((s, x) => s + Number(x.amount || 0), 0);
            const dExp = items.filter((x) => Number(x.amount || 0) < 0).reduce((s, x) => s + Math.abs(Number(x.amount || 0)), 0);
            return html`
              <div style="margin-bottom:10px;border:1px solid var(--border);border-radius:12px;padding:8px 12px;">
                <div style="display:flex;justify-content:space-between;font-size:0.8rem;margin-bottom:4px;">
                  <strong>${fmtDate(d, locale)}</strong>
                  <span class="faserf-num privacy-val"><span class="pos">+${fmtEur(dInc, 2, locale)}</span> · <span class="neg">-${fmtEur(dExp, 2, locale)}</span></span>
                </div>
                ${items.map((t) => html`
                  <div class="row-item">
                    <span class="clickable-row" style="min-width:0;flex:1;" role="button" tabindex="0" @click=${() => t.id && ctx.openAddBooking(t)} @keydown=${(e: KeyboardEvent) => {
                      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (t.id) ctx.openAddBooking(t); }
                    }}>
                      <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${t.display_name || t.applicant_name || t.purpose || "—"}</div>
                      <div class="sub"><span class="pill">${t.category || tr(lang, "other")}</span> ${t.purpose ? String(t.purpose).slice(0, 56) : ""}</div>
                    </span>
                    <span style="display:flex;align-items:center;gap:6px;">
                      ${t.id ? html`<button type="button" class="sm" aria-label=${tr(lang, "mark_reviewed")} title=${tr(lang, "mark_reviewed")}
                        @click=${() => void ctx.callAction({ type: "finance_hub/mark_tx_reviewed", tx_id: t.id, reviewed: !(snap.reviewed_tx_ids ?? []).includes(t.id!) }, tr(lang, "reviewed"))}>${(snap.reviewed_tx_ids ?? []).includes(t.id) ? "✓" : "○"}</button>` : nothing}
                      <span class="row-amount ${Number(t.amount || 0) >= 0 ? "pos" : "neg"} privacy-val"><strong>${fmtEur(t.amount, 2, locale)}</strong></span>
                    </span>
                  </div>
                `)}
              </div>
            `;
          })
        : html`<div class="empty">${tr(lang, "no_data")}</div>`}
    </div>
  `;
}
