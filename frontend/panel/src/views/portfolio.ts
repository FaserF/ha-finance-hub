import { html, nothing, type TemplateResult } from "lit";
import type { PositionItem, XRayDimensionItem } from "../../../types";
import {
  renderDividendCalendarChart,
  renderHorizontalBars,
  renderTwrorChart,
  slicePortfolioHistory,
  sliceSnapshots,
} from "../charts";
import { tr } from "../i18n";
import { fmtDate, fmtEur, fmtPct, fmtRangeLabel } from "../utils/format";
import type { PanelViewContext, PerfRange, SortKey, XRayDim } from "./types";

export function renderPortfolioView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const p = snap.portfolio;
  const rawPositions = p?.all_positions ?? [];
  const q = ctx.posSearch.trim().toLowerCase();

  const filtered = rawPositions
    .filter((pos) => ctx.matchesBank(pos.broker) && ctx.matchesClass(pos.asset_class))
    .filter((pos) => {
      if (!q) return true;
      return `${pos.display_name || ""} ${pos.name || ""} ${pos.isin || ""} ${pos.ticker || ""} ${pos.broker || ""}`
        .toLowerCase()
        .includes(q);
    });

  const valOf = (pos: PositionItem) => Number(pos.market_value ?? pos.value ?? 0);
  const pnlOf = (pos: PositionItem) => Number(pos.profit_loss ?? 0);
  const pnlPctOf = (pos: PositionItem) =>
    Number(
      ctx.moversRange === "1D"
        ? (pos.daily_pnl_percent ?? 0)
        : (pos.profit_loss_percent ?? pos.gain_pct ?? 0),
    );

  filtered.sort((a, b) => {
    let cmp = 0;
    if (ctx.sortKey === "name") {
      cmp = String(a.display_name || a.name || "").localeCompare(String(b.display_name || b.name || ""));
    } else if (ctx.sortKey === "pnl") {
      cmp = pnlOf(a) - pnlOf(b);
    } else if (ctx.sortKey === "pnl_pct") {
      cmp = pnlPctOf(a) - pnlPctOf(b);
    } else {
      cmp = valOf(a) - valOf(b);
    }
    return ctx.sortAsc ? cmp : -cmp;
  });

  const toggleSort = (key: SortKey) => {
    if (ctx.sortKey === key) ctx.setState({ _sortAsc: !ctx.sortAsc });
    else ctx.setState({ _sortKey: key, _sortAsc: key === "name" });
  };

  const totalDepot = filtered.reduce((acc, x) => acc + valOf(x), 0) || Number(p?.total_depot || 0);
  const totalInvested = filtered.reduce((acc, x) => acc + Number(x.invested || 0), 0) || Number(p?.total_invested || 0);
  const totalPnl = filtered.reduce((acc, x) => acc + pnlOf(x), 0);
  const totalPnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;

  // Prefer Yahoo-reconstructed historical portfolio series; fallback to live depot snapshots
  const yahooHist = snap.portfolio_history ?? [];
  const perfPts =
    yahooHist.length >= 2
      ? slicePortfolioHistory(yahooHist, ctx.perfRange)
      : sliceSnapshots(snap.snapshots ?? [], ctx.perfRange);

  const risk = snap.xray?.performance ?? snap.xray?.performance_risk;
  const xray = snap.xray;
  const dimMap: Record<XRayDim, Array<XRayDimensionItem | { label: string; pct: number; value?: number }>> = {
    regions: xray?.regions ?? [],
    countries: xray?.countries ?? [],
    sectors: xray?.sectors ?? [],
    currencies: xray?.currencies ?? [],
    top_holdings: (xray?.top_holdings ?? []).map((h) => ({
      label: h.name,
      pct: Number(h.weight_pct || 0),
      value: h.value,
    })),
  };
  const dimItems = dimMap[ctx.xrayDim] ?? [];

  const movers = [...filtered].sort((a, b) => pnlPctOf(b) - pnlPctOf(a));
  const topMovers = movers.slice(0, 5);
  const flopMovers = [...movers].reverse().slice(0, 5);

  const renderMoverRow = (pos: PositionItem) => {
    const pct = pnlPctOf(pos);
    const eur = ctx.moversRange === "1D" ? Number(pos.daily_pnl ?? 0) : pnlOf(pos);
    return html`
      <div class="row-item clickable-row" role="button" tabindex="0" @click=${() => ctx.openSecurityDetail(pos)} @keydown=${(e: KeyboardEvent) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.openSecurityDetail(pos); }
      }}>
        <span style="display:flex;align-items:center;gap:9px;min-width:0;">
          ${ctx.renderLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
          <span style="min-width:0;">
            <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${pos.display_name || pos.name || pos.isin}</div>
            <div class="sub">${pos.broker || "—"} · <span class="privacy-val">${fmtEur(valOf(pos), 2, locale)}</span></div>
          </span>
        </span>
        <span class="row-amount" style="flex-direction:column;align-items:flex-end;gap:1px;">
          <strong class="${pct >= 0 ? "pos" : "neg"}">${fmtPct(pct, true, locale)}</strong>
          <span class="sub privacy-val">${fmtEur(eur, 0, locale)}</span>
        </span>
      </div>
    `;
  };

  const plus = snap.plus;
  const benchmarks = plus?.benchmarks ?? [];
  const bookings = snap.analytics?.bookings;
  const bookingItems = (bookings?.items ?? []).filter((b) =>
    !ctx.bookingSearch || `${b.name} ${b.purpose} ${b.kind}`.toLowerCase().includes(ctx.bookingSearch.toLowerCase()),
  );
  const breakdown = plus?.breakdown ?? [];

  return html`
    <div class="card">
      <div class="card-head">
        <div>
          <div class="k">${tr(lang, "positions_twror")}</div>
          <div class="hero faserf-num privacy-val">${fmtEur(totalDepot, 2, locale)}</div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
            <span class="pill ${totalPnl >= 0 ? "pos" : "neg"} privacy-val">
              ${totalPnl >= 0 ? "+" : ""}${fmtEur(totalPnl, 2, locale)} (${fmtPct(totalPnlPct, true, locale)})
            </span>
            <span class="pill privacy-val">${tr(lang, "invested_capital")}: ${fmtEur(totalInvested, 0, locale)}</span>
          </div>
        </div>
        <div class="ha-seg-group">
          ${(["30D", "90D", "YTD", "1Y", "MAX"] as PerfRange[]).map((r) => html`
            <button
              type="button"
              class="ha-seg-btn ${ctx.perfRange === r ? "active" : ""}"
              @click=${() => ctx.setState({ _perfRange: r, _twrorHoverIdx: null })}
            >${fmtRangeLabel(r, lang)}</button>
          `)}
        </div>
      </div>

      ${renderTwrorChart(
        perfPts,
        ctx.twrorHoverIdx,
        (idx) => ctx.setState({ _twrorHoverIdx: idx }),
        lang,
        locale,
      )}

      <div class="grid" style="margin-top:12px;margin-bottom:0;">
        <div class="kpi"><div class="k">CAGR</div><div class="v">${risk?.cagr_pct != null ? fmtPct(risk.cagr_pct, true, locale) : "—"}</div></div>
        <div class="kpi"><div class="k">${tr(lang, "volatility")}</div><div class="v">${risk?.volatility_1y_pct != null ? fmtPct(risk.volatility_1y_pct, false, locale) : "—"}</div></div>
        <div class="kpi"><div class="k">${tr(lang, "sharpe_lbl")}</div><div class="v">${risk?.sharpe_ratio != null ? risk.sharpe_ratio.toFixed(2).replace(".", locale.startsWith("de") ? "," : ".") : "—"}</div></div>
        <div class="kpi"><div class="k">${tr(lang, "max_dd")}</div><div class="v neg">${risk?.max_drawdown_pct != null ? `-${Math.abs(risk.max_drawdown_pct).toFixed(1).replace(".", locale.startsWith("de") ? "," : ".")}%` : "—"}</div></div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h3 class="card-title">${tr(lang, "xray_title")}</h3>
          ${xray?.weighted_ter != null
            ? html`<span class="pill accent" style="margin-top:4px;">${tr(lang, "weighted_ter")}: ${Number(xray.weighted_ter).toFixed(2).replace(".", locale.startsWith("de") ? "," : ".")}%</span>`
            : nothing}
        </div>
        <div class="ha-seg-group">
          ${([
            ["regions", tr(lang, "regions")],
            ["countries", tr(lang, "countries")],
            ["sectors", tr(lang, "sectors")],
            ["currencies", tr(lang, "currencies")],
            ["top_holdings", tr(lang, "top_10_holdings")],
          ] as Array<[XRayDim, string]>).map(([id, label]) => html`
            <button
              type="button"
              class="ha-seg-btn ${ctx.xrayDim === id ? "active" : ""}"
              @click=${() => ctx.setState({ _xrayDim: id })}
            >${label}</button>
          `)}
        </div>
      </div>
      ${renderHorizontalBars(
        dimItems,
        "var(--accent)",
        (label) => {
          const found = (dimMap[ctx.xrayDim] ?? []).find((x) => x.label === label) as XRayDimensionItem | undefined;
          if (found?.positions?.length) ctx.openXrayDrilldown(label, found.positions);
        },
        lang,
        locale,
      )}
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "top_flop")}</h3>
        <div class="ha-seg-group">
          <button type="button" class="ha-seg-btn ${ctx.moversRange === "1D" ? "active" : ""}" @click=${() => ctx.setState({ _moversRange: "1D" })}>${tr(lang, "one_day")}</button>
          <button type="button" class="ha-seg-btn ${ctx.moversRange === "MAX" ? "active" : ""}" @click=${() => ctx.setState({ _moversRange: "MAX" })}>${tr(lang, "total_range")}</button>
        </div>
      </div>
      ${filtered.length
        ? html`
            <div class="grid-2" style="margin-bottom:0;">
              <div><div class="k" style="margin-bottom:6px;">Top 5</div>${topMovers.map(renderMoverRow)}</div>
              <div><div class="k" style="margin-bottom:6px;">Flop 5</div>${flopMovers.map(renderMoverRow)}</div>
            </div>
          `
        : html`<div class="empty">${tr(lang, "no_pos_data")}</div>`}
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "all_positions")} (${filtered.length})</h3>
        <input
          type="search"
          placeholder=${tr(lang, "search_pos")}
          .value=${ctx.posSearch}
          @input=${(e: Event) => ctx.setState({ _posSearch: (e.target as HTMLInputElement).value })}
        />
      </div>
      <div class="table-wrap ha-desktop-only">
        <table>
          <thead>
            <tr>
              <th aria-sort=${ctx.sortKey === "name" ? (ctx.sortAsc ? "ascending" : "descending") : "none"}><button type="button" class="sm" @click=${() => toggleSort("name")}>${tr(lang, "security")}${ctx.sortKey === "name" ? (ctx.sortAsc ? " ↑" : " ↓") : ""}</button></th>
              <th>${tr(lang, "broker")}</th>
              <th>${tr(lang, "asset_class")}</th>
              <th class="num">${tr(lang, "qty")}</th>
              <th class="num" aria-sort=${ctx.sortKey === "value" ? (ctx.sortAsc ? "ascending" : "descending") : "none"}><button type="button" class="sm" @click=${() => toggleSort("value")}>${tr(lang, "value")}${ctx.sortKey === "value" ? (ctx.sortAsc ? " ↑" : " ↓") : ""}</button></th>
              <th class="num">${tr(lang, "weight")}</th>
              <th class="num" aria-sort=${ctx.sortKey === "pnl" ? (ctx.sortAsc ? "ascending" : "descending") : "none"}><button type="button" class="sm" @click=${() => toggleSort("pnl")}>PnL €${ctx.sortKey === "pnl" ? (ctx.sortAsc ? " ↑" : " ↓") : ""}</button></th>
              <th class="num" aria-sort=${ctx.sortKey === "pnl_pct" ? (ctx.sortAsc ? "ascending" : "descending") : "none"}><button type="button" class="sm" @click=${() => toggleSort("pnl_pct")}>PnL %${ctx.sortKey === "pnl_pct" ? (ctx.sortAsc ? " ↑" : " ↓") : ""}</button></th>
            </tr>
          </thead>
          <tbody>
            ${filtered.length === 0
              ? html`<tr><td colspan="8"><div class="empty">${tr(lang, "no_matching_positions")}</div></td></tr>`
              : filtered.map((pos) => {
              const val = valOf(pos);
              const w = totalDepot > 0 ? (val / totalDepot) * 100 : 0;
              const pnl = pnlOf(pos);
              const pct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
              return html`
                <tr class="clickable-row" @click=${() => ctx.openSecurityDetail(pos)}>
                  <td>
                    <button type="button" style="display:flex;align-items:center;gap:8px;background:transparent;border:none;color:inherit;text-align:left;cursor:pointer;padding:0;font:inherit;">
                      ${ctx.renderLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
                      <div><strong>${pos.display_name || pos.name || pos.isin}</strong><div class="sub">${pos.isin || pos.ticker || ""}</div></div>
                    </button>
                  </td>
                  <td><span class="pill">${pos.broker || "—"}</span></td>
                  <td>
                    <select aria-label=${tr(lang, "asset_override")} style="font-size:0.75rem;padding:2px 4px;"
                      @click=${(e: Event) => e.stopPropagation()}
                      @change=${(e: Event) => {
                        const id = pos.isin || pos.ticker || pos.name;
                        if (id) void ctx.callAction({ type: "finance_hub/set_asset_override", identifier: id, asset_class: (e.target as HTMLSelectElement).value }, tr(lang, "asset_override"));
                      }}>
                      ${["etf", "etc", "stock", "crypto", "other"].map((c) => html`<option value=${c} ?selected=${String(pos.asset_class || "").toLowerCase() === c}>${c.toUpperCase()}</option>`)}
                    </select>
                  </td>
                  <td class="num">${pos.quantity != null ? Number(pos.quantity).toFixed(2) : "—"}</td>
                  <td class="num privacy-val"><strong>${fmtEur(val, 2, locale)}</strong></td>
                  <td class="num">${w.toFixed(1)}%</td>
                  <td class="num ${pnl >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(pnl, 2, locale)}</td>
                  <td class="num ${pct >= 0 ? "pos" : "neg"}">${fmtPct(pct, true, locale)}</td>
                </tr>
              `;
            })}
          </tbody>
        </table>
      </div>
      <div class="ha-mobile-only">
        ${filtered.map((pos) => {
          const val = valOf(pos);
          const pct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
          return html`
            <div class="ha-mobile-row clickable-row" role="button" tabindex="0" @click=${() => ctx.openSecurityDetail(pos)} @keydown=${(e: KeyboardEvent) => {
              if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ctx.openSecurityDetail(pos); }
            }}>
              <div style="display:flex;align-items:center;gap:9px;min-width:0;flex:1;">
                ${ctx.renderLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
                <div style="min-width:0;">
                  <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${pos.display_name || pos.name || pos.isin}</div>
                  <div class="sub">${pos.broker || "—"} · ${String(pos.asset_class || "").toUpperCase()}</div>
                </div>
              </div>
              <div class="num nowrap">
                <strong class="privacy-val">${fmtEur(val, 2, locale)}</strong>
                <div class="${pct >= 0 ? "pos" : "neg"}" style="font-size:0.75rem;">${fmtPct(pct, true, locale)}</div>
              </div>
            </div>
          `;
        })}
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "benchmark_cmp")}</h3></div>
        ${benchmarks.length
          ? benchmarks.map((b) => html`
              <div class="row-item">
                <span><strong>${b.name}</strong><div class="sub">Benchmark: ${fmtPct(b.period_pct, true, locale)}</div></span>
                <span class="row-amount ${b.alpha_pct >= 0 ? "pos" : "neg"}"><strong>Alpha ${fmtPct(b.alpha_pct, true, locale)}</strong></span>
              </div>
            `)
          : html`<div class="empty">${tr(lang, "no_data")}</div>`}
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "div_int_cal")}</h3></div>
        <div class="grid" style="margin-bottom:8px;">
          <div class="kpi"><div class="k">${tr(lang, "received_divs")}</div><div class="v pos privacy-val">${fmtEur(plus?.dividend_interest_calendar?.received_dividends_total, 2, locale)}</div></div>
          <div class="kpi"><div class="k">${tr(lang, "received_int")}</div><div class="v pos privacy-val">${fmtEur(plus?.dividend_interest_calendar?.received_interest_total, 2, locale)}</div></div>
        </div>
        ${renderDividendCalendarChart(
          plus?.dividend_interest_calendar?.dividends_by_month ?? {},
          plus?.dividend_interest_calendar?.interest_by_month ?? {},
          lang,
          locale,
        )}
      </div>
    </div>

    <div class="card">
      <details class="ha-disclosure" style="border-top:none;margin-top:0;padding-top:0;">
        <summary><strong>${tr(lang, "breakdown_title")} &amp; ${tr(lang, "bookings")}</strong></summary>
        <div style="margin-top:10px;">
          <div class="k" style="margin-bottom:6px;">${tr(lang, "breakdown_title")} (${breakdown.length})</div>
          ${breakdown.slice(0, 20).map((r) => html`
            <div class="row-item">
              <span style="min-width:0;">
                <strong>${r.name}</strong>
                <div class="sub">Direct: ${fmtEur(r.direct_value, 0, locale)} · ETF: ${fmtEur(r.indirect_value, 0, locale)}</div>
              </span>
              <span class="row-amount privacy-val"><strong>${fmtEur(r.total_value, 0, locale)}</strong> <span class="sub">${r.weight_pct.toFixed(1)}%</span></span>
            </div>
          `)}
          <hr style="border:none;border-top:1px solid var(--border);margin:12px 0;" />
          <div class="k" style="margin-bottom:6px;">${tr(lang, "bookings")} (${bookingItems.length})</div>
          <input type="search" aria-label=${tr(lang, "search_bookings")} placeholder=${tr(lang, "search_bookings")} .value=${ctx.bookingSearch} @input=${(e: Event) => ctx.setState({ _bookingSearch: (e.target as HTMLInputElement).value })} style="width:100%;max-width:320px;margin-bottom:8px;" />
          ${bookingItems.slice(0, 15).map((item) => html`
            <div class="row-item">
              <span style="min-width:0;"><strong>${item.name}</strong> <span class="pill">${item.kind}</span><div class="sub">${fmtDate(item.date, locale)} · ${item.purpose}</div></span>
              <span class="row-amount ${item.amount >= 0 ? "pos" : "neg"} privacy-val"><strong>${fmtEur(item.amount, 2, locale)}</strong></span>
            </div>
          `)}
        </div>
      </details>
    </div>
  `;
}
