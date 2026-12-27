import { html, nothing, type TemplateResult } from "lit";
import { renderBentoKpiCard, renderSafeToSpendGauge } from "@faserf/ha-ui";
import {
  type ChartRange,
  infoTip,
  renderDonutChart,
  renderNetWorthChart,
  sliceSnapshots,
} from "../charts";
import { tr } from "../i18n";
import { fmtEur, fmtPct, fmtRangeLabel, getGreeting } from "../utils/format";
import { _rangeDays } from "./moneymanager";
import type { MoreSubTab, PanelViewContext, TabId } from "./types";

export function renderOverviewView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const p = snap.portfolio;
  const isFiltered = Boolean(ctx.globalBank || ctx.globalClass);

  const filteredPositions = (p?.all_positions ?? []).filter(
    (x) =>
      ctx.matchesBank(x.broker) &&
      (ctx.globalClass === "cash" ? false : ctx.matchesClass(x.asset_class)),
  );
  const filteredCashAccs = (p?.cash_accounts ?? []).filter(
    (c) =>
      ctx.matchesBank(c.broker || c.name) &&
      (!ctx.globalClass || ctx.globalClass === "cash"),
  );

  const etfsVal = isFiltered
    ? filteredPositions
        .filter((x) => (x.asset_class || "").toLowerCase() === "etf")
        .reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
    : Number(p?.etfs_total || 0);
  const stocksVal = isFiltered
    ? filteredPositions
        .filter((x) => (x.asset_class || "").toLowerCase() === "stock")
        .reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
    : Number(p?.stocks_total || 0);
  const cryptoVal = isFiltered
    ? filteredPositions
        .filter((x) => (x.asset_class || "").toLowerCase() === "crypto")
        .reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
    : Number(p?.crypto_total || 0);
  const etcVal = isFiltered
    ? filteredPositions
        .filter((x) => (x.asset_class || "").toLowerCase() === "etc")
        .reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
    : Number(p?.etc_total || 0);
  const depotVal = isFiltered
    ? filteredPositions.reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
    : Number(p?.total_depot || 0);
  const cashVal = isFiltered
    ? filteredCashAccs.reduce((a, c) => a + Number(c.balance || 0), 0)
    : Number(p?.total_cash || 0);
  const netWorthVal = isFiltered ? depotVal + cashVal : Number(p?.total_net_worth || 0);
  const pnlVal = isFiltered
    ? filteredPositions.reduce((a, x) => a + Number(x.profit_loss || 0), 0)
    : Number(p?.unrealized_pnl || 0);
  const investedVal = isFiltered
    ? filteredPositions.reduce((a, x) => a + Number(x.invested || 0), 0)
    : Number(p?.total_invested || 0);
  const pnlPctVal = isFiltered
    ? investedVal > 0
      ? (pnlVal / investedVal) * 100
      : 0
    : Number(p?.unrealized_pnl_percent || 0);

  const pts = snap.snapshots ?? [];
  const slice = sliceSnapshots(pts, ctx.range);
  const firstVal = slice.length >= 2 ? Number(slice[0].net_worth || 0) : 0;
  const lastVal = slice.length >= 2 ? Number(slice[slice.length - 1].net_worth || 0) : netWorthVal;
  const delta = slice.length >= 2 ? lastVal - firstVal : 0;
  const deltaPct = firstVal > 0 ? (delta / firstVal) * 100 : 0;
  const rangeDisp = fmtRangeLabel(ctx.range, lang);

  // Range-reactive cashflow KPIs from backend (falls back to 30D)
  const a = snap.analytics;
  const cfRange = (a as any)?.cashflow_by_range?.[ctx.range];
  const incRange = Number(cfRange?.income ?? a?.income_30d ?? a?.monthly_income ?? 0);
  const expRange = Number(cfRange?.expenses ?? a?.expenses_30d ?? a?.monthly_expenses ?? 0);
  const netRange = Number(cfRange?.net ?? a?.net_cashflow_30d ?? a?.monthly_balance ?? incRange - expRange);
  const savRange = Number(
    cfRange?.savings_rate ?? a?.savings_rate_30d ?? a?.monthly_savings_rate ?? (incRange > 0 ? ((incRange - expRange) / incRange) * 100 : 0),
  );
  const infRate = Number(p?.inflation_rate ?? 0);
  const availDays = ctx.availableHistoryDays();
  const rangeDays = _rangeDays(ctx.range, availDays);
  const realAdjVal = infRate > 0 ? netWorthVal / Math.pow(1 + infRate / 100, rangeDays / 365) : netWorthVal;
  const infDragPct = netWorthVal > 0 ? ((realAdjVal - netWorthVal) / netWorthVal) * 100 : 0;

  const risk = snap.xray?.performance ?? snap.xray?.performance_risk;
  const byBroker = Object.entries(p?.by_broker || {})
    .filter(([name]) => ctx.matchesBank(name))
    .sort((x, y) => y[1] - x[1]);

  const avail = snap.plus?.available_income;
  const expIncome = Number(avail?.expected_income ?? avail?.income_month ?? 0);
  const incRatio = avail && expIncome > 0
    ? Math.max(0, Math.min(1, avail.available_to_month_end / expIncome))
    : 0;
  const expAnnualInt = Number(p?.expected_annual_interest || 0);

  const nwSpark = slice.map((x) => Number(x.net_worth || 0));
  const depSpark = slice.map((x) => Number(x.total_depot || 0));
  const cashSpark = slice.map((x) => Number(x.total_cash || 0));

  const degradedCount = snap.degraded_providers?.length ?? 0;
  const reauthCount = (snap.connections ?? []).filter((c) => c.needs_reauth).length;
  const statusTone = reauthCount > 0 ? "err" : degradedCount > 0 ? "warn" : "ok";
  const statusLabel = reauthCount > 0
    ? tr(lang, "status_reauth_n", { n: reauthCount })
    : degradedCount > 0
      ? tr(lang, "status_cached_n", { n: degradedCount })
      : tr(lang, "status_all_live");

  const briefing = snap.personal_briefing ?? [];

  return html`
    <div class="ha-greeting-bar">
      <div style="min-width:0;">
        <h2 class="ha-greeting-title">${getGreeting(lang, ctx.userName)}</h2>
        <p class="ha-greeting-sub">
          ${slice.length >= 2
            ? tr(lang, "wealth_pulse", {
                delta: `${delta >= 0 ? "+" : ""}${fmtEur(delta, 0, locale)}`,
                pct: fmtPct(deltaPct, true, locale),
                range: rangeDisp,
              })
            : tr(lang, "status_all_live")}
        </p>
      </div>
      <button
        type="button"
        class="ha-status-pill ${statusTone}"
        @click=${() => ctx.setTab("more", "connections")}
      >
        <span class="ha-status-dot" aria-hidden="true"></span>
        <span>${statusLabel}</span>
      </button>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <div class="k">
            ${isFiltered
              ? `${tr(lang, "filtered_lbl")} (${[ctx.globalBank, ctx.globalClass.toUpperCase()].filter(Boolean).join(" · ")})`
              : tr(lang, "total_net_worth")}
            ${infoTip(tr(lang, "nw_tip"))}
          </div>
          <div class="hero faserf-num privacy-val">${fmtEur(netWorthVal, 2, locale)}</div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
            <span class="pill ${delta < 0 ? "neg" : "pos"} privacy-val">
              ${delta >= 0 ? "+" : ""}${fmtEur(delta, 2, locale)} (${fmtPct(deltaPct, true, locale)}) · ${rangeDisp}
            </span>
            ${netWorthVal > 0 && infRate > 0
              ? html`<span class="pill privacy-val">${tr(lang, "real_adj")} (${rangeDisp}, ${fmtPct(infDragPct, true, locale)}): ${fmtEur(realAdjVal, 0, locale)} ${infoTip(tr(lang, "real_adj_tip"))}</span>`
              : nothing}
          </div>
        </div>
        <div class="ha-seg-group">
          ${(["7D", "30D", "90D", "YTD", "1Y", "MAX"] as ChartRange[]).map((r) => {
            const isAvail = ctx.isRangeAvailable(r, availDays);
            return html`
              <button
                type="button"
                class="ha-seg-btn ${ctx.range === r ? "active" : ""}"
                ?disabled=${!isAvail}
                @click=${() => ctx.setState({ _range: r, _hoverIdx: null })}
              >${fmtRangeLabel(r, lang)}</button>
            `;
          })}
        </div>
      </div>

      ${renderNetWorthChart(
        slice,
        ctx.hoverIdx,
        (i) => ctx.setState({ _hoverIdx: i }),
        ctx.chartSeries,
        (key) => {
          const next = { ...ctx.chartSeries, [key]: !ctx.chartSeries[key] };
          if (!next.net_worth && !next.depot && !next.cash) next.net_worth = true;
          ctx.setState({ _chartSeries: next });
        },
        lang,
        locale,
      )}
    </div>

    <div class="ha-bento-grid">
      ${renderBentoKpiCard({
        label: tr(lang, "depot_value"),
        value: fmtEur(depotVal, 2, locale),
        delta: fmtPct(pnlPctVal, true, locale),
        deltaTone: pnlVal < 0 ? "neg" : "pos",
        sub: `${tr(lang, "price_gain")}: ${fmtEur(pnlVal, 0, locale)}`,
        sparkline: depSpark,
        privacy: true,
        onClick: () => ctx.setTab("portfolio"),
      })}
      ${renderBentoKpiCard({
        label: tr(lang, "cash_liquidity"),
        value: fmtEur(cashVal, 2, locale),
        delta: expAnnualInt > 0 ? `+${fmtEur(expAnnualInt, 0, locale)}${lang === "de" ? "/J" : "/y"}` : undefined,
        deltaTone: expAnnualInt > 0 ? "pos" : "neutral",
        sub: p?.weighted_cash_interest_rate
          ? `Ø ${Number(p.weighted_cash_interest_rate).toFixed(2).replace(".", locale.startsWith("de") ? "," : ".")}% p.a.`
          : tr(lang, "all_banks_short"),
        sparkline: cashSpark,
        privacy: true,
        onClick: () => ctx.setTab("banking"),
      })}
      ${renderBentoKpiCard({
        label: `${tr(lang, "cashflow_short")} (${rangeDisp})`,
        value: fmtEur(netRange, 0, locale),
        delta: `${savRange.toFixed(1).replace(".", locale.startsWith("de") ? "," : ".")}% ${tr(lang, "saved_suffix")}`,
        deltaTone: netRange < 0 ? "neg" : "pos",
        sub: `+${fmtEur(incRange, 0, locale)} · -${fmtEur(expRange, 0, locale)}`,
        sparkline: nwSpark,
        privacy: true,
        onClick: () => ctx.setTab("cashflow"),
      })}
      ${renderBentoKpiCard({
        label: `${tr(lang, "return_vol")} (${rangeDisp})`,
        value: slice.length >= 2 ? fmtPct(deltaPct, true, locale) : risk?.twror_pct != null ? fmtPct(risk.twror_pct, true, locale) : fmtPct(0, true, locale),
        delta: risk?.volatility_1y_pct != null
          ? `1Y Vol ${risk.volatility_1y_pct.toFixed(1).replace(".", locale.startsWith("de") ? "," : ".")}%`
          : undefined,
        deltaTone: (slice.length >= 2 ? deltaPct : (risk?.twror_pct ?? 0)) >= 0 ? "pos" : "neg",
        sub: risk?.cagr_pct != null ? `CAGR: ${fmtPct(risk.cagr_pct, true, locale)}` : tr(lang, "positions_twror"),
        sparkline: nwSpark,
        onClick: () => ctx.setTab("portfolio"),
      })}
    </div>

    ${avail
      ? html`
          <div role="button" tabindex="0" style="margin-bottom:14px;cursor:pointer;" @click=${() => ctx.setTab("cashflow")} @keydown=${(e: KeyboardEvent) => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.setTab("cashflow"); }
          }}>
            ${renderSafeToSpendGauge({
              label: tr(lang, "avail_income"),
              availableText: fmtEur(avail.available_to_month_end, 2, locale),
              dailyText: `${fmtEur(avail.daily_budget, 2, locale)} ${tr(lang, "per_day")}`,
              daysLeftText: `${avail.days_remaining} ${tr(lang, "days_left")} · ${tr(lang, "expected_lbl")} ${fmtEur(expIncome, 0, locale)} · ${tr(lang, "upcoming_fixed_lbl")} ${fmtEur(avail.upcoming_fixed_costs ?? 0, 0, locale)}`,
              ratio: incRatio,
              privacy: true,
            })}
          </div>
        `
      : nothing}

    ${briefing.length
      ? html`
          <div class="card">
            <div class="card-head" style="margin-bottom:10px;">
              <h3 class="card-title">${tr(lang, "personal_briefing")}</h3>
            </div>
            <div class="ha-briefing-strip">
              ${briefing.map((b) => {
                const targetTab = (b.target_tab || "overview") as TabId;
                const moreSub: MoreSubTab | undefined = b.id === "cash_yield" ? "interest" : undefined;
                const dotCls =
                  b.tone === "pos"
                    ? "ha-briefing-dot pos"
                    : b.tone === "warn"
                      ? "ha-briefing-dot warn"
                      : b.tone === "neg"
                        ? "ha-briefing-dot neg"
                        : "ha-briefing-dot";
                return html`
                  <button
                    type="button"
                    class="ha-briefing-item clickable"
                    @click=${() => ctx.setTab(targetTab, moreSub)}
                  >
                    <span class=${dotCls} aria-hidden="true"></span>
                    <span style="flex:1;min-width:0;">
                      ${tr(lang, b.key, b.params)}
                      <strong style="color:var(--accent);white-space:nowrap;"> ${tr(lang, "open_label")} ›</strong>
                    </span>
                  </button>
                `;
              })}
            </div>
          </div>
        `
      : nothing}

    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "asset_allocation")}</h3>
        </div>
        ${renderDonutChart(
          [
            { label: tr(lang, "etfs_lbl"), value: etfsVal, color: "var(--accent, var(--faserf-accent))" },
            { label: tr(lang, "stocks_lbl"), value: stocksVal, color: "var(--ok, var(--faserf-ok))" },
            { label: tr(lang, "etc_lbl"), value: etcVal, color: "var(--warn, var(--faserf-warn))" },
            { label: tr(lang, "crypto_lbl"), value: cryptoVal, color: "#8b5cf6" },
            { label: tr(lang, "cash_lbl"), value: cashVal, color: "var(--info, var(--faserf-info))" },
          ],
          isFiltered ? tr(lang, "filtered_lbl") : tr(lang, "total_lbl"),
          fmtEur(netWorthVal, 0, locale),
          ctx.allocDonutIdx,
          (idx) => ctx.setState({ _allocDonutIdx: idx }),
          lang,
          locale,
        )}
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "wealth_by_inst")}</h3>
        </div>
        ${byBroker.length
          ? byBroker.map(
              ([name, val]) => html`
                <div
                  class="row-item clickable-row"
                  role="button"
                  tabindex="0"
                  @click=${() => ctx.setState({ _globalBank: ctx.globalBank === name ? "" : name })}
                  @keydown=${(e: KeyboardEvent) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      ctx.setState({ _globalBank: ctx.globalBank === name ? "" : name });
                    }
                  }}
                >
                  <span style="display:flex;align-items:center;gap:10px;min-width:0;">
                    ${ctx.renderBankBadge(name)}
                    <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
                      <strong>${name}</strong>
                      ${ctx.globalBank === name ? html` <span class="pill accent">${tr(lang, "filtered_lbl")}</span>` : nothing}
                    </span>
                  </span>
                  <span class="row-amount privacy-val"><strong>${fmtEur(val, 2, locale)}</strong></span>
                </div>
              `,
            )
          : html`<div class="empty">${tr(lang, "no_inst_data")}</div>`}
      </div>
    </div>
  `;
}
