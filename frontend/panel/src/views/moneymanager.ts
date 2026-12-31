import { html, nothing, type TemplateResult } from "lit";
import { renderDonutChart } from "../charts";
import { tr } from "../i18n";
import { fmtDate, fmtEur } from "../utils/format";
import type { PanelViewContext } from "./types";

const MM_CATEGORIES = [
  "Groceries",
  "Dining",
  "Transport",
  "Shopping",
  "Housing",
  "Subscriptions",
  "Health",
  "Leisure",
  "Salary",
  "Dividend",
  "Interest",
  "Other",
];

function _rangeDays(range: string, availDays: number): number {
  if (range === "7D") return 7;
  if (range === "30D") return 30;
  if (range === "90D") return 90;
  if (range === "YTD") {
    const start = new Date(new Date().getFullYear(), 0, 1).getTime();
    return Math.max(1, Math.round((Date.now() - start) / 86400000));
  }
  if (range === "1Y") return 365;
  return Math.max(30, availDays || 365);
}

export { _rangeDays };

export function renderMoneyManagerView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const allTxs = snap.transactions ?? [];
  const manualAccs = snap.manual_accounts ?? [];
  const cashAccs = snap.portfolio?.cash_accounts ?? [];
  const mmAccs = (snap.accounts ?? []).filter((a) => a.type === "native_moneymanager");
  const accList = [
    ...mmAccs.map((a) => ({ name: a.name, balance: Number(a.balance || 0), group: "MoneyManager" })),
    ...manualAccs.map((a) => ({ name: String(a.name || a.id || "Account"), balance: Number(a.balance || 0), group: a.type || "manual" })),
    ...cashAccs.slice(0, 6).map((a) => ({ name: String(a.name || "Cash"), balance: Number(a.balance || 0), group: a.broker || "Bank" })),
  ];
  const accNames = Array.from(new Set(["Bargeld", "Girokonto", ...accList.map((a) => a.name)]));
  const accTotal = [...mmAccs, ...manualAccs].reduce((s, a) => s + Number(a.balance || 0), 0);

  const q = ctx.txSearch.toLowerCase();
  const filtered = allTxs.filter((t) => {
    if (!ctx.showInternal && t.is_internal) return false;
    if (ctx.txSourceFilter === "manual" && t.source !== "manual") return false;
    if (ctx.txSourceFilter === "bank" && t.source === "manual") return false;
    if (ctx.txSourceFilter === "cash" && !String(t.payment_method || t.account_id || "").toLowerCase().includes("bar")) return false;
    if (q) {
      const hay = `${t.display_name || ""} ${t.applicant_name || ""} ${t.purpose || ""} ${t.category || ""} ${t.payment_method || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const monthTxs = filtered.filter((t) => String(t.date || "").startsWith(ctx.ledgerMonth));
  let mInc = 0;
  let mExp = 0;
  const byDay: Record<string, typeof monthTxs> = {};
  const byCat: Record<string, number> = {};
  for (const t of monthTxs) {
    const d = String(t.date || "").slice(0, 10);
    (byDay[d] = byDay[d] || []).push(t);
    const amt = Number(t.amount || 0);
    if (!t.is_internal) {
      if (amt >= 0) mInc += amt;
      else {
        const abs = Math.abs(amt);
        mExp += abs;
        const cat = String(t.category || "Other");
        byCat[cat] = (byCat[cat] || 0) + abs;
      }
    }
  }
  const dayKeys = Object.keys(byDay).sort((a, b) => b.localeCompare(a));
  const palette = ["var(--err)", "var(--warn)", "var(--accent)", "var(--ok)", "var(--info)", "var(--faserf-accent-300, var(--accent))", "var(--muted)", "var(--text)"];
  const catEntries = Object.entries(byCat).sort((a, b) => b[1] - a[1]);
  const donutSegs = catEntries.slice(0, 7).map(([label, value], i) => ({ label, value, color: palette[i % palette.length] }));
  const budgets = snap.budgets ?? snap.analytics?.budget_buckets ?? {};
  const hasMmConn = (snap.connections ?? []).some((c) => c.type === "native_moneymanager");

  return html`
    <div class="card-head" style="margin-bottom:10px;">
      <div>
        <h2 class="ha-greeting-title" style="font-size:1.18rem;">${tr(lang, "nav_moneymanager")}</h2>
        <div class="sub">${lang === "de" ? "1:1 Haushaltsbuch · Buchungen, Konten, Budgets & Daueraufträge" : "1:1 Household Ledger · Entries, Accounts, Budgets & Recurring"}</div>
      </div>
      <div class="filters">
        <button type="button" class="sm" @click=${() => ctx.shiftLedgerMonth(-1)}>◀</button>
        <strong style="font-size:0.88rem;">${ctx.ledgerMonth}</strong>
        <button type="button" class="sm" @click=${() => ctx.shiftLedgerMonth(1)}>▶</button>
        <button type="button" class="primary sm" @click=${() => ctx.openAddBooking()}>${tr(lang, "add_booking")}</button>
      </div>
    </div>

    <div class="kpi-grid-4">
      <div class="kpi"><div class="k">${tr(lang, "income")} (${ctx.ledgerMonth})</div><div class="v pos privacy-val">${fmtEur(mInc, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "expenses")} (${ctx.ledgerMonth})</div><div class="v neg privacy-val">${fmtEur(mExp, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "net_cashflow")}</div><div class="v ${mInc - mExp >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(mInc - mExp, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${lang === "de" ? "Haushaltskonten" : "Ledger Accounts"}</div><div class="v privacy-val">${fmtEur(accTotal, 2, locale)}</div></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${lang === "de" ? "Schnellbuchung" : "Quick Entry"}</h3>
          <div class="ha-seg-group">
            ${(["expense", "income", "transfer"] as const).map((t) => html`
              <button type="button" class="ha-seg-btn" @click=${() => { ctx.setState({ _txType: t }); ctx.openAddBooking(); }}>
                ${t === "expense" ? (lang === "de" ? "Ausgabe" : "Expense") : t === "income" ? (lang === "de" ? "Einnahme" : "Income") : "Transfer"}
              </button>
            `)}
          </div>
        </div>
        <div class="filters" style="margin-bottom:10px;">
          <input type="search" style="flex:1;min-width:140px;" placeholder=${tr(lang, "search_bookings") ?? "Search..."} .value=${ctx.txSearch}
            @input=${(e: Event) => ctx.setState({ _txSearch: (e.target as HTMLInputElement).value })} />
          <select .value=${ctx.txSourceFilter} @change=${(e: Event) => ctx.setState({ _txSourceFilter: (e.target as HTMLSelectElement).value })}>
            <option value="all">${lang === "de" ? "Alle Quellen" : "All sources"}</option>
            <option value="manual">${lang === "de" ? "Manuell" : "Manual"}</option>
            <option value="bank">Bank</option>
            <option value="cash">${lang === "de" ? "Bar" : "Cash"}</option>
          </select>
        </div>
        ${dayKeys.length
          ? dayKeys.map((day) => {
              const items = byDay[day];
              const dNet = items.reduce((s, x) => s + (x.is_internal ? 0 : Number(x.amount || 0)), 0);
              return html`
                <div style="margin-bottom:10px;">
                  <div style="display:flex;justify-content:space-between;padding:4px 6px;font-size:0.78rem;color:var(--muted);border-bottom:1px solid var(--border);">
                    <strong>${fmtDate(day, locale)}</strong>
                    <span class="${dNet >= 0 ? "pos" : "neg"} privacy-val">${dNet >= 0 ? "+" : ""}${fmtEur(dNet, 2, locale)}</span>
                  </div>
                  ${items.map((tx) => {
                    const amt = Number(tx.amount || 0);
                    return html`
                      <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.openAddBooking(tx)} @keydown=${(e: KeyboardEvent) => {
                        if (e.target !== e.currentTarget && (e.target as HTMLElement)?.closest?.("button")) return;
                        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.openAddBooking(tx); }
                      }}>
                        <span style="min-width:0;">
                          <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${tx.display_name || tx.applicant_name || tx.category || "—"}</div>
                          <div class="sub">${tx.category || "Other"} · ${tx.payment_method || tx.source || "—"}</div>
                        </span>
                        <span style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
                          <strong class="${tx.is_internal ? "" : amt >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(amt, 2, locale)}</strong>
                          ${tx.source === "manual" && tx.id
                            ? html`<button type="button" class="sm" title="Delete" @click=${(e: Event) => {
                                e.stopPropagation();
                                void ctx.callAction({ type: "finance_hub/delete_manual_transaction", tx_id: tx.id }, lang === "de" ? "Gelöscht" : "Deleted");
                              }}>🗑</button>`
                            : nothing}
                        </span>
                      </div>
                    `;
                  })}
                </div>
              `;
            })
          : html`<div class="empty">${lang === "de" ? "Keine Buchungen in diesem Monat." : "No entries for this month."}</div>`}
      </div>

      <div style="display:flex;flex-direction:column;gap:14px;">
        <div class="card">
          <div class="card-head"><h3 class="card-title">${lang === "de" ? "Ausgaben nach Kategorie" : "Spending by Category"}</h3></div>
          ${renderDonutChart(donutSegs, tr(lang, "expenses"), fmtEur(mExp, 0, locale), ctx.catDonutIdx, (i) => ctx.setState({ _catDonutIdx: i }), lang, locale)}
        </div>

        <div class="card">
          <div class="card-head"><h3 class="card-title">${lang === "de" ? "Budgets" : "Budgets"}</h3></div>
          <div class="form-grid" style="margin-top:0;margin-bottom:10px;">
            <select .value=${ctx.budgetCat || MM_CATEGORIES[0]} @change=${(e: Event) => ctx.setState({ _budgetCat: (e.target as HTMLSelectElement).value })}>
              ${MM_CATEGORIES.map((c) => html`<option value=${c}>${c}</option>`)}
            </select>
            <input type="number" step="10" placeholder="€/Mo" .value=${ctx.budgetLimit} @input=${(e: Event) => ctx.setState({ _budgetLimit: (e.target as HTMLInputElement).value })} />
            <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.budgetLimit}
              @click=${() => ctx.callAction({ type: "finance_hub/set_budget", category: ctx.budgetCat || MM_CATEGORIES[0], monthly_limit: Number(ctx.budgetLimit) }, tr(lang, "save_lbl"))}>${tr(lang, "save_lbl")}</button>
          </div>
          ${Object.entries(budgets).map(([cat, lim]) => {
            const limit = Number((lim as any)?.limit ?? lim ?? 0);
            const spent = Number(byCat[cat] || 0);
            const pct = limit > 0 ? Math.min(100, Math.round((spent / limit) * 100)) : 0;
            return html`
              <div class="bar-row">
                <div class="bar-head"><span>${cat}</span><span class="privacy-val">${fmtEur(spent, 0, locale)} / ${fmtEur(limit, 0, locale)} (${pct}%)</span></div>
                <div class="bar-track"><div class="bar-fill ${pct > 95 ? "over" : ""}" style="width:${pct}%"></div></div>
              </div>
            `;
          })}
        </div>

        <div class="card">
          <div class="card-head"><h3 class="card-title">${lang === "de" ? "Daueraufträge" : "Recurring Rules"}</h3></div>
          <div class="form-grid" style="margin-top:0;">
            <input type="text" aria-label="Name" placeholder="Name" .value=${ctx.recName} @input=${(e: Event) => ctx.setState({ _recName: (e.target as HTMLInputElement).value })} />
            <input type="number" step="0.01" aria-label="Amount" placeholder="€" .value=${ctx.recAmt} @input=${(e: Event) => ctx.setState({ _recAmt: (e.target as HTMLInputElement).value })} />
            <select aria-label="Cadence" .value=${ctx.recCadence} @change=${(e: Event) => ctx.setState({ _recCadence: (e.target as HTMLSelectElement).value })}>
              <option value="monthly">${lang === "de" ? "Monatlich" : "Monthly"}</option>
              <option value="weekly">${lang === "de" ? "Wöchentlich" : "Weekly"}</option>
              <option value="quarterly">${lang === "de" ? "Quartal" : "Quarterly"}</option>
              <option value="yearly">${lang === "de" ? "Jährlich" : "Yearly"}</option>
            </select>
            <input type="date" aria-label="Start date" .value=${ctx.recStart} @change=${(e: Event) => ctx.setState({ _recStart: (e.target as HTMLInputElement).value })} />
            <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.recName || !ctx.recAmt}
              @click=${async () => {
                if (await ctx.callAction({
                  type: "finance_hub/set_recurring_rule",
                  rule_id: `rec_${Date.now()}`,
                  name: ctx.recName,
                  tx_type: "expense",
                  amount: Number(ctx.recAmt),
                  cadence: ctx.recCadence,
                  start_date: ctx.recStart,
                  account: accNames[0] || "Girokonto",
                }, tr(lang, "save_lbl"))) {
                  ctx.setState({ _recName: "", _recAmt: "" });
                }
              }}>${tr(lang, "save_lbl")}</button>
          </div>
          ${(() => {
            const rules = (snap.analytics?.recurring_rules ?? []) as Array<Record<string, unknown>>;
            if (!rules.length) return html`<div class="empty">${tr(lang, "no_recurring_rules")}</div>`;
            return rules.map((r) => html`
              <div class="row-item">
                <span><strong>${String(r.name || r.id || "—")}</strong> <span class="sub">${String(r.cadence || "monthly")}</span></span>
                <span style="display:flex;align-items:center;gap:8px;">
                  <strong class="privacy-val">${fmtEur(Number(r.amount || 0), 2, locale)}</strong>
                  <button type="button" class="sm" aria-label=${tr(lang, "delete_confirm")}
                    @click=${() => {
                      if (r.id) void ctx.callAction({ type: "finance_hub/delete_recurring_rule", rule_id: String(r.id) }, tr(lang, "delete_confirm"));
                    }}>🗑</button>
                </span>
              </div>
            `);
          })()}
        </div>

        <div class="card">
          <div class="card-head">
            <h3 class="card-title">MoneyManager Sync & Export</h3>
          </div>
          <div class="filters">
            <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.exportMmTsv()}>TSV Export</button>
            ${hasMmConn
              ? html`
                  <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.runMmImport(true)}>${lang === "de" ? "Import-Vorschau" : "Import Dry-Run"}</button>
                  <button type="button" class="primary sm" ?disabled=${ctx.busy} @click=${() => ctx.runMmImport(false)}>${lang === "de" ? "Jetzt importieren" : "Import Now"}</button>
                `
              : nothing}
          </div>
          ${ctx.mmImportPrompt
            ? html`<div class="banner ok" style="margin-top:8px;">${ctx.mmImportPrompt.imported} ${lang === "de" ? "neu" : "new"} · ${ctx.mmImportPrompt.skipped} ${lang === "de" ? "Duplikate" : "duplicates"}</div>`
            : nothing}
        </div>
      </div>
    </div>
  `;
}
