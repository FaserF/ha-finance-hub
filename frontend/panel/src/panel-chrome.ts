import { html, nothing, svg, type TemplateResult } from "lit";
import {
  isFlowDirty,
  navigateToHaPath,
  reloadIntegrationConfigEntry,
  renderAboutView,
  renderConfigView,
  renderPrivacyToggle,
  setStoredFaserfPrivacy,
  syncPanelUrl,
  type CommandPaletteItem,
  type HaNavItem,
} from "@faserf/ha-ui";
import repoMeta from "virtual:ha-repo-meta";
import type { CopilotSnapshot, PositionItem } from "../../types";
import { type Lang, tr } from "./i18n";
import { renderAssetLogo, renderBankBadgeEl } from "./panel-modals";
import { syncLocationUrl } from "./panel-routing";
import { fmtEur } from "./utils/format";
import type { MoreSubTab, PanelViewContext, TabId } from "./views/types";

export const BRAND_ICON = svg`<svg width="18" height="18" viewBox="0 0 32 32" fill="none" aria-hidden="true"><polygon points="16,2 29,16 16,30 3,16" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="2.2"/><polyline points="10,20 14,15 17,18 22,11" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

export function getPanelTabs(lang: Lang): Array<HaNavItem<TabId>> {
  return [
    { id: "overview", label: tr(lang, "nav_overview"), shortLabel: tr(lang, "nav_overview"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/></svg>` },
    { id: "banking", label: tr(lang, "nav_banking"), shortLabel: tr(lang, "nav_banking"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20 4H4c-1.11 0-1.99.89-1.99 2L2 18c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V6c0-1.11-.89-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/></svg>` },
    { id: "portfolio", label: tr(lang, "nav_portfolio"), shortLabel: tr(lang, "nav_portfolio"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M11 2v20c-5.07-.5-9-4.79-9-10s3.93-9.5 9-10zm2.03 0v8.99H22c-.47-4.74-4.24-8.52-8.97-8.99zm0 11.01V22c4.74-.47 8.5-4.25 8.97-8.99h-8.97z"/></svg>` },
    { id: "cashflow", label: tr(lang, "nav_cashflow"), shortLabel: tr(lang, "nav_cashflow"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z"/></svg>` },
  ];
}

export function getPanelTitleMap(lang: Lang): Record<TabId, string> {
  return {
    overview: tr(lang, "app_title"),
    banking: tr(lang, "nav_banking"),
    portfolio: tr(lang, "nav_portfolio"),
    cashflow: tr(lang, "nav_cashflow"),
    more: tr(lang, "nav_more"),
  };
}

export function renderPanelHeaderActions(host: any, lang: Lang, activeFilters: number): TemplateResult {
  return html`
    ${renderPrivacyToggle(
      host._privacyHidden,
      () => { host._privacyHidden = setStoredFaserfPrivacy(!host._privacyHidden, host); },
      host._privacyHidden ? tr(lang, "show_balances") : tr(lang, "hide_balances"),
    )}
    <button type="button" class="ha-icon-btn" title=${tr(lang, "quick_search")} aria-label=${tr(lang, "quick_search")} @click=${() => { host._cmdOpen = true; host._cmdQuery = ""; }}>
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
    </button>
    <button type="button" class="ha-icon-btn ha-desktop-action ${host._filterOpen ? "active" : ""}" title=${tr(lang, "filter")} aria-label=${tr(lang, "filter")} @click=${() => (host._filterOpen = !host._filterOpen)}>
      <svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M10 18h4v-2h-4v2zM3 6v2h18V6H3zm3 7h12v-2H6v2z"/></svg>
      ${activeFilters > 0 ? html`<span class="ha-badge-dot"></span>` : nothing}
    </button>
    <button type="button" class="ha-icon-btn ha-desktop-action" ?disabled=${host._busy} title=${tr(lang, "refresh_data")} aria-label=${tr(lang, "refresh_data")} @click=${() => void host._load()}>
      <svg class=${host._busy ? "ha-spin" : ""} width="19" height="19" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>
    </button>
    <div style="position:relative;display:inline-flex;">
      <button type="button" class="ha-icon-btn" title=${tr(lang, "nav_more")} aria-label=${tr(lang, "nav_more")} aria-haspopup="menu" aria-expanded=${host._moreMenuOpen ? "true" : "false"} @click=${() => (host._moreMenuOpen = !host._moreMenuOpen)}>
        <svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z"/></svg>
        ${activeFilters > 0 ? html`<span class="ha-badge-dot"></span>` : nothing}
      </button>
      ${host._moreMenuOpen
        ? html`
            <div class="ha-overflow-menu" role="menu">
              <button type="button" role="menuitem" class="ha-overflow-item" @click=${() => { host._filterOpen = !host._filterOpen; host._moreMenuOpen = false; }}><span>${tr(lang, "filter")}</span><strong>${activeFilters || ""}</strong></button>
              <button type="button" role="menuitem" class="ha-overflow-item" @click=${() => { void host._load(); host._moreMenuOpen = false; }}><span>${tr(lang, "refresh_data")}</span><span>↻</span></button>
              <button type="button" role="menuitem" class="ha-overflow-item" @click=${() => { host._langOverride = lang === "de" ? "en" : "de"; host._saveDefaults(); host._moreMenuOpen = false; }}><span>${tr(lang, "lang_auto_tip")}</span><strong>${lang.toUpperCase()}</strong></button>
              <button type="button" role="menuitem" class="ha-overflow-item" @click=${() => { host._pwaModalOpen = true; host._moreMenuOpen = false; }}><span>${tr(lang, "pwa_shortcut")}</span><span>↗</span></button>
              <button type="button" role="menuitem" class="ha-overflow-item" @click=${() => host._setTab("more", "settings")}><span>${tr(lang, "more_settings")}</span><span>›</span></button>
            </div>
          `
        : nothing}
    </div>
  `;
}

export function buildCommandItems(
  host: any,
  tabs: Array<HaNavItem<TabId>>,
  lang: Lang,
  locale: string,
): CommandPaletteItem[] {
  return [
    ...tabs.map((t) => ({ id: `t-${t.id}`, group: "Views", title: t.label, run: () => host._setTab(t.id) })),
    { id: "a-bk", group: "Actions", title: tr(lang, "new_booking"), run: () => host._openAddBooking() },
    { id: "a-pr", group: "Actions", title: host._privacyHidden ? tr(lang, "show_balances") : tr(lang, "hide_balances"), run: () => { host._privacyHidden = setStoredFaserfPrivacy(!host._privacyHidden, host); } },
    { id: "a-sy", group: "Actions", title: tr(lang, "sync_now"), run: () => void host._callAction({ type: "finance_hub/sync_now" }, tr(lang, "sync_now")) },
    ...((host._snap?.portfolio?.all_positions ?? []).slice(0, 35).map((pos: PositionItem) => ({
      id: `pos-${pos.isin || pos.name}`,
      group: tr(lang, "holdings"),
      title: String(pos.display_name || pos.name || pos.isin || ""),
      subtitle: `${pos.broker || ""} ${pos.isin || ""}`.trim(),
      rightText: fmtEur(pos.market_value ?? pos.value ?? 0, 0, locale),
      run: () => { host._setTab("portfolio"); void host._openSecurityDetail(pos); },
    }))),
  ];
}

export function renderPanelFilterBar(host: any, lang: Lang, activeFilters: number): TemplateResult | typeof nothing {
  if (!host._snap || (!host._filterOpen && activeFilters <= 0)) return nothing;
  return html`
    <div class="filter-bar">
      <div class="filter-group">
        <select aria-label=${tr(lang, "all_banks")} .value=${host._globalBank} @change=${(e: Event) => { host._globalBank = (e.target as HTMLSelectElement).value; syncLocationUrl(host._tab, host._moreTab, host._tab === "cashflow" ? host._ui?.cashflowSub : host._tab === "banking" ? host._ui?.bankingSub : undefined, host._globalBank); }}>
          <option value="">${tr(lang, "all_banks")}</option>
          ${host._allBanks().map((b: string) => html`<option value=${b}>${b}</option>`)}
        </select>
        <select aria-label=${tr(lang, "all_classes")} .value=${host._globalClass} @change=${(e: Event) => (host._globalClass = (e.target as HTMLSelectElement).value)}>
          <option value="">${tr(lang, "all_classes")}</option>
          <option value="etf">ETFs</option>
          <option value="stock">${tr(lang, "stocks_lbl")}</option>
          <option value="crypto">${tr(lang, "crypto_lbl")}</option>
          <option value="cash">${tr(lang, "cash_lbl")}</option>
        </select>
      </div>
      <div class="filter-group">
        <button type="button" class="sm" @click=${() => { host._globalBank = ""; host._globalClass = ""; syncLocationUrl(host._tab, host._moreTab, host._tab === "cashflow" ? host._ui?.cashflowSub : host._tab === "banking" ? host._ui?.bankingSub : undefined, ""); }}>${tr(lang, "reset_filter")}</button>
        <button type="button" class="sm" @click=${() => (host._filterOpen = false)}>${tr(lang, "done")}</button>
      </div>
    </div>
  `;
}

export function buildPanelViewContext(host: any, lang: Lang, locale: string): PanelViewContext | null {
  const snap: CopilotSnapshot | undefined = host._snap;
  if (!snap) return null;
  const uiLocale = (host.hass as any)?.locale?.language?.toLowerCase().startsWith("de") || (host.hass as any)?.language?.toLowerCase().startsWith("de") ? "de" : "en";
  return {
    snap,
    lang,
    locale,
    userName: host.hass?.user?.name,
    busy: host._busy,
    range: host._range,
    perfRange: host._perfRange,
    hoverIdx: host._hoverIdx,
    twrorHoverIdx: host._twrorHoverIdx,
    chartSeries: host._chartSeries,
    allocDonutIdx: host._allocDonutIdx,
    catDonutIdx: host._catDonutIdx,
    barMonthIdx: host._barMonthIdx,
    barRange: host._barRange,
    globalBank: host._globalBank,
    globalClass: host._globalClass,
    xrayDim: host._xrayDim,
    posSearch: host._posSearch,
    sortKey: host._sortKey,
    sortAsc: host._sortAsc,
    moversRange: host._moversRange,
    breakdownEnabled: host._breakdownEnabled,
    tagId: host._tagId,
    tagVal: host._tagVal,
    bookingSearch: host._bookingSearch,
    informerQuery: host._informerQuery,
    informerBusy: host._informerBusy,
    informerDetail: host._informerDetail,
    informerResults: host._informerResults,
    txSearch: host._txSearch,
    showInternal: host._showInternal,
    onlyUnreviewed: host._onlyUnreviewed,
    txSourceFilter: host._txSourceFilter,
    txPayFilter: host._txPayFilter,
    statsMode: host._statsMode,
    statsScope: host._statsScope,
    statsYear: host._statsYear,
    ledgerMonth: host._ledgerMonth,
    ledgerDailyView: host._ledgerDailyView,
    budgetCat: host._budgetCat,
    budgetLimit: host._budgetLimit,
    rulePat: host._rulePat,
    ruleCat: host._ruleCat,
    recName: host._recName,
    recAmt: host._recAmt,
    recCadence: host._recCadence,
    recStart: host._recStart,
    stsEditOpen: host._stsEditOpen,
    stsSalaryDay: host._stsSalaryDay,
    stsIncomeOverride: host._stsIncomeOverride,
    moreTab: host._moreTab,
    sysSubTab: host._sysSubTab,
    editingRateKey: host._editingRateKey,
    editingRateVal: host._editingRateVal,
    goalName: host._goalName,
    goalTarget: host._goalTarget,
    simMonthly: host._simMonthly,
    simReturn: host._simReturn,
    simYears: host._simYears,
    simAutoMonths: host._simAutoMonths,
    maId: host._maId,
    maName: host._maName,
    maBal: host._maBal,
    maType: host._maType,
    maIban: host._maIban,
    maRate: host._maRate,
    impAcc: host._impAcc,
    impSrc: host._impSrc,
    impContent: host._impContent,
    mmImportPrompt: host._mmImportPrompt,
    trPhone: host._trPhone,
    trPin: host._trPin,
    trCode: host._trCode,
    trProcessId: host._trProcessId,
    trAction: host._trAction,
    trCookie: host._trCookie,
    trRefresh: host._trRefresh,
    trAuthTab: host._trAuthTab,
    trQrCode: host._trQrCode,
    trQrMsg: host._trQrMsg,
    trAddonDetected: host._trAddonDetected,
    bankingAcc: host._bankingAcc,
    allOptions: host._allOptions,
    expandedEntryId: host._expandedEntryId,
    hubMariaPw: host._hubMariaPw,
    hubDestatisTok: host._hubDestatisTok,
    configContent: renderConfigView(
      repoMeta.domain,
      host._cfg,
      (k, v) => {
        const nextValues = { ...host._cfg.values, [k]: v };
        host._cfg = { ...host._cfg, values: nextValues, dirty: isFlowDirty(host._cfg.initialValues, nextValues) };
      },
      () => void host._saveConfig(),
      (eid) => void host._loadConfig(eid),
      host,
      {
        meta: repoMeta,
        hass: host.hass as any,
        locale: uiLocale,
        onBackStep: () => void host._loadConfig(host._cfg.selectedEntryId),
        onReloadEntry: (eid) => void (host.hass && reloadIntegrationConfigEntry(host.hass as any, eid).then(() => host._loadConfig(eid))),
        onOpenReadme: (secId) => { host._sysSubTab = "about"; host._about = { ...host._about, subTab: "readme", readmeSectionId: secId }; },
        onNavigateHa: (path) => navigateToHaPath(path),
        onCopyDeepLink: (url) => { void navigator.clipboard?.writeText(url); },
      },
    ),
    aboutContent: renderAboutView(
      repoMeta,
      host._about,
      (patch) => {
        host._about = { ...host._about, ...patch };
        syncPanelUrl({ tab: "system", sysTab: "about", aboutSubTab: host._about.subTab, readmeSectionId: host._about.readmeSectionId });
        if (patch.subTab === "issues" && !host._about.issues && !host._about.issuesLoading) void host._loadIssues();
      },
      () => void host._loadIssues(true),
      {
        locale: uiLocale,
        onNavigateHa: (path) => navigateToHaPath(path),
        onCopyText: (text) => { void navigator.clipboard?.writeText(text); },
        onOpenSettings: () => { host._sysSubTab = "config"; },
      },
    ),
    hass: host.hass,
    setToast: (msg: string, isErr = false) => host._setToast(msg, isErr),
    setTab: (t: TabId, sub?: MoreSubTab) => host._setTab(t, sub),
    loadConfig: (eid?: string) => void host._loadConfig(eid),
    setState: (patch: Record<string, unknown>) => { Object.assign(host, patch); },
    uiState: host._ui ?? {},
    setUiState: (patch: Record<string, unknown>) => {
      host._ui = { ...(host._ui ?? {}), ...patch };
      if ("cashflowSub" in patch || "bankingSub" in patch) {
        syncLocationUrl(host._tab, host._moreTab, String(patch.cashflowSub ?? patch.bankingSub ?? ""), host._globalBank);
      }
    },
    callAction: (payload, okMsg) => host._callAction(payload, okMsg),
    openSecurityDetail: (pos) => void host._openSecurityDetail(pos),
    openAddBooking: (tx) => host._openAddBooking(tx),
    openXrayDrilldown: (title, items) => (host._xrayDrilldown = { title, items }),
    lookupInformer: (q) => void host._lookupInformer(q),
    renderLogo: (n, u) => renderAssetLogo(n, u),
    renderBankBadge: (n) => renderBankBadgeEl(n),
    matchesBank: (n) => host._matchesBank(n),
    matchesClass: (c) => host._matchesClass(c),
    allBanks: () => host._allBanks(),
    availableHistoryDays: () => host._availableHistoryDays(),
    isRangeAvailable: (r, d) => host._isRangeAvailable(r, d),
    toggleLang: () => { host._langOverride = lang === "de" ? "en" : "de"; host._saveDefaults(); },
    triggerPwa: () => (host._pwaModalOpen = true),
    shiftLedgerMonth: (delta) => {
      const [y, m] = host._ledgerMonth.split("-").map(Number);
      const dt = new Date(y, m - 1 + delta, 1);
      host._ledgerMonth = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
      host._statsYear = String(dt.getFullYear());
    },
    runMmImport: (dryRun) => host._runMmImport(dryRun),
    exportMmTsv: () => host._exportMmTsv(),
    startTrLogin: () => host._startTrLogin(),
    loadTrQr: (forceRefresh?: boolean) => host._loadTrQr(forceRefresh),
    saveConfigEntry: (eid, opts, label) => void host._callAction({ type: "finance_hub/update_entry_options", entry_id: eid, options: opts }, label),
  };
}
