import { LitElement, html, nothing, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { CopilotSnapshot, HassLike, PositionItem, XRayDimensionItem } from "../../shared/types";
import { fmtDate, fmtEur, fmtPct, infoTip, type NetWorthSeriesToggle, renderDividendCalendarChart, renderDonutChart, renderHorizontalBars, renderIncomeExpenseBars, renderNetWorthChart, renderTwrorChart, sliceSnapshots } from "./charts";
import { type Lang, resolveLang, tr } from "./i18n";
import repoMeta from "virtual:ha-repo-meta";
import {
  resolveInitialPanelRoute,
  reloadIntegrationConfigEntry,
  extractFlowValues,
  getStoredFaserfPrivacy,
  type AboutViewState,
  type CommandPaletteItem,
  type ConfigViewState,
  type HaNavItem,
  fetchOpenGitHubIssues,
  loadIntegrationOptionsFlow,
  renderAboutView,
  renderBentoKpiCard,
  renderBottomSheet,
  renderCommandPalette,
  renderConfigView,
  renderFab,
  renderHaNav,
  renderHaTopBar,
  renderPrivacyToggle,
  renderSafeToSpendGauge,
  renderSkeletonCards,
  renderSkeletonRows,
  setStoredFaserfPrivacy,
  submitIntegrationOptionsFlow,
} from "@faserf/ha-ui";
import { panelStyles } from "./styles";

type TabId = "overview" | "banking" | "portfolio" | "cash" | "cashflow" | "accounts" | "system";
type RangeId = "7D" | "30D" | "90D" | "YTD" | "1Y" | "MAX";
type XRayDim = "regions" | "countries" | "sectors" | "currencies" | "top_holdings";
type SortKey = "value" | "pnl" | "pnl_pct" | "name";

const STORAGE_DEFAULTS_KEY = "finance_hub_copilot_defaults_v1";

interface SavedDefaults {
  bank?: string;
  assetClass?: string;
  range?: RangeId;
  tab?: TabId;
  showInternal?: boolean;
  lang?: "auto" | Lang;
}

@customElement("finance-hub-panel")
export class FinTSCopilotPanel extends LitElement {
  static styles = panelStyles;

  @property({ attribute: false }) public hass?: HassLike;
  @property({ attribute: false }) public route?: { path?: string; prefix?: string };
  @property({ type: Boolean }) public narrow = false;
  @property({ type: Boolean, reflect: true }) public standalone = false;
  @state() private _privacyHidden = false;
  @state() private _cmdOpen = false;
  @state() private _cmdQuery = "";
  @state() private _xrayDrilldown: { title: string; items: Array<{ name?: string; isin?: string; value?: number }> } | null = null;
  @state() private _tab: TabId = "overview";
  @state() private _sysTab: "config" | "about" = "config";
  @state() private _preferredEntryId?: string;
  private _issuesFetchedAt = 0;
  @state() private _about: AboutViewState = {
    subTab: "overview",
    readmeSectionId: repoMeta.readmeSections[0]?.id ?? "overview",
  };
  @state() private _cfg: ConfigViewState = { values: {} };
  @state() private _range: RangeId = "90D";
  @state() private _hoverIdx: number | null = null;
  @state() private _chartSeries: NetWorthSeriesToggle = { net_worth: true, depot: false, cash: false };
  @state() private _barRange: "12M" | "ALL" = "12M";
  @state() private _hideDegradedBanner = false;
  @state() private _snap?: CopilotSnapshot;
  @state() private _busy = false;
  @state() private _filterOpen = false;
  @state() private _error = "";
  @state() private _msg = "";
  private _toastTimer?: number;

  // Global persistent filters (apply across all tabs)
  @state() private _globalBank = "";
  @state() private _globalClass = "";
  @state() private _hasSavedDefaults = false;

  // Portfolio filters & X-Ray
  @state() private _xrayDim: XRayDim = "regions";
  @state() private _posSearch = "";
  @state() private _sortKey: SortKey = "value";
  @state() private _sortAsc = false;

  // Cashflow filters & forms
  @state() private _txSearch = "";
  @state() private _showInternal = false;
  @state() private _budgetCat = "";
  @state() private _budgetLimit = "";
  @state() private _rulePat = "";
  @state() private _ruleCat = "";
  @state() private _kpiRange: "1D" | "7D" | "30D" | "90D" | "YTD" | "1Y" | "MAX" = "1Y";
  @state() private _moversRange: "1D" | "MAX" = "MAX";
  @state() private _bookingSearch = "";
  @state() private _onlyUnreviewed = false;
  @state() private _informerQuery = "";
  @state() private _informerDetail: Record<string, any> | null = null;
  @state() private _informerResults: Array<Record<string, any>> = [];
  @state() private _informerBusy = false;
  @state() private _goalName = "";
  @state() private _goalTarget = "";
  @state() private _simMonthly = "0";
  @state() private _simMonthlyEdited = false;
  @state() private _simAutoMonths = 0;
  @state() private _simReturn = "7";
  @state() private _simYears = "15";
  @state() private _breakdownEnabled = true;
  @state() private _tagId = "";
  @state() private _tagVal = "";
  @state() private _txType: "expense" | "income" | "transfer" = "expense";
  @state() private _txAmt = "";
  @state() private _txDate = new Date().toISOString().slice(0, 10);
  @state() private _txCat = "Groceries";
  @state() private _txAcc = "Bargeld";
  @state() private _txPaymentMethod = "";
  @state() private _txNote = "";
  @state() private _txEditId = "";
  @state() private _txPayFilter = "all";
  @state() private _recName = "";
  @state() private _recAmt = "";
  @state() private _recCadence: "monthly" | "quarterly" | "yearly" | "weekly" | "daily" = "monthly";
  @state() private _recStart = new Date().toISOString().slice(0, 10);
  @state() private _mmImportPrompt: { imported: number; skipped: number; years: string[]; dryRun: boolean; hasEntry: boolean } | null = null;
  @state() private _statsMode: "expense" | "income" = "expense";
  @state() private _statsScope: "annually" | "ytd" | "monthly" = "annually";
  @state() private _statsYear = new Date().getFullYear().toString();
  @state() private _ledgerMonth = new Date().toISOString().slice(0, 7);
  @state() private _ledgerDailyView = true;
  @state() private _txSourceFilter: "all" | "bank" | "manual" | "cash" = "all";

  // Manual account & CSV import
  @state() private _maId = "";
  @state() private _maName = "";
  @state() private _maBal = "";
  @state() private _maType = "girokonto";
  @state() private _maIban = "";
  @state() private _maRate = "";
  @state() private _impAcc = "";
  @state() private _impSrc = "ing_csv";
  @state() private _impContent = "";
  @state() private _allOptions: { hub: any; entries: any[] } | null = null;
  @state() private _expandedEntryId = "";
  @state() private _hubMariaPw = "";
  @state() private _hubDestatisTok = "";
  @state() private _mariaTestMsg = "";

  // Trade Republic inline re-auth
  @state() private _trPhone = "";
  @state() private _trPin = "";
  @state() private _trCode = "";
  @state() private _trProcessId = "";
  @state() private _trAction = "DEVICE_CONFIRMATION";
  @state() private _trCookie = "";
  @state() private _trRefresh = "";
  @state() private _allocDonutIdx: number | null = null;
  @state() private _catDonutIdx: number | null = null;
  @state() private _twrorHoverIdx: number | null = null;
  @state() private _barMonthIdx: number | null = null;
  @state() private _pwaModalOpen = false;
  @state() private _moreMenuOpen = false;
  @state() private _detailPos: PositionItem | null = null;
  @state() private _bankingAcc: any = null;
  @state() private _secChartRange: "1d" | "5d" | "1mo" | "3mo" | "1y" = "1mo";
  @state() private _yahooDetail: Record<string, any> | null = null;
  @state() private _secDetailBusy = false;
  @state() private _editingRateKey = "";
  @state() private _editingRateVal = "";
  @state() private _langOverride: "auto" | Lang = "auto";
  private _installPrompt: any = null;
  private _onBeforeInstall = (e: Event) => {
    e.preventDefault();
    this._installPrompt = e;
  };
  private _onKeyDown = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      this._cmdOpen = !this._cmdOpen;
      this._cmdQuery = "";
    } else if (e.key === "Escape") {
      if (this._cmdOpen) this._cmdOpen = false;
      if (this._xrayDrilldown) this._xrayDrilldown = null;
    }
  };

  private _onLocationChanged = () => {
    this._applyRouteFromLocation(false);
  };

  private _syncUrl(): void {
    try {
      const url = new URL(window.location.href);
      const params = url.searchParams;
      params.delete("config_entry");
      params.delete("sub");
      params.delete("section");
      if (this._tab === "system") {
        if (this._sysTab === "about") {
          params.set("tab", "about");
          if (this._about.subTab && this._about.subTab !== "overview") {
            params.set("sub", this._about.subTab);
            if (this._about.subTab === "readme" && this._about.readmeSectionId) {
              params.set("section", this._about.readmeSectionId);
            }
          }
        } else {
          params.set("tab", "settings");
          const entryId = this._cfg.selectedEntryId ?? this._preferredEntryId;
          if (entryId) {
            params.set("config_entry", entryId);
          }
        }
      } else if (this._tab && this._tab !== "overview") {
        params.set("tab", this._tab);
      } else {
        params.delete("tab");
      }
      const nextSearch = params.toString();
      const nextUrl = `${url.pathname}${nextSearch ? `?${nextSearch}` : ""}${url.hash}`;
      const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      if (nextUrl !== currentUrl) {
        window.history.replaceState(window.history.state, "", nextUrl);
      }
    } catch {
      // Ignore restricted history API contexts
    }
  }

  private _setTab(tab: TabId): void {
    this._tab = tab;
    this._syncUrl();
  }

  private _applyRouteFromLocation(isInitial = false): void {
    try {
      const search = window.location.search || "";
      const pathname = this.route?.path || window.location.pathname || "";
      const params = new URLSearchParams(search);
      const urlBank = params.get("bank");
      const urlQuery = params.get("q") || params.get("isin") || "";
      if (urlBank) this._globalBank = urlBank;

      const entryId = params.get("config_entry") || undefined;
      const tabParam = (params.get("tab") || params.get("view") || "").toLowerCase();
      const subParam = (params.get("sub") || "").toLowerCase();
      const sectionParam = params.get("section") || undefined;
      const pathLow = pathname.replace(/\/+$/, "").toLowerCase();
      const knownTabs: TabId[] = ["overview", "banking", "portfolio", "cash", "cashflow", "accounts"];

      if (
        entryId ||
        tabParam === "settings" ||
        tabParam === "config" ||
        pathLow.endsWith("/settings") ||
        pathLow.endsWith("/config")
      ) {
        this._tab = "system";
        this._sysTab = "config";
        this._preferredEntryId = entryId;
        if (
          !isInitial &&
          this.hass?.callApi &&
          !this._cfg.loading &&
          (!this._cfg.entries || (entryId && this._cfg.selectedEntryId !== entryId))
        ) {
          void this._loadConfig(entryId);
        }
        return;
      }

      if (tabParam === "about" || pathLow.endsWith("/about")) {
        this._tab = "system";
        this._sysTab = "about";
        if (subParam === "overview" || subParam === "readme" || subParam === "issues") {
          this._about = {
            ...this._about,
            subTab: subParam,
            ...(sectionParam ? { readmeSectionId: sectionParam } : {}),
          };
          if (subParam === "issues" && !this._about.issues && !this._about.issuesLoading) {
            void this._loadIssues();
          }
        } else if (sectionParam) {
          this._about = { ...this._about, subTab: "readme", readmeSectionId: sectionParam };
        }
        return;
      }

      if (tabParam && knownTabs.includes(tabParam as TabId)) {
        this._tab = tabParam as TabId;
        if (urlQuery) {
          if (tabParam === "cashflow") this._txSearch = urlQuery;
          if (tabParam === "portfolio") this._posSearch = urlQuery;
        }
        return;
      }

      if (isInitial) {
        const resolved = resolveInitialPanelRoute(repoMeta.panelConfig, search);
        if (resolved.tab === "system") {
          this._tab = "system";
          this._sysTab = resolved.sysTab;
          this._preferredEntryId = resolved.entryId;
        }
      }
    } catch {
      // Ignore routing errors in restricted contexts
    }
  }

  connectedCallback(): void {
    super.connectedCallback();
    this._loadDefaults();
    this._applyRouteFromLocation(true);
    this._privacyHidden = getStoredFaserfPrivacy();
    setStoredFaserfPrivacy(this._privacyHidden, this);
    try {
      window.addEventListener("beforeinstallprompt", this._onBeforeInstall);
      window.addEventListener("keydown", this._onKeyDown);
      window.addEventListener("location-changed", this._onLocationChanged);
      window.addEventListener("popstate", this._onLocationChanged);
      if (!document.querySelector('link[data-fh-manifest="1"]')) {
        const link = document.createElement("link");
        link.rel = "manifest";
        link.href = "/api/finance_hub/manifest.webmanifest";
        link.setAttribute("data-fh-manifest", "1");
        document.head.appendChild(link);
      }
      if (!document.querySelector('meta[name="apple-mobile-web-app-title"]')) {
        const meta = document.createElement("meta");
        meta.name = "apple-mobile-web-app-title";
        meta.content = "Finance Hub";
        document.head.appendChild(meta);
      }
    } catch {
      // Ignore DOM restrictions in headless test environments
    }
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    try {
      window.removeEventListener("beforeinstallprompt", this._onBeforeInstall);
      window.removeEventListener("keydown", this._onKeyDown);
      window.removeEventListener("location-changed", this._onLocationChanged);
      window.removeEventListener("popstate", this._onLocationChanged);
    } catch {
      // Ignore
    }
  }

  private _loadDefaults(): void {
    try {
      const raw = localStorage.getItem(STORAGE_DEFAULTS_KEY);
      if (raw) {
        const d = JSON.parse(raw) as SavedDefaults;
        if (d.bank !== undefined) this._globalBank = d.bank;
        if (d.assetClass !== undefined) this._globalClass = d.assetClass;
        if (d.range) this._range = d.range;
        if (d.tab) this._tab = d.tab;
        if (typeof d.showInternal === "boolean") this._showInternal = d.showInternal;
        if (d.lang === "auto" || d.lang === "de" || d.lang === "en") this._langOverride = d.lang;
        this._hasSavedDefaults = true;
      }
      const params = new URLSearchParams(window.location.search);
      const urlBank = params.get("bank");
      const urlTab = params.get("tab") as TabId | null;
      if (urlBank) this._globalBank = urlBank;
      if (urlTab && ["overview", "portfolio", "cash", "cashflow", "accounts"].includes(urlTab)) {
        this._tab = urlTab;
      }
    } catch {
      // Ignore storage errors in restricted contexts
    }
  }

  private _saveDefaults(): void {
    try {
      const payload: SavedDefaults = {
        bank: this._globalBank,
        assetClass: this._globalClass,
        range: this._range,
        tab: this._tab,
        showInternal: this._showInternal,
        lang: this._langOverride,
      };
      localStorage.setItem(STORAGE_DEFAULTS_KEY, JSON.stringify(payload));
      this._hasSavedDefaults = true;
      this._msg = "Default filters saved persistently.";
    } catch {
      this._error = "Could not save defaults in browser storage.";
    }
  }

  private _resetFilters(clearSaved = false): void {
    this._globalBank = "";
    this._globalClass = "";
    this._posSearch = "";
    this._txSearch = "";
    if (clearSaved) {
      try {
        localStorage.removeItem(STORAGE_DEFAULTS_KEY);
        this._hasSavedDefaults = false;
        this._msg = "Saved default filters cleared.";
      } catch {
        // ignore
      }
    }
  }

  private _allBanks(): string[] {
    const set = new Set<string>();
    const p = this._snap?.portfolio;
    Object.keys(p?.by_broker || {}).forEach((b) => b && set.add(b));
    (p?.all_positions || []).forEach((pos) => pos.broker && set.add(pos.broker));
    (p?.cash_accounts || []).forEach((c) => c.broker && set.add(c.broker));
    (this._snap?.accounts || []).forEach((a) => a.bank && set.add(a.bank));
    return [...set].sort((a, b) => a.localeCompare(b));
  }

  private _matchesBank(name: string | undefined | null): boolean {
    if (!this._globalBank) return true;
    const target = this._globalBank.toLowerCase();
    const val = String(name || "").toLowerCase();
    return val === target || val.includes(target) || target.includes(val);
  }

  private _matchesClass(cls: string | undefined | null): boolean {
    if (!this._globalClass) return true;
    return String(cls || "").toLowerCase() === this._globalClass;
  }

  protected updated(changed: Map<string, unknown>): void {
    if (changed.has("route") && changed.get("route") !== undefined) {
      this._applyRouteFromLocation(false);
    }
    if (changed.has("hass") && this.hass) {
      if (!this._snap && !this._busy) void this._load();
      if (
        this._tab === "system" &&
        this._sysTab === "config" &&
        this.hass.callApi &&
        !this._cfg.loading &&
        (!this._cfg.entries ||
          (this._preferredEntryId && this._cfg.selectedEntryId !== this._preferredEntryId))
      ) {
        void this._loadConfig(this._preferredEntryId);
      }
    }
  }

  private _setToast(msg: string, isError = false): void {
    if (this._toastTimer) window.clearTimeout(this._toastTimer);
    if (isError) {
      this._error = msg;
      this._msg = "";
    } else {
      this._msg = msg;
      this._error = "";
    }
    this._toastTimer = window.setTimeout(() => {
      this._msg = "";
      this._error = "";
    }, 4500);
  }

  private _renderSkeleton() {
    return html`
      <div class="card">
        <div class="ha-skeleton" style="width:120px;height:14px;margin-bottom:10px"></div>
        <div class="ha-skeleton" style="width:220px;height:36px;margin-bottom:12px"></div>
        <div class="ha-skeleton" style="width:100%;height:180px"></div>
      </div>
      <div class="grid">
        ${[0, 1, 2, 3].map(() => html`<div class="kpi"><div class="ha-skeleton" style="width:60%;height:12px;margin-bottom:8px"></div><div class="ha-skeleton" style="width:80%;height:22px"></div></div>`)}
      </div>
    `;
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    this._busy = true;
    this._error = "";
    const optsPromise = this.hass
      .callWS<{ hub: any; entries: any[] }>({ type: "finance_hub/get_all_options" })
      .then((res) => {
        this._allOptions = res;
      })
      .catch(() => {
        // Non-blocking background load for live settings
      });
    try {
      const snap = await this.hass.callWS<CopilotSnapshot>({ type: "finance_hub/copilot_snapshot" });
      this._snap = snap;
      if (!this._simMonthlyEdited) {
        const series = this._snap?.analytics?.monthly_series ?? [];
        if (series.length) {
          const recent = series.slice(-12);
          const avg = recent.reduce((acc, m) => acc + (Number(m.income || 0) - Number(m.expenses || 0)), 0) / recent.length;
          this._simMonthly = String(Math.max(0, Math.round(avg)));
          this._simAutoMonths = recent.length;
        }
      }
    } catch (err) {
      this._setToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      this._busy = false;
      void optsPromise;
    }
  }

  private async _callAction(payload: Record<string, unknown>, okMsg: string): Promise<boolean> {
    if (!this.hass) return false;
    this._busy = true;
    this._error = "";
    this._msg = "";
    try {
      await this.hass.callWS(payload);
      this._msg = okMsg;
      await this._load();
      return true;
    } catch (err) {
      this._error = err instanceof Error ? err.message : String(err);
      return false;
    } finally {
      this._busy = false;
    }
  }

  private async _lookupInformer(query: string) {
    const q = query.trim();
    if (!q || !this.hass) return;
    this._informerQuery = q;
    this._informerBusy = true;
    try {
      const res = await this.hass.callWS<{
        results?: Array<Record<string, any>>;
        detail?: Record<string, any> | null;
      }>({ type: "finance_hub/informer_lookup", query: q });
      this._informerDetail = res?.detail ?? null;
      this._informerResults = res?.results ?? [];
    } catch (err) {
      this._error = err instanceof Error ? err.message : String(err);
    } finally {
      this._informerBusy = false;
    }
  }

  private _lang(): Lang {
    return resolveLang(this.hass?.locale?.language, this._langOverride);
  }

  private _renderLogo(name?: string, logoUrl?: string) {
    const label = (name || "?").trim();
    const initials = label
      .split(/\s+/)
      .slice(0, 2)
      .map((w) => w[0] || "")
      .join("")
      .toUpperCase() || "?";
    return html`
      <span class="asset-logo-wrap">
        <span>${initials}</span>
        ${logoUrl
          ? html`<img src=${logoUrl} alt="" loading="lazy" style="position:absolute;inset:0;"
              @error=${(e: Event) => { (e.target as HTMLImageElement).style.display = "none"; }} />`
          : nothing}
      </span>
    `;
  }

  private async _openSecurityDetail(pos: PositionItem, range?: "1d" | "5d" | "1mo" | "3mo" | "1y") {
    this._detailPos = pos;
    const rng = range ?? this._secChartRange;
    this._secChartRange = rng;
    if (!this.hass) return;
    this._secDetailBusy = true;
    try {
      const res = await this.hass.callWS<{ informer?: Record<string, any> | null; yahoo?: Record<string, any> | null }>({
        type: "finance_hub/security_detail",
        query: pos.isin || pos.ticker || pos.name || "",
        isin: pos.isin || "",
        range: rng,
      });
      this._informerDetail = res?.informer?.detail ?? res?.informer ?? null;
      this._yahooDetail = res?.yahoo ?? null;
    } catch {
      if (pos.isin) void this._lookupInformer(pos.isin);
    } finally {
      this._secDetailBusy = false;
    }
  }

  private _locale(): string {
    return this._lang() === "de" ? "de-DE" : "en-US";
  }

  private _toggleLang(): void {
    const next: Lang = this._lang() === "de" ? "en" : "de";
    this._langOverride = next;
    this._saveDefaults();
  }

  private _availableHistoryDays(): number {
    const dates: string[] = [];
    for (const s of this._snap?.snapshots ?? []) {
      if (s.date) dates.push(String(s.date).slice(0, 10));
    }
    for (const t of this._snap?.transactions ?? []) {
      if (t.date) dates.push(String(t.date).slice(0, 10));
    }
    if (!dates.length) return 0;
    dates.sort();
    const first = new Date(dates[0]).getTime();
    if (Number.isNaN(first)) return 0;
    return Math.max(1, Math.round((Date.now() - first) / 86400000));
  }

  private _isRangeAvailable(r: string, availDays: number): boolean {
    if (r === "1D" || r === "7D" || r === "MAX") return true;
    if (r === "30D") return availDays >= 8;
    if (r === "90D") return availDays >= 31;
    if (r === "1Y") return availDays >= 91;
    if (r === "YTD") return availDays >= 2;
    return true;
  }

  private _renderOverview() {
    const p = this._snap?.portfolio;
    const isFiltered = Boolean(this._globalBank || this._globalClass);
    const filteredPositions = (p?.all_positions ?? []).filter(
      (x) => this._matchesBank(x.broker) && (this._globalClass === "cash" ? false : this._matchesClass(x.asset_class)),
    );
    const filteredCashAccs = (p?.cash_accounts ?? []).filter(
      (c) => this._matchesBank(c.broker || c.name) && (!this._globalClass || this._globalClass === "cash"),
    );

    const etfsVal = isFiltered
      ? filteredPositions.filter((x) => (x.asset_class || "").toLowerCase() === "etf").reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
      : Number(p?.etfs_total || 0);
    const stocksVal = isFiltered
      ? filteredPositions.filter((x) => (x.asset_class || "").toLowerCase() === "stock").reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
      : Number(p?.stocks_total || 0);
    const cryptoVal = isFiltered
      ? filteredPositions.filter((x) => (x.asset_class || "").toLowerCase() === "crypto").reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0)
      : Number(p?.crypto_total || 0);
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
      ? (investedVal > 0 ? (pnlVal / investedVal) * 100 : 0)
      : Number(p?.unrealized_pnl_percent || 0);

    const pts = this._snap?.snapshots ?? [];
    const slice = sliceSnapshots(pts, this._range);
    const firstVal = slice.length >= 2 ? Number(slice[0].net_worth || 0) : 0;
    const lastVal = slice.length >= 2 ? Number(slice[slice.length - 1].net_worth || 0) : Number(p?.total_net_worth || 0);
    const delta = slice.length >= 2 ? lastVal - firstVal : 0;
    const deltaPct = firstVal > 0 ? (delta / firstVal) * 100 : 0;
    const spanDays = slice.length >= 2 && slice[0].date && slice[slice.length - 1].date
      ? Math.max(1, Math.round((new Date(slice[slice.length - 1].date).getTime() - new Date(slice[0].date).getTime()) / 86400000))
      : 0;
    const rangeTargetDays: Record<RangeId, number> = { "7D": 7, "30D": 30, "90D": 90, YTD: 365, "1Y": 365, MAX: 0 };
    const cutoffIso = (() => {
      if (this._range === "MAX") return "";
      const now = new Date();
      if (this._range === "YTD") return `${now.getFullYear()}-01-01`;
      const days = rangeTargetDays[this._range] || 90;
      return new Date(now.getTime() - days * 86400000).toISOString().slice(0, 10);
    })();
    const rangeTxs = (this._snap?.transactions ?? []).filter(
      (t) => !t.is_internal && (!cutoffIso || String(t.date || "") >= cutoffIso),
    );
    const backendCf = this._snap?.analytics?.cashflow_by_range?.[this._range];
    const rangeInc = backendCf
      ? Number(backendCf.income || 0)
      : rangeTxs.filter((t) => Number(t.amount || 0) > 0).reduce((s, t) => s + Number(t.amount || 0), 0);
    const rangeExp = backendCf
      ? Number(backendCf.expenses || 0)
      : rangeTxs.filter((t) => Number(t.amount || 0) < 0).reduce((s, t) => s + Math.abs(Number(t.amount || 0)), 0);
    const rangeSavingsPct = backendCf
      ? Number(backendCf.savings_rate || 0)
      : (rangeInc > 0 ? ((rangeInc - rangeExp) / rangeInc) * 100 : 0);
    const locale = this._locale();
    const lang = this._lang();
    const rangeLabel = spanDays > 0 && rangeTargetDays[this._range] > spanDays
      ? `${spanDays}D (${tr(lang, "since")} ${fmtDate(slice[0].date, locale)})`
      : this._range;
    const risk = this._snap?.xray?.performance ?? this._snap?.xray?.performance_risk;
    const byBroker = Object.entries(p?.by_broker || {})
      .filter(([name]) => this._matchesBank(name))
      .sort((a, b) => b[1] - a[1]);

    const avail = this._snap?.plus?.available_income;
    const nwSpark = slice.map((x) => Number(x.net_worth || 0));
    const depotSpark = slice.map((x) => Number(x.total_depot || 0));
    const cashSpark = slice.map((x) => Number(x.total_cash || 0));
    const expAnnualInt = Number(p?.expected_annual_interest || 0);
    const incRatio = avail && avail.income_month > 0
      ? Math.max(0, Math.min(1, avail.available_to_month_end / avail.income_month))
      : 0;

    return html`
      <div class="ha-hero-card">
        <div class="card-head">
          <div>
            <div class="ha-hero-eyebrow">${isFiltered ? `Filtered (${[this._globalBank, this._globalClass.toUpperCase()].filter(Boolean).join(" · ")})` : tr(resolveLang(this.hass?.locale?.language), "total_net_worth")} ${infoTip("Sum of all deduplicated cash accounts, securities depots, and supplemental manual accounts.")}</div>
            <div class="ha-hero-value hero faserf-num privacy-val">${fmtEur(netWorthVal, 2)}</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
              <span class="pill ${delta < 0 ? "neg" : "pos"} privacy-val">${delta >= 0 ? "+" : ""}${fmtEur(delta, 2)} (${fmtPct(deltaPct)}) · ${rangeLabel}</span>
              ${!isFiltered && p?.inflation_adjusted_net_worth
                ? html`<span class="pill privacy-val">${tr(lang, "real_adj")}: ${fmtEur(p.inflation_adjusted_net_worth)} ${infoTip(tr(lang, "real_adj_tip"))}</span>`
                : ""}
            </div>
          </div>
          <div class="pills">
            ${(["7D", "30D", "90D", "YTD", "1Y", "MAX"] as RangeId[]).map(
              (r) => {
                const availDays = this._availableHistoryDays();
                const isAvail = this._isRangeAvailable(r, availDays);
                return html`<button class="sm ${this._range === r ? "active" : ""}" ?disabled=${!isAvail} style=${!isAvail ? "opacity:0.38;cursor:not-allowed;" : ""} title=${!isAvail ? `Nur ${availDays} Tage Historie vorhanden` : r} @click=${() => { if (!isAvail) return; this._range = r; this._kpiRange = r; this._hoverIdx = null; }}>${r}</button>`;
              },
            )}
          </div>
        </div>
        ${(this._snap?.degraded_providers?.length && !this._hideDegradedBanner)
          ? html`
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:7px 12px;margin-bottom:10px;border-radius:10px;background:rgba(245,158,11,0.12);border:1px solid rgba(245,158,11,0.3);font-size:0.78rem;">
                <span>⚠️ Cached fallback active for: <strong>${this._snap.degraded_providers.map((d) => d.name).join(", ")}</strong> (protecting graph from API outage)</span>
                <button type="button" class="sm" @click=${() => (this._hideDegradedBanner = true)}>×</button>
              </div>
            `
          : ""}
        ${renderNetWorthChart(slice, this._hoverIdx, (i) => (this._hoverIdx = i), this._chartSeries, (key) => {
          const next = { ...this._chartSeries, [key]: !this._chartSeries[key] };
          if (!next.net_worth && !next.depot && !next.cash) next.net_worth = true;
          this._chartSeries = next;
        })}
      </div>

      <div class="ha-bento-grid">
        ${renderBentoKpiCard({
          label: tr(lang, "depot_value"),
          value: fmtEur(depotVal, 2),
          delta: fmtPct(pnlPctVal),
          deltaTone: pnlVal < 0 ? "neg" : "pos",
          sub: `PnL: ${fmtEur(pnlVal, 0)}`,
          sparkline: depotSpark,
          privacy: true,
          onClick: () => (this._tab = "portfolio"),
        })}
        ${renderBentoKpiCard({
          label: "Cash & Liquidity",
          value: fmtEur(cashVal, 2),
          delta: expAnnualInt > 0 ? `+${fmtEur(expAnnualInt, 0)}/y` : undefined,
          deltaTone: expAnnualInt > 0 ? "pos" : "neutral",
          sub: p?.weighted_cash_interest_rate ? `Avg: ${Number(p.weighted_cash_interest_rate).toFixed(2)}% p.a.` : "All cash accounts",
          sparkline: cashSpark,
          privacy: true,
          onClick: () => (this._tab = "banking"),
        })}
        ${renderBentoKpiCard({
          label: `Cashflow (${this._range})`,
          value: fmtEur(rangeInc - rangeExp, 0),
          delta: `${rangeSavingsPct.toFixed(1)}% saved`,
          deltaTone: rangeInc - rangeExp < 0 ? "neg" : "pos",
          sub: `In: ${fmtEur(rangeInc, 0)} · Out: ${fmtEur(rangeExp, 0)}`,
          sparkline: nwSpark,
          privacy: true,
          onClick: () => (this._tab = "cashflow"),
        })}
        ${renderBentoKpiCard({
          label: `CAGR / ${this._range}`,
          value: slice.length >= 2 ? fmtPct(deltaPct) : risk?.cagr_pct != null ? fmtPct(risk.cagr_pct) : risk?.twror_pct != null ? fmtPct(risk.twror_pct) : "—",
          delta: risk?.volatility_1y_pct != null ? `Vol ${risk.volatility_1y_pct.toFixed(1)}%` : undefined,
          deltaTone: deltaPct >= 0 ? "pos" : "neg",
          sub: risk?.cagr_pct != null ? `CAGR: ${fmtPct(risk.cagr_pct)}` : "Portfolio return",
          sparkline: nwSpark,
          onClick: () => (this._tab = "portfolio"),
        })}
      </div>
      ${avail
        ? html`<div style="margin-bottom:14px;">${renderSafeToSpendGauge({
            label: "Frei verfügbares Einkommen (Safe-to-Spend)",
            availableText: fmtEur(avail.available_to_month_end, 2),
            dailyText: `${fmtEur(avail.daily_budget, 2)} / Tag`,
            daysLeftText: `${avail.days_remaining} Tage verbleibend · Einnahmen ${fmtEur(avail.income_month, 0)}`,
            ratio: incRatio,
            privacy: true,
          })}</div>`
        : nothing}
      <div class="grid" style="margin-bottom:14px;">
        <div class="kpi">
          <div class="k">Sharpe / Max DD ${infoTip("Sharpe Ratio = (Return - ECB Deposit Rate) / Volatility. Max Drawdown is the largest peak-to-trough depot drop in stored snapshots.")}</div>
          <div class="v faserf-num">${risk?.sharpe_ratio != null ? risk.sharpe_ratio.toFixed(2) : "—"}</div>
          <div class="v-sub">Max Drawdown: ${risk?.max_drawdown_pct != null ? `${risk.max_drawdown_pct.toFixed(1)}%` : "—"}</div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(resolveLang(this.hass?.locale?.language), "asset_allocation")} ${infoTip("Breakdown of total net worth across ETFs, Stocks, Crypto, and Cash.")}</h3></div>
          ${renderDonutChart(
            [
              { label: "ETFs", value: etfsVal, color: "#6366f1" },
              { label: "Stocks", value: stocksVal, color: "#10b981" },
              { label: "Crypto", value: cryptoVal, color: "#f59e0b" },
              { label: "Cash", value: cashVal, color: "#06b6d4" },
            ],
            isFiltered ? "Filtered" : "Total",
            fmtEur(netWorthVal),
            this._allocDonutIdx,
            (idx) => (this._allocDonutIdx = idx),
          )}
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(resolveLang(this.hass?.locale?.language), "wealth_by_inst")} ${infoTip("Total depot + cash balance per bank or broker after cross-source deduplication. Click a row to filter.")}</h3></div>
          ${byBroker.length
            ? byBroker.map(
                ([name, val]) => html`
                  <div class="row-item" style="cursor:pointer;" @click=${() => (this._globalBank = this._globalBank === name ? "" : name)}>
                    <span>${name} ${this._globalBank === name ? html`<span class="pill accent">Filtered</span>` : ""}</span>
                    <strong>${fmtEur(val, 2)}</strong>
                  </div>
                `,
              )
            : html`<div class="empty">No institution breakdown available yet.</div>`}
        </div>
      </div>

      ${this._renderSmartInsightsCard()}
      ${this._renderKennzahlen(investedVal, pnlVal, pnlPctVal, risk, p?.inflation_rate ?? 2.2, p?.yield_by_range)}
      ${this._renderPortfoliosAndKonten(p)}
      ${this._renderPlusOverviewCards(netWorthVal, p?.inflation_rate ?? 2.2)}
    `;
  }

  private _renderPlusOverviewCards(netWorthVal: number, inflationRate: number) {
    const plus = this._snap?.plus;
    const benchmarks = plus?.benchmarks ?? [];
    const goals = plus?.goals ?? [];
    const realEstate = plus?.real_estate ?? [];
    const m = Math.max(0, Number(this._simMonthly || 0));
    const r = Number(this._simReturn || 0) / 100 / 12;
    const yrs = Math.max(1, Math.min(50, Number(this._simYears || 15)));
    const months = yrs * 12;
    const projected = r > 0
      ? netWorthVal * Math.pow(1 + r, months) + m * ((Math.pow(1 + r, months) - 1) / r)
      : netWorthVal + m * months;
    const projectedReal = projected / Math.pow(1 + Math.max(0, inflationRate) / 100, yrs);

    return html`
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Portfolio vs. Benchmark Vergleich ${infoTip("Compares your portfolio TWROR against major market indices scaled to the same snapshot period.")}</h3></div>
          ${benchmarks.length
            ? benchmarks.map((b) => html`
                <div class="row-item">
                  <span><strong>${b.name}</strong><div class="sub">Period Benchmark: ${fmtPct(b.period_pct)}</div></span>
                  <strong class="${b.alpha_pct >= 0 ? "pos" : "neg"}">Alpha: ${fmtPct(b.alpha_pct)}</strong>
                </div>
              `)
            : html`<div class="empty">No benchmark comparison available yet.</div>`}
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">Dividenden- &amp; Zinskalender ${infoTip("Received dividends & interest from transactions plus projected annual interest.")}</h3></div>
          <div class="grid" style="margin-bottom:8px;">
            <div class="kpi"><div class="k">Erhaltene Dividenden</div><div class="v pos">${fmtEur(plus?.dividend_interest_calendar?.received_dividends_total, 2)}</div><div class="v-sub">Yield: ${Number(plus?.dividend_interest_calendar?.dividend_yield_pct || 0).toFixed(2)}%</div></div>
            <div class="kpi"><div class="k">Erhaltene Zinsen</div><div class="v pos">${fmtEur(plus?.dividend_interest_calendar?.received_interest_total, 2)}</div><div class="v-sub">Est./mo: ${fmtEur(plus?.dividend_interest_calendar?.expected_monthly_interest, 2)}</div></div>
          </div>
          ${renderDividendCalendarChart(
            plus?.dividend_interest_calendar?.dividends_by_month ?? {},
            plus?.dividend_interest_calendar?.interest_by_month ?? {},
          )}
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Finanzziele (${goals.length}) ${infoTip("Track custom wealth milestones against your current net worth.")}</h3></div>
          ${goals.length
            ? goals.map((g) => html`
                <div class="bar-row">
                  <div class="bar-head"><span><strong>${g.name}</strong></span><span>${fmtEur(g.current_amount)} / ${fmtEur(g.target_amount)} (${g.progress_pct}%) <button class="sm" title="Löschen" @click=${() => this._callAction({ type: "finance_hub/delete_goal", id: g.id }, "Ziel entfernt.")}>✕</button></span></div>
                  <div class="bar-track"><div class="bar-fill" style="width:${g.progress_pct}%"></div></div>
                </div>
              `)
            : html`<div class="empty">No financial goals set yet.</div>`}
          <div class="form-grid">
            <input placeholder="Ziel (z.B. 500k Depot)" .value=${this._goalName} @input=${(e: Event) => (this._goalName = (e.target as HTMLInputElement).value)} />
            <input type="number" placeholder="Zielbetrag €" .value=${this._goalTarget} @input=${(e: Event) => (this._goalTarget = (e.target as HTMLInputElement).value)} />
            <button class="primary" ?disabled=${this._busy || !this._goalName || !this._goalTarget}
              @click=${async () => {
                const id = this._goalName.toLowerCase().replace(/[^a-z0-9]+/g, "_");
                if (await this._callAction({ type: "finance_hub/set_goal", id, name: this._goalName, target_amount: Number(this._goalTarget) }, "Finanzziel gespeichert.")) {
                  this._goalName = ""; this._goalTarget = "";
                }
              }}>Ziel speichern</button>
          </div>
        </div>
        <div class="card">
          <div class="card-head">
            <h3 class="card-title">${tr(this._lang(), "wealth_sim")} ${infoTip("Compound growth projection starting from your current net worth, including inflation-adjusted purchasing power.")}</h3>
            ${!this._simMonthlyEdited && this._simAutoMonths > 0
              ? html`<span class="pill accent">${tr(this._lang(), "avg_savings_hint")} (${this._simAutoMonths}M)</span>`
              : nothing}
          </div>
          <div class="form-grid" style="margin-top:0;margin-bottom:10px;">
            <input type="number" placeholder="Sparrate €/Mo" .value=${this._simMonthly}
              @input=${(e: Event) => { this._simMonthlyEdited = true; this._simMonthly = (e.target as HTMLInputElement).value; }} />
            <input type="number" step="0.5" placeholder="Rendite % p.a." .value=${this._simReturn} @input=${(e: Event) => (this._simReturn = (e.target as HTMLInputElement).value)} />
            <input type="number" placeholder="Jahre" .value=${this._simYears} @input=${(e: Event) => (this._simYears = (e.target as HTMLInputElement).value)} />
          </div>
          <div class="kpi">
            <div class="k">Prognose in ${yrs} Jahren (Nominal)</div>
            <div class="v pos">${fmtEur(projected)}</div>
            <div class="v-sub">Real (kaufkraftbereinigt): ${fmtEur(projectedReal)}</div>
          </div>
        </div>
      </div>

      ${realEstate.length ? html`
        <div class="card">
          <div class="card-head"><h3 class="card-title">Immobilien (${realEstate.length}) ${infoTip("Real estate valuation, equity, and gain/loss per property.")}</h3></div>
          ${realEstate.map((re) => html`
            <div class="row-item">
              <span><strong>${re.name}</strong><div class="sub">Kaufpreis: ${fmtEur(re.purchase_price)} · Kredit: ${fmtEur(re.mortgage)} · Eigenkapital: ${fmtEur(re.equity)}</div></span>
              <div class="num"><strong>${fmtEur(re.current_value)}</strong><div class="sub ${re.pnl >= 0 ? "pos" : "neg"}">${fmtEur(re.pnl)} (${fmtPct(re.pnl_pct)})</div></div>
            </div>
          `)}
        </div>
      ` : ""}
    `;
  }

  private _renderKennzahlen(
    invested: number,
    kursgewinnEur: number,
    kursgewinnPct: number,
    risk: Record<string, any> | undefined,
    inflationRate: number,
    yieldByRange?: Record<string, { dividends_eur: number; interest_eur: number; realized_gains_eur: number; taxes_fees_eur: number }>,
  ) {
    const y = yieldByRange?.[this._kpiRange] ?? { dividends_eur: 0, interest_eur: 0, realized_gains_eur: 0, taxes_fees_eur: 0 };
    const realizedPct = invested > 0 ? (y.realized_gains_eur / invested) * 100 : 0;
    const gesamtertrag = kursgewinnEur + y.realized_gains_eur + y.dividends_eur + y.interest_eur + y.taxes_fees_eur;
    const twror = risk?.twror_pct != null ? Number(risk.twror_pct) : null;
    const izf = risk?.izf_pct != null ? Number(risk.izf_pct) : null;
    const realReturn = twror != null ? twror - inflationRate : null;

    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Kennzahlen ${infoTip("Automatically computed portfolio performance, yield, tax, and real return metrics.")}</h3>
          <div class="pills">
            ${(["1D", "7D", "30D", "90D", "YTD", "1Y", "MAX"] as const).map(
              (r) => {
                const availDays = this._availableHistoryDays();
                const isAvail = this._isRangeAvailable(r, availDays);
                return html`<button class="sm ${this._kpiRange === r ? "active" : ""}" ?disabled=${!isAvail} style=${!isAvail ? "opacity:0.38;cursor:not-allowed;" : ""} @click=${() => { if (isAvail) this._kpiRange = r; }}>${r}</button>`;
              },
            )}
          </div>
        </div>
        <div class="grid">
          <div class="kpi"><div class="k">Investiertes Kapital ${infoTip("Cost basis of active positions.")}</div><div class="v">${fmtEur(invested, 2)}</div></div>
          <div class="kpi"><div class="k">Kursgewinn ${infoTip("Unrealized price gain/loss of active holdings.")}</div><div class="v ${kursgewinnEur >= 0 ? "pos" : "neg"}">${fmtPct(kursgewinnPct)}</div><div class="v-sub">${fmtEur(kursgewinnEur, 2)}</div></div>
          <div class="kpi"><div class="k">Realisierte Gewinne ${infoTip("Net realized gains from sell/redemption settlements in selected timeframe.")}</div><div class="v ${y.realized_gains_eur >= 0 ? "pos" : "neg"}">${fmtEur(y.realized_gains_eur, 2)}</div><div class="v-sub">${fmtPct(realizedPct)}</div></div>
          <div class="kpi"><div class="k">Dividenden ${infoTip("Dividend & distribution payouts in selected timeframe.")}</div><div class="v pos">${fmtEur(y.dividends_eur, 2)}</div></div>
          <div class="kpi"><div class="k">Zinsen ${infoTip("Credit interest payouts in selected timeframe.")}</div><div class="v pos">${fmtEur(y.interest_eur, 2)}</div></div>
          <div class="kpi"><div class="k">Steuern &amp; Gebühren ${infoTip("Recorded capital gains taxes and order/depot fees.")}</div><div class="v">${fmtEur(y.taxes_fees_eur, 2)}</div></div>
          <div class="kpi"><div class="k">Gesamtertrag ${infoTip("Sum of price gain, realized gains, dividends, interest, and taxes/fees.")}</div><div class="v ${gesamtertrag >= 0 ? "pos" : "neg"}">${fmtEur(gesamtertrag, 2)}</div></div>
          <div class="kpi"><div class="k">TWROR / IZF ${infoTip("Time-Weighted Rate of Return (TWROR) and Money-Weighted Return (IZF).")}</div><div class="v">${twror != null ? fmtPct(twror) : "—"}</div><div class="v-sub">IZF: ${izf != null ? fmtPct(izf) : "—"}</div></div>
          <div class="kpi"><div class="k">Inflation / Realrendite ${infoTip("Annual ECB DE HICP inflation rate and real return (TWROR minus Inflation).")}</div><div class="v">${Number(inflationRate).toFixed(2)}%</div><div class="v-sub">Realrendite: ${realReturn != null ? fmtPct(realReturn) : "—"}</div></div>
        </div>
      </div>
    `;
  }

  private _renderPortfoliosAndKonten(p: CopilotSnapshot["portfolio"] | undefined) {
    const depots = (p?.depots_list ?? []).filter((d) => this._matchesBank(d.broker || d.name));
    const konten = (p?.konten_list ?? []).filter((k) => this._matchesBank(k.broker || k.name));
    const depSum = depots.reduce((a, x) => a + Number(x.balance || 0), 0);
    const konSum = konten.reduce((a, x) => a + Number(x.balance || 0), 0);
    return html`
      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <h3 class="card-title">Depots &amp; Verrechnungskonten ${infoTip("Securities depots and linked clearing/Extra-Konten.")}</h3>
            <strong>${fmtEur(depSum, 2)}</strong>
          </div>
          ${depots.length
            ? depots.map((d) => html`
                <div class="row-item" style="cursor:pointer;" @click=${() => { if (d.broker) this._globalBank = this._globalBank === d.broker ? "" : d.broker; }}>
                  <span><strong>${d.name}</strong> ${d.broker ? html`<span class="pill">${d.broker}</span>` : ""}</span>
                  <strong>${fmtEur(d.balance, 2)}</strong>
                </div>
              `)
            : html`<div class="empty">No depots available.</div>`}
        </div>
        <div class="card">
          <div class="card-head">
            <h3 class="card-title">Konten ${infoTip("Checking accounts, cash wallets, and supplemental accounts.")}</h3>
            <strong>${fmtEur(konSum, 2)}</strong>
          </div>
          ${konten.length
            ? konten.map((k) => html`
                <div class="row-item" style="cursor:pointer;" @click=${() => { if (k.broker) this._globalBank = this._globalBank === k.broker ? "" : k.broker; }}>
                  <span><strong>${k.name}</strong> ${k.broker ? html`<span class="pill">${k.broker}</span>` : ""}</span>
                  <strong>${fmtEur(k.balance, 2)}</strong>
                </div>
              `)
            : html`<div class="empty">No cash accounts available.</div>`}
        </div>
      </div>
    `;
  }

  private _renderPortfolio() {
    const p = this._snap?.portfolio;
    const xray = this._snap?.xray;
    const positions = p?.all_positions ?? [];
    const totalDepot = Number(p?.total_depot || 0) || positions.reduce((a, x) => a + Number(x.market_value ?? x.value ?? 0), 0);
    const brokers = [...new Set(positions.map((x) => x.broker).filter(Boolean))] as string[];

    const q = this._posSearch.toLowerCase();
    const filtered = positions
      .filter((x) => {
        if (!this._matchesBank(x.broker)) return false;
        if (this._globalClass && this._globalClass !== "cash" && !this._matchesClass(x.asset_class)) return false;
        if (q && !`${x.name || ""} ${x.isin || ""} ${x.ticker || ""}`.toLowerCase().includes(q)) return false;
        return true;
      })
      .sort((a, b) => {
        const dir = this._sortAsc ? 1 : -1;
        if (this._sortKey === "name") return dir * String(a.name || "").localeCompare(String(b.name || ""));
        if (this._sortKey === "pnl") return dir * (Number(a.profit_loss || 0) - Number(b.profit_loss || 0));
        if (this._sortKey === "pnl_pct") return dir * (Number(a.profit_loss_percent ?? a.gain_pct ?? 0) - Number(b.profit_loss_percent ?? b.gain_pct ?? 0));
        return dir * (Number(a.market_value ?? a.value ?? 0) - Number(b.market_value ?? b.value ?? 0));
      });

    const toggleSort = (k: SortKey) => {
      if (this._sortKey === k) this._sortAsc = !this._sortAsc;
      else { this._sortKey = k; this._sortAsc = false; }
    };

    const lang = this._lang();
    const xrayScope = (this._globalBank && xray?.by_depot?.[this._globalBank]) || xray?.by_depot?.all || xray;
    const dimItems = (): Array<{ label: string; pct: number; value?: number }> => {
      if (this._xrayDim === "top_holdings") {
        return (xrayScope?.top_holdings ?? xray?.top_holdings ?? []).map((h) => ({ label: h.name, pct: Number(h.weight_pct || 0), value: h.value }));
      }
      const raw = (xrayScope?.[this._xrayDim] as XRayDimensionItem[] | undefined) ?? (xray?.[this._xrayDim] as XRayDimensionItem[] | undefined) ?? [];
      return raw.map((d) => ({ label: d.label, pct: Number(d.pct || 0), value: d.value }));
    };

    const moverMetric = (m: PositionItem) =>
      this._moversRange === "1D"
        ? { pct: Number(m.daily_pnl_percent ?? 0), eur: Number(m.daily_pnl ?? 0) }
        : { pct: Number(m.profit_loss_percent ?? m.gain_pct ?? 0), eur: Number(m.profit_loss ?? 0) };
    const sortedMovers = [...filtered].sort((a, b) => moverMetric(b).pct - moverMetric(a).pct);
    const topMovers = sortedMovers.slice(0, 5);
    const flopMovers = [...sortedMovers].reverse().slice(0, 5);

    const renderMovers = (items: PositionItem[]) =>
      items.length
        ? items.map((m) => {
            const mv = moverMetric(m);
            const val = Number(m.market_value ?? m.value ?? 0);
            return html`
              <div class="row-item clickable-row" @click=${() => this._openSecurityDetail(m)}>
                <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                  ${this._renderLogo(m.name || m.isin, m.logo_url)}
                  <span style="min-width:0;">
                    <strong>${m.name || m.isin}</strong> ${m.broker ? html`<span class="pill">${m.broker}</span>` : ""}
                    <div class="sub">${fmtEur(val, 2)}</div>
                  </span>
                </span>
                <strong class="${mv.pct >= 0 ? "pos" : "neg"}">${fmtPct(mv.pct)} (${fmtEur(mv.eur, 2)})</strong>
              </div>
            `;
          })
        : html`<div class="empty">${tr(lang, "no_pos_data")}</div>`;

    const weightedTer = xrayScope?.weighted_ter ?? xray?.weighted_ter;
    return html`
      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${tr(lang, "xray_title")}</h3>
            <span class="sub">
              ${weightedTer != null ? `${tr(lang, "weighted_ter")}: ${Number(weightedTer).toFixed(2)}% p.a.` : "JustETF & Informer X-Ray"}
            </span>
          </div>
          <div class="pills">
            ${(
              [
                ["regions", tr(lang, "regions")],
                ["countries", tr(lang, "countries")],
                ["sectors", tr(lang, "sectors")],
                ["currencies", tr(lang, "currencies")],
                ["top_holdings", tr(lang, "top_10_holdings")],
              ] as [XRayDim, string][]
            ).map(([k, lbl]) => html`<button class="sm ${this._xrayDim === k ? "active" : ""}" @click=${() => (this._xrayDim = k)}>${lbl}</button>`)}
          </div>
        </div>
        ${renderHorizontalBars(dimItems(), "var(--accent)", (label) => {
          const raw = (xrayScope?.[this._xrayDim] ?? xray?.[this._xrayDim] ?? []) as XRayDimensionItem[];
          const found = raw.find((item) => String(item.label) === label);
          const posItems = (found?.positions && found.positions.length)
            ? found.positions
            : (this._snap?.portfolio?.all_positions ?? []).slice(0, 10).map((pos) => ({
                name: pos.name,
                isin: pos.isin,
                value: Number(pos.market_value ?? pos.value ?? 0),
              }));
          this._xrayDrilldown = { title: `${label} (${this._xrayDim})`, items: posItems };
        })}
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${tr(lang, "positions_twror")} ${infoTip("Total depot value and Time-Weighted Rate of Return (TWROR) over stored depot snapshots.")}</h3>
            <span class="sub">Total: <strong>${fmtEur(totalDepot, 2)}</strong></span>
          </div>
        </div>
        ${renderTwrorChart(this._snap?.snapshots ?? [], this._twrorHoverIdx, (idx) => (this._twrorHoverIdx = idx))}
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "top_flop")} ${infoTip("Top and flop performers across your filtered positions.")}</h3>
          <div class="pills">
            <button class="sm ${this._moversRange === "1D" ? "active" : ""}" @click=${() => (this._moversRange = "1D")}>1 Tag</button>
            <button class="sm ${this._moversRange === "MAX" ? "active" : ""}" @click=${() => (this._moversRange = "MAX")}>Gesamt</button>
          </div>
        </div>
        <div class="grid-2" style="margin-bottom:0;">
          <div><h4 class="card-title" style="margin-bottom:6px;">Top 5</h4>${renderMovers(topMovers)}</div>
          <div><h4 class="card-title" style="margin-bottom:6px;">Flop 5</h4>${renderMovers(flopMovers)}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "all_positions")} (${filtered.length})</h3>
          <div class="filters">
            <input type="search" placeholder=${tr(lang, "search_pos")} .value=${this._posSearch}
              @input=${(e: Event) => (this._posSearch = (e.target as HTMLInputElement).value)} />
          </div>
        </div>
        <div class="table-wrap ha-desktop-only">
          <table>
            <thead>
              <tr>
                <th @click=${() => toggleSort("name")}>${tr(lang, "security")}</th>
                <th>${tr(lang, "broker")}</th>
                <th>${tr(lang, "asset_class")}</th>
                <th class="num">${tr(lang, "qty")}</th>
                <th class="num" @click=${() => toggleSort("value")}>${tr(lang, "value")}</th>
                <th class="num">${tr(lang, "weight")}</th>
                <th class="num" @click=${() => toggleSort("pnl")}>PnL €</th>
                <th class="num" @click=${() => toggleSort("pnl_pct")}>PnL %</th>
              </tr>
            </thead>
            <tbody>
              ${filtered.map((pos) => {
                const val = Number(pos.market_value ?? pos.value ?? 0);
                const weight = totalDepot > 0 ? (val / totalDepot) * 100 : 0;
                const pnl = Number(pos.profit_loss || 0);
                const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
                return html`
                  <tr class="clickable-row" @click=${() => this._openSecurityDetail(pos)}>
                    <td>
                      <div style="display:flex;align-items:center;gap:8px;">
                        ${this._renderLogo(pos.name || pos.isin, pos.logo_url)}
                        <div><strong>${pos.name || pos.isin || "—"}</strong><div class="sub">${pos.isin || pos.ticker || ""}</div></div>
                      </div>
                    </td>
                    <td><span class="pill">${pos.broker || "—"}</span></td>
                    <td>${String(pos.asset_class || "—").toUpperCase()}</td>
                    <td class="num">${pos.quantity != null ? Number(pos.quantity).toFixed(2) : "—"}</td>
                    <td class="num"><strong>${fmtEur(val, 2)}</strong></td>
                    <td class="num">${weight.toFixed(1)}%</td>
                    <td class="num ${pnl >= 0 ? "pos" : "neg"}">${fmtEur(pnl, 2)}</td>
                    <td class="num ${pnlPct >= 0 ? "pos" : "neg"}">${fmtPct(pnlPct)}</td>
                  </tr>
                `;
              })}
            </tbody>
          </table>
        </div>
        <div class="ha-mobile-only">
          ${filtered.map((pos) => {
            const val = Number(pos.market_value ?? pos.value ?? 0);
            const pnl = Number(pos.profit_loss || 0);
            const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
            return html`
              <div class="ha-mobile-row clickable-row" @click=${() => this._openSecurityDetail(pos)}>
                <div style="display:flex;align-items:center;gap:8px;min-width:0">
                  ${this._renderLogo(pos.name || pos.isin, pos.logo_url)}
                  <div style="min-width:0">
                    <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${pos.name || pos.isin || "—"}</div>
                    <div class="sub">${pos.broker || "—"} · ${String(pos.asset_class || "—").toUpperCase()}</div>
                  </div>
                </div>
                <div class="num">
                  <strong>${fmtEur(val, 2)}</strong>
                  <div class="${pnl >= 0 ? "pos" : "neg"}" style="font-size:0.76rem">${fmtEur(pnl, 2)} (${fmtPct(pnlPct)})</div>
                </div>
              </div>
            `;
          })}
        </div>
      </div>

      ${this._renderBookingsCard()}
      ${this._renderBreakdownCard()}
      ${this._renderInformerCard()}
    `;
  }

  private _exportBreakdownCsv(rows: NonNullable<NonNullable<CopilotSnapshot["plus"]>["breakdown"]>) {
    const header = "Position,Direct EUR,Indirect EUR,Total EUR,Weight %,Sources";
    const lines = rows.map((r) =>
      [
        `"${r.name.replace(/"/g, '""')}"`,
        r.direct_value.toFixed(2),
        r.indirect_value.toFixed(2),
        r.total_value.toFixed(2),
        r.weight_pct.toFixed(2),
        `"${r.sources.map((s) => `${s.via}: ${s.value.toFixed(2)}`).join("; ").replace(/"/g, '""')}"`,
      ].join(","),
    );
    const blob = new Blob([[header, ...lines].join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "portfolio-breakdown.csv";
    a.click();
    URL.revokeObjectURL(a.href);
  }

  private _renderBreakdownCard() {
    const plus = this._snap?.plus;
    const rows = plus?.breakdown ?? [];
    const tags = plus?.position_tags ?? {};
    const tagGroups: Record<string, number> = {};
    for (const pos of this._snap?.portfolio?.all_positions ?? []) {
      const id = pos.isin || pos.id || pos.name || "";
      const tag = tags[id];
      if (tag) tagGroups[tag] = (tagGroups[tag] || 0) + Number(pos.market_value ?? pos.value ?? 0);
    }
    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Portfolio Breakdown &amp; Gruppierungen ${infoTip("Decomposes ETFs into underlying constituent stocks, cumulates direct + indirect exposure, and supports CSV export & custom tags.")}</h3>
          <div class="filters">
            <label style="font-size:0.82rem;display:flex;align-items:center;gap:6px;">
              <input type="checkbox" .checked=${this._breakdownEnabled} @change=${(e: Event) => (this._breakdownEnabled = (e.target as HTMLInputElement).checked)} />
              Breakdown aktivieren
            </label>
            ${rows.length ? html`<button class="sm" @click=${() => this._exportBreakdownCsv(rows)}>CSV Export (${rows.length})</button>` : ""}
          </div>
        </div>
        ${this._breakdownEnabled
          ? (rows.length
              ? rows.slice(0, 100).map((r) => html`
                  <div class="row-item">
                    <span>
                      <strong>${r.name}</strong>
                      <div class="sub">
                        Direct: ${fmtEur(r.direct_value, 2)} · ETF: ${fmtEur(r.indirect_value, 2)}
                        ${r.sources.length ? ` · via ${r.sources.slice(0, 3).map((s) => `${s.via} (${fmtEur(s.value)})`).join(", ")}` : ""}
                      </div>
                    </span>
                    <div class="num"><strong>${fmtEur(r.total_value, 2)}</strong><div class="sub">${r.weight_pct.toFixed(2)}%</div></div>
                  </div>
                `)
              : html`<div class="empty">Enable X-Ray or resolve ETFs to populate constituent holdings.</div>`)
          : html`<div class="empty">Toggle "Breakdown aktivieren" to inspect cumulative direct + ETF look-through exposure (Top 100 + CSV Export).</div>`}
        <hr style="border:none;border-top:1px solid var(--border);margin:12px 0;" />
        <div class="k" style="margin-bottom:6px;">Eigene Gruppierungen (Tags)</div>
        ${Object.entries(tagGroups).map(([t, val]) => html`<div class="row-item"><span><span class="pill accent">${t}</span></span><strong>${fmtEur(val, 2)}</strong></div>`)}
        <div class="form-grid">
          <input placeholder="ISIN / Position ID" .value=${this._tagId} @input=${(e: Event) => (this._tagId = (e.target as HTMLInputElement).value)} />
          <input placeholder="Tag (z.B. Rente, Core, Zocken)" .value=${this._tagVal} @input=${(e: Event) => (this._tagVal = (e.target as HTMLInputElement).value)} />
          <button ?disabled=${this._busy || !this._tagId}
            @click=${async () => {
              if (await this._callAction({ type: "finance_hub/set_position_tag", identifier: this._tagId, tag: this._tagVal }, "Tag gespeichert.")) {
                this._tagId = ""; this._tagVal = "";
              }
            }}>Tag setzen</button>
        </div>
      </div>
    `;
  }

  private _renderInformerCard() {
    const d = this._informerDetail;
    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(resolveLang(this.hass?.locale?.language), "informer_title")} ${infoTip("Resolve any ISIN, security URL, ETF, stock, crypto, or bank/depot query for live metadata.")}</h3>
          <div class="filters">
            <input type="search" placeholder="ISIN, Name oder Wertpapier-URL..." .value=${this._informerQuery}
              @input=${(e: Event) => (this._informerQuery = (e.target as HTMLInputElement).value)}
              @keydown=${(e: KeyboardEvent) => { if (e.key === "Enter") this._lookupInformer(this._informerQuery); }} />
            <button class="primary sm" ?disabled=${this._informerBusy || !this._informerQuery.trim()}
              @click=${() => this._lookupInformer(this._informerQuery)}>${this._informerBusy ? "Lädt..." : "Auflösen"}</button>
          </div>
        </div>
        ${d ? html`
          <div style="margin-bottom:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong>${d.name}</strong>
              ${d.url ? html`<a href=${d.url} target="_blank" rel="noopener noreferrer" class="pill accent">Details ↗</a>` : ""}
            </div>
            <div class="sub" style="margin-top:4px;">
              ${d.isin ? `ISIN: ${d.isin}` : ""} ${d.wkn ? `· WKN: ${d.wkn}` : ""} ${d.ter != null ? `· TER: ${Number(d.ter).toFixed(2)}%` : ""}
              ${d.replication ? `· ${d.replication}` : ""} ${d.distribution ? `· ${d.distribution}` : ""}
              ${d.fund_volume ? `· Volumen: ${fmtEur(Number(d.fund_volume) / 1e6, 1)} Mio.` : ""}
            </div>
            ${Array.isArray(d.top_holdings) && d.top_holdings.length ? html`
              <div style="margin-top:8px;">
                <div class="k" style="margin-bottom:4px;">Top Holdings</div>
                ${d.top_holdings.slice(0, 5).map((h: any) => html`
                  <div class="row-item"><span>${h.name}</span><strong>${h.weight_pct ? `${Number(h.weight_pct).toFixed(2)}%` : "—"}</strong></div>
                `)}
              </div>
            ` : ""}
          </div>
        ` : ""}
        ${!d && this._informerResults.length ? html`
          ${this._informerResults.map((r) => html`
            <div class="row-item">
              <span><strong>${r.name}</strong> <span class="pill">${r.asset_type || "info"}</span></span>
              <a href=${r.search_url || r.url} target="_blank" rel="noopener noreferrer" class="pill accent">Öffnen ↗</a>
            </div>
          `)}
        ` : (!d ? html`<div class="empty">Enter an ISIN (e.g. IE00BGV5VN51), URL, or click 🔍 on any position above.</div>` : "")}
      </div>
    `;
  }

  private _renderBookingsCard() {
    const b = this._snap?.analytics?.bookings;
    const q = this._bookingSearch.toLowerCase();
    const items = (b?.items ?? []).filter(
      (x) => !q || `${x.name} ${x.purpose} ${x.kind}`.toLowerCase().includes(q),
    );
    return html`
      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">Buchungen ${infoTip("Securities buys, sells, and dividend payouts extracted from transaction history.")}</h3>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
              <span class="pill">${b?.buys_count ?? 0} Käufe</span>
              <span class="pill">${b?.sells_count ?? 0} Verkäufe</span>
              <span class="pill pos">${b?.dividends_count ?? 0} Dividenden</span>
            </div>
          </div>
          <input type="search" placeholder="Suchen..." .value=${this._bookingSearch}
            @input=${(e: Event) => (this._bookingSearch = (e.target as HTMLInputElement).value)} />
        </div>
        ${items.length
          ? items.slice(0, 40).map((item) => html`
              <div class="row-item">
                <span><strong>${item.name}</strong> <span class="pill">${item.kind}</span><div class="sub">${fmtDate(item.date, this.hass?.locale?.language || "de-DE")} · ${item.purpose}</div></span>
                <strong class="${item.amount >= 0 ? "pos" : "neg"}">${fmtEur(item.amount, 2)}</strong>
              </div>
            `)
          : html`<div class="empty">No securities bookings found yet.</div>`}
      </div>
    `;
  }

  private _renderCashHub() {
    const p = this._snap?.portfolio;
    const lang = this._lang();
    const cashAccs = (p?.cash_accounts ?? []).filter((a) => this._matchesBank(a.broker || a.name));
    const realYield = Number(p?.real_cash_yield_percent ?? 0);
    return html`
      <div class="grid">
        <div class="kpi"><div class="k">Girokonto</div><div class="v">${fmtEur(p?.girokonto_total, 2)}</div></div>
        <div class="kpi"><div class="k">Tagesgeld</div><div class="v">${fmtEur(p?.tagesgeld_total, 2)}</div></div>
        <div class="kpi"><div class="k">Festgeld</div><div class="v">${fmtEur(p?.festgeld_total, 2)}</div></div>
        <div class="kpi"><div class="k">Verrechnungskonto</div><div class="v">${fmtEur(p?.verrechnungskonto_total, 2)}</div></div>
      </div>

      <div class="grid">
        <div class="kpi">
          <div class="k">${tr(lang, "proj_annual_int")}</div>
          <div class="v pos">${fmtEur(p?.expected_annual_interest, 2)}</div>
          <div class="v-sub">${fmtEur(p?.expected_monthly_interest, 2)} ${tr(lang, "per_month")}</div>
        </div>
        <div class="kpi">
          <div class="k">${tr(lang, "weighted_cash_yield")}</div>
          <div class="v">${Number(p?.weighted_cash_interest_rate || 0).toFixed(2)}%</div>
          <div class="v-sub">ECB Leitzins: ${Number(p?.ecb_deposit_rate || 0).toFixed(2)}%${(p as any)?.bundesbank_tagesgeld_rate != null ? ` · DE Ø: ${Number((p as any).bundesbank_tagesgeld_rate).toFixed(2)}%` : ""}</div>
        </div>
        <div class="kpi">
          <div class="k">${tr(lang, "real_yield_inf")}</div>
          <div class="v ${realYield >= 0 ? "pos" : "neg"}">${fmtPct(realYield)}</div>
          <div class="v-sub">Inflation: ${Number(p?.inflation_rate || 0).toFixed(2)}% (${this._snap?.inflation_source || "ECB"})</div>
        </div>
      </div>

      ${this._renderMacroBenchmarksCard()}

      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "liquid_accounts")}</h3></div>
        ${cashAccs.length
          ? cashAccs.map((a) => {
              const rateKey = String((a as any).iban || a.name || "");
              const isEditing = this._editingRateKey === rateKey && rateKey !== "";
              return html`
                <div class="row-item">
                  <span>
                    <strong>${a.name}</strong>
                    ${a.broker ? html`<span class="pill clickable-row" @click=${() => { this._globalBank = this._globalBank === a.broker ? "" : (a.broker || ""); }}>${a.broker}</span>` : ""}
                    ${a.interest_rate != null ? html`<span class="pill accent">${Number(a.interest_rate).toFixed(2)}% p.a.</span>` : ""}
                    <button class="sm" title=${tr(lang, "edit_rate")} @click=${() => {
                      this._editingRateKey = isEditing ? "" : rateKey;
                      this._editingRateVal = a.interest_rate != null ? String(a.interest_rate) : "0";
                    }}>✎</button>
                  </span>
                  <div style="display:flex;align-items:center;gap:6px;">
                    ${isEditing
                      ? html`
                          <input type="number" step="0.05" style="width:76px;" .value=${this._editingRateVal}
                            @input=${(e: Event) => (this._editingRateVal = (e.target as HTMLInputElement).value)} />
                          <button class="primary sm" ?disabled=${this._busy} @click=${async () => {
                            const val = this._editingRateVal.trim() === "" ? null : Number(this._editingRateVal);
                            if (await this._callAction({ type: "finance_hub/set_account_interest_rate", account_key: rateKey, interest_rate: val }, "Zinssatz gespeichert.")) {
                              this._editingRateKey = "";
                            }
                          }}>✓</button>
                        `
                      : nothing}
                    <strong>${fmtEur(a.balance, 2)}</strong>
                  </div>
                </div>
              `;
            })
          : html`<div class="empty">${tr(lang, "no_liquid")}</div>`}
      </div>
    `;
  }

  private _renderCashflow() {
    const a = this._snap?.analytics;
    const income = Number(a?.income_30d ?? a?.monthly_income ?? 0);
    const expenses = Number(a?.expenses_30d ?? a?.monthly_expenses ?? 0);
    const net = Number(a?.net_cashflow_30d ?? income - expenses);
    const savingsRate = Number(a?.savings_rate_30d ?? a?.savings_rate_pct ?? 0);
    const byCat = a?.by_category ?? a?.categories ?? {};
    const totalCat = Object.values(byCat).reduce((acc, v) => acc + Math.abs(Number(v || 0)), 0) || 1;
    const catBars = Object.entries(byCat)
      .map(([label, v]) => ({ label, value: Math.abs(Number(v || 0)), pct: (Math.abs(Number(v || 0)) / totalCat) * 100 }))
      .sort((x, y) => (y.value ?? 0) - (x.value ?? 0));

    const buckets = a?.budget_buckets ?? a?.budgets ?? {};
    const subs = a?.subscriptions ?? [];
    const rules = this._snap?.category_rules ?? [];

    const q = this._txSearch.toLowerCase();
    const allTxs = this._snap?.transactions ?? [];
    const paymentMethods = Array.from(
      new Set(allTxs.map((t) => String((t as any).payment_method || "").trim()).filter(Boolean))
    ).sort();
    const txs = allTxs.filter((t) => {
      if (!this._showInternal && t.is_internal) return false;
      const src = String((t as any).source || "").toLowerCase();
      const acc = String((t as any).account_id || "").toLowerCase();
      const pay = String((t as any).payment_method || "").trim();
      if (this._txSourceFilter === "bank" && (src.startsWith("manual") || src === "moneymanager")) return false;
      if (this._txSourceFilter === "manual" && !src.startsWith("manual") && src !== "moneymanager") return false;
      if (this._txSourceFilter === "cash" && !acc.includes("bargeld") && !acc.includes("cash") && !acc.includes("kreditkarte") && !["bargeld", "kreditkarte", "gpay"].includes(pay.toLowerCase())) return false;
      if (this._txPayFilter !== "all" && pay !== this._txPayFilter) return false;
      const hay = `${t.applicant_name || t.applicant || ""} ${t.purpose || ""} ${t.category || ""} ${pay}`.toLowerCase();
      if (this._globalBank && !hay.includes(this._globalBank.toLowerCase()) && !this._matchesBank(t.id)) {
        // Keep matching account/merchant transactions when bank filter is set
        const accMatches = (this._snap?.accounts ?? []).some((a) => this._matchesBank(a.bank));
        if (!accMatches) return false;
      }
      return !q || hay.includes(q);
    });

    return html`
      <div class="grid">
        <div class="kpi"><div class="k">Income (30d) ${infoTip("External inflows over the last 30 days (excluding internal transfers between own accounts).")}</div><div class="v pos">${fmtEur(income, 2)}</div></div>
        <div class="kpi"><div class="k">Expenses (30d) ${infoTip("External outflows over the last 30 days (excluding internal transfers & securities settlements).")}</div><div class="v neg">${fmtEur(expenses, 2)}</div></div>
        <div class="kpi"><div class="k">Net Cashflow ${infoTip("Income (30d) minus Expenses (30d).")}</div><div class="v ${net >= 0 ? "pos" : "neg"}">${fmtEur(net, 2)}</div></div>
        <div class="kpi"><div class="k">Savings Rate ${infoTip("(Income - Expenses) / Income over the last 30 days. 0.0% when expenses exceed income or no income was recorded in the 30d window.")}</div><div class="v">${savingsRate.toFixed(1)}%</div></div>
        <div class="kpi"><div class="k">Verfügbares Einkommen ${infoTip("Remaining monthly budget until end of month and daily allowance.")}</div><div class="v ${(this._snap?.plus?.available_income?.available_to_month_end ?? 0) >= 0 ? "pos" : "neg"}">${fmtEur(this._snap?.plus?.available_income?.available_to_month_end, 2)}</div><div class="v-sub">${fmtEur(this._snap?.plus?.available_income?.daily_budget, 2)}/Tag (${this._snap?.plus?.available_income?.days_remaining ?? 0}d)</div></div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <h3 class="card-title">${tr(this._lang(), "cat_stats")} (${this._statsScope === "annually" ? this._statsYear : this._statsScope === "ytd" ? "YTD" : this._ledgerMonth}) ${infoTip("Income vs Expenses category donut and ranked breakdown by year, YTD, or month.")}</h3>
            <div class="pills">
              <button class="sm ${this._statsMode === "expense" ? "active" : ""}" @click=${() => (this._statsMode = "expense")}>${tr(this._lang(), "expenses")}</button>
              <button class="sm ${this._statsMode === "income" ? "active" : ""}" @click=${() => (this._statsMode = "income")}>${tr(this._lang(), "income")}</button>
              <button class="sm ${this._statsScope === "annually" ? "active" : ""}" @click=${() => (this._statsScope = "annually")}>${tr(this._lang(), "year")}</button>
              <button class="sm ${this._statsScope === "ytd" ? "active" : ""}" @click=${() => (this._statsScope = "ytd")}>${tr(this._lang(), "ytd")}</button>
              <button class="sm ${this._statsScope === "monthly" ? "active" : ""}" @click=${() => (this._statsScope = "monthly")}>${tr(this._lang(), "month")}</button>
            </div>
          </div>
          ${this._renderCategoryStatsDonut(txs)}
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(this._lang(), "budgets_subs_title")}</h3></div>
          ${Object.entries(buckets).length
            ? Object.entries(buckets).map(([cat, b]) => {
                const pct = b.limit > 0 ? Math.min(100, (b.spent / b.limit) * 100) : 0;
                return html`
                  <div class="bar-row">
                    <div class="bar-head"><span><strong>${cat}</strong></span><span>${fmtEur(b.spent)} / ${fmtEur(b.limit)}</span></div>
                    <div class="bar-track"><div class="bar-fill ${b.spent > b.limit ? "over" : ""}" style="width:${pct.toFixed(1)}%"></div></div>
                  </div>
                `;
              })
            : html`<div class="empty">${tr(this._lang(), "no_budgets")}</div>`}
          <div class="form-grid">
            <input placeholder="Category (e.g. Groceries)" .value=${this._budgetCat} @input=${(e: Event) => (this._budgetCat = (e.target as HTMLInputElement).value)} />
            <input type="number" placeholder="Limit EUR" .value=${this._budgetLimit} @input=${(e: Event) => (this._budgetLimit = (e.target as HTMLInputElement).value)} />
            <button class="primary" ?disabled=${this._busy || !this._budgetCat || !this._budgetLimit}
              @click=${async () => {
                if (await this._callAction({ type: "finance_hub/set_budget", category: this._budgetCat, monthly_limit: Number(this._budgetLimit) }, "Budget saved.")) {
                  this._budgetCat = ""; this._budgetLimit = "";
                }
              }}>${tr(this._lang(), "save_budget")}</button>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
          ${(() => {
            const nowMs = Date.now();
            const isActiveSub = (s: any) => {
              const last = String(s.last_date || "").slice(0, 10);
              if (!last) return true;
              const ageDays = (nowMs - Date.parse(last)) / 86400000;
              const maxDays = s.cadence === "yearly" ? 385 : s.cadence === "semiannual" ? 200 : s.cadence === "quarterly" ? 110 : 48;
              return ageDays <= maxDays;
            };
            const activeSubs = subs.filter(isActiveSub);
            const olderSubs = subs.filter((s: any) => !isActiveSub(s));
            const renderSubRow = (s: any) => html`
              <div class="row-item clickable-row" @click=${() => { this._txSearch = String(s.name || s.merchant || ""); }}>
                <span>${s.name || s.merchant} <span class="pill">${s.cadence || "monthly"}</span> ${s.category ? html`<span class="pill">${s.category}</span>` : ""} ${s.amortized_monthly ? html`<span class="pill accent">1/12 mo</span>` : ""} ${s.price_alert === "price_hike" ? html`<span class="pill neg">Preisanstieg +${Number(s.price_change_pct || 0).toFixed(1)}% (${fmtEur(s.previous_amount, 2)} → ${fmtEur(s.amount, 2)})</span>` : ""}</span>
                <strong>${fmtEur(s.monthly_cost ?? s.amount, 2)}/mo</strong>
              </div>
            `;
            return html`
              <h4 class="card-title" style="margin-bottom:8px;">${tr(this._lang(), "subs_active")} (${activeSubs.length}) ${infoTip("Currently active recurring debits with automatic Price Hike (Preisanstieg) detection. Click to filter ledger.")}</h4>
              ${activeSubs.length ? activeSubs.map(renderSubRow) : html`<div class="empty">${tr(this._lang(), "no_subs")}</div>`}
              ${olderSubs.length
                ? html`
                    <details style="margin-top:10px;">
                      <summary class="sub" style="cursor:pointer;font-weight:600;padding:4px 0;">${tr(this._lang(), "subs_older")} (${olderSubs.length})</summary>
                      <div style="margin-top:6px;">${olderSubs.map(renderSubRow)}</div>
                    </details>
                  `
                : nothing}
            `;
          })()}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${this._txEditId ? "Buchung bearbeiten" : "Neue Buchung"} ${infoTip("Create or edit permanent Expense, Income, or Transfer entries stored in Finance Hub.")}</h3>
          <div class="pills">
            ${this._txEditId ? html`<button class="sm" @click=${() => { this._txEditId = ""; this._txAmt = ""; this._txNote = ""; }}>Abbrechen</button>` : ""}
            <button class="sm ${this._txType === "expense" ? "active" : ""}" @click=${() => (this._txType = "expense")}>Ausgabe</button>
            <button class="sm ${this._txType === "income" ? "active" : ""}" @click=${() => (this._txType = "income")}>Einnahme</button>
            <button class="sm ${this._txType === "transfer" ? "active" : ""}" @click=${() => (this._txType = "transfer")}>Umbuchung</button>
          </div>
        </div>
        <div class="form-grid" style="margin-top:0;">
          <input type="date" .value=${this._txDate} @input=${(e: Event) => (this._txDate = (e.target as HTMLInputElement).value)} />
          <input type="number" step="0.01" placeholder="Betrag €" .value=${this._txAmt} @input=${(e: Event) => (this._txAmt = (e.target as HTMLInputElement).value)} />
          <input placeholder="Kategorie (z.B. Groceries)" .value=${this._txCat} @input=${(e: Event) => (this._txCat = (e.target as HTMLInputElement).value)} />
          <input placeholder="Konto (z.B. Bargeld)" .value=${this._txAcc} @input=${(e: Event) => (this._txAcc = (e.target as HTMLInputElement).value)} />
          <input list="fh-pay-methods" placeholder="Zahlungsmittel (z.B. PayPal, GPay, Bargeld)" .value=${this._txPaymentMethod} @input=${(e: Event) => (this._txPaymentMethod = (e.target as HTMLInputElement).value)} />
          <datalist id="fh-pay-methods">
            <option value="Bargeld"></option>
            <option value="Giro"></option>
            <option value="PayPal"></option>
            <option value="Kreditkarte"></option>
            <option value="GPay"></option>
            <option value="SEPA Lastschrift"></option>
            <option value="Bankkonto"></option>
          </datalist>
          <input placeholder="Notiz / Empfänger" .value=${this._txNote} @input=${(e: Event) => (this._txNote = (e.target as HTMLInputElement).value)} />
          <button class="primary" ?disabled=${this._busy || !this._txAmt}
            @click=${async () => {
              if (await this._callAction({
                type: "finance_hub/add_manual_transaction",
                id: this._txEditId,
                tx_type: this._txType,
                amount: Number(this._txAmt),
                date: this._txDate,
                category: this._txCat,
                account: this._txAcc,
                payment_method: this._txPaymentMethod || this._txAcc,
                note: this._txNote,
              }, this._txEditId ? "Buchung aktualisiert." : "Buchung gespeichert.")) {
                this._txEditId = ""; this._txAmt = ""; this._txNote = ""; this._txPaymentMethod = "";
              }
            }}>${this._txEditId ? "Aktualisieren" : "Speichern"}</button>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Daueraufträge / Recurring (${(a?.recurring_rules ?? []).length}) ${infoTip("Automatically generates due recurring transactions in Finance Hub.")}</h3></div>
          ${(a?.recurring_rules ?? []).map((r) => html`
            <div class="row-item">
              <span><strong>${r.name}</strong> <span class="pill">${r.cadence}</span><div class="sub">${r.category} · ${r.account}</div></span>
              <div style="display:flex;align-items:center;gap:6px;">
                <strong class="${r.tx_type === "income" ? "pos" : "neg"}">${fmtEur(r.amount, 2)}</strong>
                <button class="sm" title="Löschen" @click=${() => this._callAction({ type: "finance_hub/delete_recurring_rule", id: r.id }, "Dauerauftrag gelöscht.")}>✕</button>
              </div>
            </div>
          `)}
          <div class="form-grid">
            <input placeholder="Name (z.B. Miete)" .value=${this._recName} @input=${(e: Event) => (this._recName = (e.target as HTMLInputElement).value)} />
            <input type="number" step="0.01" placeholder="Betrag €" .value=${this._recAmt} @input=${(e: Event) => (this._recAmt = (e.target as HTMLInputElement).value)} />
            <select .value=${this._recCadence} @change=${(e: Event) => (this._recCadence = (e.target as HTMLSelectElement).value as any)}>
              <option value="monthly">Monatlich</option>
              <option value="quarterly">Quartalsweise</option>
              <option value="yearly">Jährlich</option>
              <option value="weekly">Wöchentlich</option>
            </select>
            <input type="date" .value=${this._recStart} @input=${(e: Event) => (this._recStart = (e.target as HTMLInputElement).value)} />
            <button ?disabled=${this._busy || !this._recName || !this._recAmt}
              @click=${() => {
                const id = this._recName.toLowerCase().replace(/[^a-z0-9]+/g, "_");
                this._callAction({ type: "finance_hub/set_recurring_rule", id, name: this._recName, tx_type: "expense", amount: Number(this._recAmt), cadence: this._recCadence, start_date: this._recStart, dry_run: true }, "Dry-Run geprüft.");
              }}>Dry-Run</button>
            <button class="primary" ?disabled=${this._busy || !this._recName || !this._recAmt}
              @click=${async () => {
                const id = this._recName.toLowerCase().replace(/[^a-z0-9]+/g, "_");
                if (await this._callAction({ type: "finance_hub/set_recurring_rule", id, name: this._recName, tx_type: "expense", amount: Number(this._recAmt), cadence: this._recCadence, start_date: this._recStart, dry_run: false }, "Dauerauftrag gespeichert.")) {
                  this._recName = ""; this._recAmt = "";
                }
              }}>Speichern</button>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">Mehrjahres-Statistik ${infoTip("Multi-year income, expenses, and savings rate across all imported MoneyManager & FinTS years.")}</h3></div>
          ${(a?.multi_year_summary ?? []).length
            ? (a?.multi_year_summary ?? []).map((y) => html`
                <div class="row-item">
                  <span><strong>${y.year}</strong> <span class="pill">${y.tx_count} Tx</span><div class="sub">Sparquote: ${y.savings_rate}%</div></span>
                  <div class="num"><span class="pos">+${fmtEur(y.income)}</span> / <span class="neg">-${fmtEur(y.expenses)}</span><div class="sub">Saldo: ${fmtEur(y.balance)}</div></div>
                </div>
              `)
            : html`<div class="empty">No multi-year history yet.</div>`}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Einnahmen &amp; Ausgaben ${infoTip("Monthly income vs expenses bar chart across available transaction & Finanzfluss history.")}</h3>
          <div style="display:flex;align-items:center;gap:8px;">
            <div class="pills">
              <button type="button" class="sm ${this._barRange === "12M" ? "active" : ""}" @click=${() => { this._barRange = "12M"; this._barMonthIdx = null; }}>12M</button>
              <button type="button" class="sm ${this._barRange === "ALL" ? "active" : ""}" @click=${() => { this._barRange = "ALL"; this._barMonthIdx = null; }}>Alle (${(a?.monthly_series ?? []).length}M)</button>
            </div>
            <span class="sub">Kontostand: <strong>${fmtEur(this._snap?.portfolio?.total_cash, 2)}</strong></span>
          </div>
        </div>
        ${renderIncomeExpenseBars(
          this._barRange === "12M" ? (a?.monthly_series ?? []).slice(-12) : (a?.monthly_series ?? []),
          this._barMonthIdx,
          (idx) => (this._barMonthIdx = idx),
        )}
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${tr(resolveLang(this.hass?.locale?.language), "tx_ledger")} (${txs.length}) ${infoTip("Combined FinTS & MoneyManager transactions with month switcher and daily Income/Expense subtotals.")}</h3>
            <span class="sub">${txs.filter((t) => t.id && !(this._snap?.reviewed_tx_ids ?? []).includes(t.id)).length} ungeprüfte Transaktionen</span>
          </div>
          <div class="filters">
            <button class="sm ${this._txSourceFilter === "all" ? "active" : ""}" @click=${() => (this._txSourceFilter = "all")}>Alle</button>
            <button class="sm ${this._txSourceFilter === "bank" ? "active" : ""}" @click=${() => (this._txSourceFilter = "bank")}>Bank / Broker</button>
            <button class="sm ${this._txSourceFilter === "manual" ? "active" : ""}" @click=${() => (this._txSourceFilter = "manual")}>Manuell</button>
            <button class="sm ${this._txSourceFilter === "cash" ? "active" : ""}" @click=${() => (this._txSourceFilter = "cash")}>Bargeld / Karte</button>
            <select class="sm" aria-label="Zahlungsmittel Filter" .value=${this._txPayFilter} @change=${(e: Event) => (this._txPayFilter = (e.target as HTMLSelectElement).value)}>
              <option value="all">Alle Zahlungsmittel</option>
              ${paymentMethods.map((pm) => html`<option value=${pm}>${pm}</option>`)}
            </select>
            <button class="sm" @click=${() => this._callAction({ type: "finance_hub/upsert_manual_account", account_id: "bargeld", name: "Bargeld", balance: 0, account_type: "cash" }, "Bargeld-Konto aktiviert.")}>💵 Bargeld tracken</button>
            <button class="sm" @click=${() => this._shiftLedgerMonth(-1)}>◀</button>
            <input type="month" .value=${this._ledgerMonth} @change=${(e: Event) => (this._ledgerMonth = (e.target as HTMLInputElement).value)} />
            <button class="sm" @click=${() => this._shiftLedgerMonth(1)}>▶</button>
            <button class="sm ${this._ledgerDailyView ? "active" : ""}" @click=${() => (this._ledgerDailyView = !this._ledgerDailyView)}>${this._ledgerDailyView ? "Tagesansicht" : "Tabelle"}</button>
            <input type="search" placeholder="Search counterparty, purpose..." .value=${this._txSearch}
              @input=${(e: Event) => (this._txSearch = (e.target as HTMLInputElement).value)} />
            <label style="font-size:0.82rem;display:flex;align-items:center;gap:6px;">
              <input type="checkbox" .checked=${this._showInternal} @change=${(e: Event) => (this._showInternal = (e.target as HTMLInputElement).checked)} />
              Show internal
            </label>
            <label style="font-size:0.82rem;display:flex;align-items:center;gap:6px;">
              <input type="checkbox" .checked=${this._onlyUnreviewed} @change=${(e: Event) => (this._onlyUnreviewed = (e.target as HTMLInputElement).checked)} />
              Nur ungeprüfte
            </label>
            <button class="sm" ?disabled=${this._busy}
              @click=${() => this._callAction({ type: "finance_hub/mark_tx_reviewed", mark_all: true }, "Alle als geprüft markiert.")}>
              ✔ Alle als geprüft markieren
            </button>
          </div>
        </div>
        ${this._ledgerDailyView ? this._renderDailyGroupedLedger(txs) : html`
        <div class="table-wrap ha-desktop-only">
          <table>
            <thead><tr><th>Date</th><th>Counterparty</th><th>Purpose</th><th>Category</th><th class="num">Amount</th><th></th></tr></thead>
            <tbody>
              ${txs.filter((t) => !this._onlyUnreviewed || !t.id || !(this._snap?.reviewed_tx_ids ?? []).includes(t.id)).slice(0, 100).map((t) => {
                const isRev = Boolean(t.id && (this._snap?.reviewed_tx_ids ?? []).includes(t.id));
                return html`
                <tr>
                  <td>${fmtDate(t.date, this.hass?.locale?.language || "de-DE")}</td>
                  <td>${(t as any).display_name || t.applicant_name || t.applicant || "—"} ${(t as any).enriched_from === "moneymanager" ? html`<span class="pill accent">MM+Bank</span>` : ""}</td>
                  <td class="sub">${String(t.purpose || "").slice(0, 80)}</td>
                  <td><span class="pill">${t.category || "Other"}</span> ${(t as any).payment_method ? html`<span class="pill">${(t as any).payment_method}</span>` : ""}</td>
                  <td class="num ${Number(t.amount || 0) >= 0 ? "pos" : "neg"}"><strong>${fmtEur(t.amount, 2)}</strong></td>
                  <td>${t.id && !isRev ? html`<button class="sm" title="Als geprüft markieren" @click=${() => this._callAction({ type: "finance_hub/mark_tx_reviewed", tx_ids: [t.id] }, "Geprüft.")}>✓</button>` : html`<span class="pill pos">✓</span>`} ${t.id ? html`<button class="sm" title="Bearbeiten" @click=${() => this._startEditTx(t)}>✎</button><button class="sm" title="Löschen" @click=${() => this._callAction({ type: "finance_hub/delete_manual_transaction", id: t.id }, "Buchung gelöscht.")}>✕</button>` : ""}</td>
                </tr>
              `;
              })}
            </tbody>
          </table>
        </div>
        <div class="ha-mobile-only">
          ${txs.slice(0, 50).map((t) => html`
            <div class="ha-mobile-row">
              <div style="min-width:0">
                <div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${(t as any).display_name || t.applicant_name || t.applicant || "—"} ${(t as any).enriched_from === "moneymanager" ? html`<span class="pill accent">MM+Bank</span>` : ""}</div>
                <div class="sub">${fmtDate(t.date, this.hass?.locale?.language || "de-DE")} · ${t.category || "Other"}${(t as any).payment_method ? ` · ${(t as any).payment_method}` : ""}</div>
              </div>
              <div class="num ${Number(t.amount || 0) >= 0 ? "pos" : "neg"}"><strong>${fmtEur(t.amount, 2)}</strong></div>
            </div>
          `)}
        </div>`}
        <div class="form-grid" style="margin-top:14px;">
          <input placeholder="Rule keyword (e.g. rewe)" .value=${this._rulePat} @input=${(e: Event) => (this._rulePat = (e.target as HTMLInputElement).value)} />
          <input placeholder="Category (e.g. Groceries)" .value=${this._ruleCat} @input=${(e: Event) => (this._ruleCat = (e.target as HTMLInputElement).value)} />
          <button ?disabled=${this._busy || !this._rulePat || !this._ruleCat}
            @click=${async () => {
              if (await this._callAction({ type: "finance_hub/set_category_rule", pattern: this._rulePat, category: this._ruleCat }, "Category rule added.")) {
                this._rulePat = ""; this._ruleCat = "";
              }
            }}>Add Rule (${rules.length} active)</button>
        </div>
      </div>
    `;
  }

  private _startEditTx(t: CopilotSnapshot["transactions"][number]) {
    const amt = Number(t.amount || 0);
    this._txEditId = t.id || "";
    this._txType = t.is_internal ? "transfer" : amt >= 0 ? "income" : "expense";
    this._txAmt = String(Math.abs(amt));
    this._txDate = String(t.date || "").slice(0, 10) || new Date().toISOString().slice(0, 10);
    this._txCat = t.category || "Other";
    this._txPaymentMethod = String((t as any).payment_method || "");
    this._txNote = t.applicant_name || t.applicant || "";
    this.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  private _shiftLedgerMonth(delta: number) {
    const [y, m] = this._ledgerMonth.split("-").map(Number);
    const dt = new Date(y, m - 1 + delta, 1);
    this._ledgerMonth = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    this._statsYear = String(dt.getFullYear());
  }

  private _stepMonth(delta: number) {
    const [yStr, mStr] = this._ledgerMonth.split("-");
    const d = new Date(Number(yStr) || new Date().getFullYear(), (Number(mStr) || 1) - 1 + delta, 1);
    this._ledgerMonth = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  }

  private _renderCategoryStatsDonut(txs: CopilotSnapshot["transactions"]) {
    const lang = this._lang();
    const curYear = new Date().getFullYear().toString();
    const todayIso = new Date().toISOString().slice(0, 10);
    const prefix = this._statsScope === "annually" ? this._statsYear : this._statsScope === "ytd" ? curYear : this._ledgerMonth;
    const map: Record<string, number> = {};
    let total = 0;
    for (const t of txs) {
      const d = String(t.date || "").slice(0, 10);
      if (t.is_internal || !d.startsWith(prefix)) continue;
      if (this._statsScope === "ytd" && d > todayIso) continue;
      const amt = Number(t.amount || 0);
      if (this._statsMode === "expense" && amt >= 0) continue;
      if (this._statsMode === "income" && amt <= 0) continue;
      const abs = Math.abs(amt);
      const cat = t.category || "Other";
      map[cat] = (map[cat] || 0) + abs;
      total += abs;
    }
    const palette = ["#ef4444", "#f97316", "#eab308", "#22c55e", "#06b6d4", "#6366f1", "#a855f7", "#64748b"];
    const entries = Object.entries(map).sort((a, b) => b[1] - a[1]);
    const top7 = entries.slice(0, 7);
    const restSum = entries.slice(7).reduce((acc, [, v]) => acc + v, 0);
    const donutEntries = restSum > 0 ? [...top7, [tr(lang, "other"), restSum] as [string, number]] : top7;
    const segs = donutEntries.map(([label, value], idx) => ({ label, value, color: palette[idx % palette.length] }));
    return html`
      ${this._statsScope !== "ytd"
        ? html`
            <div style="display:flex;gap:8px;align-items:center;margin-bottom:8px;">
              <button class="sm" @click=${() => { if (this._statsScope === "monthly") this._stepMonth(-1); else this._statsYear = String(Number(this._statsYear) - 1); }}>◀</button>
              <strong>${prefix}</strong>
              <button class="sm" @click=${() => { if (this._statsScope === "monthly") this._stepMonth(1); else this._statsYear = String(Number(this._statsYear) + 1); }}>▶</button>
            </div>
          `
        : html`<div class="sub" style="margin-bottom:8px;">${curYear}-01-01 – ${todayIso}</div>`}
      ${renderDonutChart(segs, this._statsMode === "expense" ? tr(lang, "expenses") : tr(lang, "income"), fmtEur(total), this._catDonutIdx, (idx) => (this._catDonutIdx = idx))}
      ${entries.length
        ? html`
            <div style="margin-top:10px;max-height:220px;overflow-y:auto;">
              ${entries.map(([cat, val], idx) => {
                const pct = total > 0 ? (val / total) * 100 : 0;
                return html`
                  <div class="row-item clickable-row" @click=${() => { this._txSearch = cat; }}>
                    <span><span class="pill" style="border-left:3px solid ${palette[Math.min(idx, palette.length - 1)]};">${pct.toFixed(1)}%</span> <strong>${cat}</strong></span>
                    <strong>${fmtEur(val, 2)}</strong>
                  </div>
                `;
              })}
            </div>
          `
        : nothing}
    `;
  }

  private _renderDailyGroupedLedger(txs: CopilotSnapshot["transactions"]) {
    const filtered = txs.filter((t) => {
      if (!String(t.date || "").startsWith(this._ledgerMonth)) return false;
      if (this._onlyUnreviewed && t.id && (this._snap?.reviewed_tx_ids ?? []).includes(t.id)) return false;
      return true;
    });
    const byDay: Record<string, typeof filtered> = {};
    let mInc = 0;
    let mExp = 0;
    for (const t of filtered) {
      const d = String(t.date || "").slice(0, 10);
      (byDay[d] = byDay[d] || []).push(t);
      const amt = Number(t.amount || 0);
      if (amt >= 0) mInc += amt;
      else mExp += Math.abs(amt);
    }
    const days = Object.keys(byDay).sort((a, b) => b.localeCompare(a));
    return html`
      <div class="grid" style="margin-bottom:10px;">
        <div class="kpi"><div class="k">Einnahmen (${this._ledgerMonth})</div><div class="v pos">${fmtEur(mInc, 2)}</div></div>
        <div class="kpi"><div class="k">Ausgaben (${this._ledgerMonth})</div><div class="v neg">${fmtEur(mExp, 2)}</div></div>
        <div class="kpi"><div class="k">Saldo</div><div class="v ${mInc - mExp >= 0 ? "pos" : "neg"}">${fmtEur(mInc - mExp, 2)}</div></div>
      </div>
      ${days.length
        ? days.map((d) => {
            const items = byDay[d];
            const dInc = items.filter((x) => Number(x.amount || 0) >= 0).reduce((a, x) => a + Number(x.amount || 0), 0);
            const dExp = items.filter((x) => Number(x.amount || 0) < 0).reduce((a, x) => a + Math.abs(Number(x.amount || 0)), 0);
            return html`
              <div style="margin-bottom:10px;border:1px solid var(--border);border-radius:10px;padding:8px 12px;">
                <div style="display:flex;justify-content:space-between;font-size:0.82rem;margin-bottom:6px;">
                  <strong>${fmtDate(d, this.hass?.locale?.language || "de-DE")}</strong>
                  <span><span class="pos">+${fmtEur(dInc, 2)}</span> · <span class="neg">-${fmtEur(dExp, 2)}</span></span>
                </div>
                ${items.map((t) => {
                  const isRev = Boolean(t.id && (this._snap?.reviewed_tx_ids ?? []).includes(t.id));
                  return html`
                    <div class="row-item">
                      <span><span class="pill">${t.category || "Other"}</span> ${(t as any).payment_method ? html`<span class="pill">${(t as any).payment_method}</span>` : ""} <strong>${(t as any).display_name || t.applicant_name || t.applicant || "—"}</strong> ${(t as any).enriched_from === "moneymanager" ? html`<span class="pill accent">MM+Bank</span>` : ""}<div class="sub">${String(t.purpose || "").slice(0, 70)}</div></span>
                      <div style="display:flex;align-items:center;gap:6px;">
                        <strong class="${Number(t.amount || 0) >= 0 ? "pos" : "neg"}">${fmtEur(t.amount, 2)}</strong>
                        ${t.id && !isRev ? html`<button class="sm" title="Als geprüft markieren" @click=${() => this._callAction({ type: "finance_hub/mark_tx_reviewed", tx_ids: [t.id] }, "Geprüft.")}>✓</button>` : ""}
                        ${t.id ? html`<button class="sm" title="Bearbeiten" @click=${() => this._startEditTx(t)}>✎</button><button class="sm" title="Löschen" @click=${() => this._callAction({ type: "finance_hub/delete_manual_transaction", id: t.id }, "Buchung gelöscht.")}>✕</button>` : ""}
                      </div>
                    </div>
                  `;
                })}
              </div>
            `;
          })
        : html`<div class="empty">No transactions in ${this._ledgerMonth}.</div>`}
    `;
  }

  private _renderAccounts() {
    const conns = this._snap?.connections ?? [];
    const manual = this._snap?.manual_accounts ?? [];
    const trStatus = this._snap?.traderepublic;

    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(resolveLang(this.hass?.locale?.language), "connected_inst")} (${conns.length})</h3>
          <div class="filters">
            <a href="https://github.com/FaserF/ha-finance-hub/blob/main/SECURITY.md" target="_blank" rel="noopener noreferrer" class="pill accent">🛡️ Security &amp; Privacy ↗</a>
            <button class="sm" ?disabled=${this._busy} @click=${() => this._callAction({ type: "finance_hub/sync_now", full_sync: true }, "Full historical sync completed.")}>Full Historical Sync</button>
            <button class="primary sm" ?disabled=${this._busy} @click=${() => this._callAction({ type: "finance_hub/sync_now" }, "Hub recalculated.")}>Refresh Hub</button>
          </div>
        </div>
        ${conns.length
          ? conns.map((c) => html`
              <div class="row-item">
                <span><strong>${c.title}</strong> <span class="pill">${c.type}</span></span>
                <span class="pill ${c.online ? "pos" : "warn"}">${c.online ? "Online" : "Check / Syncing"}</span>
              </div>
            `)
          : html`<div class="empty">No bank or broker connections configured yet. Add one via Settings → Devices & Services → Finance & Banking Hub.</div>`}
      </div>

      ${this._renderLiveConfigSection()}

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">Manual & External Accounts (${manual.length})</h3></div>
          ${manual.map((m) => html`<div class="row-item"><span><strong>${m.name}</strong> <span class="pill">${m.type}</span></span><strong>${fmtEur(m.balance, 2)}</strong></div>`)}
          <div class="form-stack">
            <input placeholder="Account ID (e.g. revolut_eur)" .value=${this._maId} @input=${(e: Event) => (this._maId = (e.target as HTMLInputElement).value)} />
            <input placeholder="Display Name (e.g. Revolut)" .value=${this._maName} @input=${(e: Event) => (this._maName = (e.target as HTMLInputElement).value)} />
            <div class="form-grid" style="margin-top:0;">
              <input type="number" step="0.01" placeholder="Balance EUR" .value=${this._maBal} @input=${(e: Event) => (this._maBal = (e.target as HTMLInputElement).value)} />
              <select .value=${this._maType} @change=${(e: Event) => (this._maType = (e.target as HTMLSelectElement).value)}>
                <option value="girokonto">Girokonto</option>
                <option value="tagesgeld">Tagesgeld</option>
                <option value="festgeld">Festgeld</option>
                <option value="depot">Depot</option>
                <option value="cash">Cash</option>
                <option value="other">Other / Loan</option>
                <option value="real_estate">Real Estate (Immobilie)</option>
              </select>
            </div>
            <div class="form-grid" style="margin-top:0;">
              <input placeholder="Optional IBAN (for dedup)" .value=${this._maIban} @input=${(e: Event) => (this._maIban = (e.target as HTMLInputElement).value)} />
              <input placeholder="Interest % (or 'ecb')" .value=${this._maRate} @input=${(e: Event) => (this._maRate = (e.target as HTMLInputElement).value)} />
            </div>
            <button class="primary" ?disabled=${this._busy || !this._maId || !this._maName || !this._maBal}
              @click=${async () => {
                if (
                  await this._callAction(
                    {
                      type: "finance_hub/upsert_manual_account",
                      account_id: this._maId,
                      name: this._maName,
                      balance: Number(this._maBal),
                      account_type: this._maType,
                      iban: this._maIban,
                      interest_rate: this._maRate || null,
                    },
                    "Manual account saved.",
                  )
                ) {
                  this._maId = ""; this._maName = ""; this._maBal = ""; this._maIban = ""; this._maRate = "";
                }
              }}>Save Manual Account</button>
          </div>
        </div>

        <div class="card">
          <div class="card-head"><h3 class="card-title">Externer Kassenbuch-Import &amp; Export ${infoTip("Import historical cashbook years (with Dry-Run preview), optionally remove legacy source integration afterwards, or export TSV/API.")}</h3></div>
          <div class="filters" style="margin-bottom:10px;">
            <button class="sm" ?disabled=${this._busy} @click=${async () => {
              if (!this.hass) return;
              this._busy = true;
              try {
                const res = await this.hass.callWS<any>({ type: "finance_hub/import_from_moneymanager", dry_run: true });
                this._mmImportPrompt = { imported: res.imported, skipped: res.skipped_duplicates, years: res.years || [], dryRun: true, hasEntry: Boolean(res.has_mm_entry) };
              } catch (e) { this._error = e instanceof Error ? e.message : String(e); } finally { this._busy = false; }
            }}>Dry-Run Import</button>
            <button class="primary sm" ?disabled=${this._busy} @click=${async () => {
              if (!this.hass) return;
              this._busy = true;
              try {
                const res = await this.hass.callWS<any>({ type: "finance_hub/import_from_moneymanager", dry_run: false });
                this._mmImportPrompt = { imported: res.imported, skipped: res.skipped_duplicates, years: res.years || [], dryRun: false, hasEntry: Boolean(res.has_mm_entry) };
                await this._load();
              } catch (e) { this._error = e instanceof Error ? e.message : String(e); } finally { this._busy = false; }
            }}>Alle Daten importieren</button>
            <button class="sm" ?disabled=${this._busy} @click=${async () => {
              if (!this.hass) return;
              const res = await this.hass.callWS<any>({ type: "finance_hub/export_to_moneymanager", mode: "tsv", dry_run: false });
              const blob = new Blob([res.tsv || ""], { type: "text/tab-separated-values;charset=utf-8" });
              const a = document.createElement("a");
              a.href = URL.createObjectURL(blob);
              a.download = "kassenbuch-export.tsv";
              a.click();
              URL.revokeObjectURL(a.href);
              this._msg = `Exported ${res.count} transactions.`;
            }}>Kassenbuch-Export (TSV)</button>
            <button class="sm" ?disabled=${this._busy} @click=${() => this._callAction({ type: "finance_hub/export_to_moneymanager", mode: "push", dry_run: true }, "Push Dry-Run abgeschlossen.")}>Push Dry-Run</button>
          </div>
          ${this._mmImportPrompt ? html`
            <div class="banner ok">
              ${this._mmImportPrompt.dryRun ? "Dry-Run Vorschau:" : "Import abgeschlossen:"}
              <strong>${this._mmImportPrompt.imported}</strong> neue Transaktionen (${this._mmImportPrompt.skipped} Duplikate übersprungen, Jahre: ${this._mmImportPrompt.years.join(", ") || "—"}).
              ${!this._mmImportPrompt.dryRun && this._mmImportPrompt.hasEntry ? html`
                <div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                  <span>Alte Kassenbuch-Schnittstelle jetzt aus Home Assistant entfernen?</span>
                  <button class="primary sm" @click=${async () => { await this._callAction({ type: "finance_hub/remove_moneymanager_entry", dry_run: false }, "Schnittstelle entfernt."); this._mmImportPrompt = null; }}>Entfernen</button>
                  <button class="sm" @click=${() => (this._mmImportPrompt = null)}>Behalten</button>
                </div>
              ` : ""}
            </div>
          ` : ""}
          <hr style="border:none;border-top:1px solid var(--border);margin:12px 0;" />
          <h4 class="card-title" style="margin-bottom:8px;">CSV / JSON Transaction Backfill</h4>
          <div class="form-stack">
            <input placeholder="Account ID (e.g. ing_giro)" .value=${this._impAcc} @input=${(e: Event) => (this._impAcc = (e.target as HTMLInputElement).value)} />
            <select .value=${this._impSrc} @change=${(e: Event) => (this._impSrc = (e.target as HTMLSelectElement).value)}>
              <option value="ing_csv">ING Germany CSV</option>
              <option value="revolut_csv">Revolut CSV</option>
              <option value="generic_csv">Generic CSV</option>
              <option value="json">JSON</option>
            </select>
            <textarea rows="5" placeholder="Paste CSV or JSON transactions..." .value=${this._impContent}
              @input=${(e: Event) => (this._impContent = (e.target as HTMLTextAreaElement).value)}></textarea>
            <button class="primary" ?disabled=${this._busy || !this._impAcc || !this._impContent}
              @click=${async () => {
                if (
                  await this._callAction(
                    {
                      type: "finance_hub/import_transactions",
                      account_id: this._impAcc,
                      source_type: this._impSrc,
                      csv_content: this._impContent,
                    },
                    "Transactions imported & deduplicated.",
                  )
                ) {
                  this._impContent = "";
                }
              }}>Import Transactions</button>
          </div>
        </div>
      </div>

      ${trStatus
        ? html`
            <div class="card">
              <div class="card-head">
                <h3 class="card-title">Trade Republic Native Session (${trStatus.phone_number || "Connected"})</h3>
                <span class="pill ${trStatus.keep_alive_ok ? "pos" : "warn"}">Keep-Alive: ${trStatus.keep_alive_ok ? "OK" : "Idle"}</span>
              </div>
              <div class="sub" style="margin-bottom:10px;">
                Exemption used: ${fmtEur(trStatus.exemption_used)} / ${fmtEur(trStatus.exemption_total)} · Savings Plans: ${trStatus.savings_plans_count}
              </div>
              <div class="form-grid">
                <input placeholder="Phone (+49...)" .value=${this._trPhone} @input=${(e: Event) => (this._trPhone = (e.target as HTMLInputElement).value)} />
                <input type="password" placeholder="PIN" .value=${this._trPin} @input=${(e: Event) => (this._trPin = (e.target as HTMLInputElement).value)} />
                <button ?disabled=${this._busy || !this._trPhone || !this._trPin}
                  @click=${async () => {
                    if (!this.hass) return;
                    this._busy = true; this._error = "";
                    try {
                      const res = await this.hass.callWS<{ process_id: string; required_action: string }>({
                        type: "finance_hub/tr_login_init",
                        phone_number: this._trPhone,
                        pin: this._trPin,
                      });
                      this._trProcessId = res.process_id;
                      this._trAction = res.required_action;
                      this._msg = "Approve login in Trade Republic app, then click Confirm.";
                    } catch (err) {
                      this._error = err instanceof Error ? err.message : String(err);
                    } finally {
                      this._busy = false;
                    }
                  }}>Start App Push Login</button>
              </div>
              ${this._trProcessId
                ? html`
                    <div class="form-grid">
                      <input placeholder="2FA Code (blank for App Push)" .value=${this._trCode} @input=${(e: Event) => (this._trCode = (e.target as HTMLInputElement).value)} />
                      <button class="primary" ?disabled=${this._busy}
                        @click=${async () => {
                          if (
                            await this._callAction(
                              {
                                type: "finance_hub/tr_login_verify",
                                process_id: this._trProcessId,
                                code: this._trCode,
                                phone_number: this._trPhone,
                                pin: this._trPin,
                              },
                              "Trade Republic session updated.",
                            )
                          ) {
                            this._trProcessId = ""; this._trCode = ""; this._trPin = "";
                          }
                        }}>Confirm Login (${this._trAction})</button>
                    </div>
                  `
                : ""}
              <div class="form-grid">
                <input type="password" placeholder="Fallback tr_session cookie" .value=${this._trCookie} @input=${(e: Event) => (this._trCookie = (e.target as HTMLInputElement).value)} />
                <input type="password" placeholder="Optional tr_refresh cookie" .value=${this._trRefresh} @input=${(e: Event) => (this._trRefresh = (e.target as HTMLInputElement).value)} />
                <button ?disabled=${this._busy || !this._trCookie}
                  @click=${async () => {
                    if (
                      await this._callAction(
                        { type: "finance_hub/tr_set_cookie", session_token: this._trCookie, refresh_token: this._trRefresh },
                        "Trade Republic cookie saved.",
                      )
                    ) {
                      this._trCookie = ""; this._trRefresh = "";
                    }
                  }}>Save Cookie</button>
              </div>
            </div>
          `
        : ""}
    `;
  }

  private _renderFilterBar() {
    const banks = this._allBanks();
    const activeCount = (this._globalBank ? 1 : 0) + (this._globalClass ? 1 : 0);
    if (!this._filterOpen && activeCount === 0) return nothing;
    if (!this._filterOpen && activeCount > 0) {
      return html`
        <div class="filter-bar" style="padding:7px 12px;margin-bottom:10px">
          <div class="filter-group">
            ${this._globalBank ? html`<span class="pill accent">Bank: ${this._globalBank}</span>` : nothing}
            ${this._globalClass ? html`<span class="pill accent">Class: ${this._globalClass}</span>` : nothing}
          </div>
          <div class="filter-group">
            <button class="sm" @click=${() => (this._filterOpen = true)}>Edit</button>
            <button class="sm" @click=${() => this._resetFilters(false)}>Clear</button>
          </div>
        </div>
      `;
    }
    return html`
      <div class="filter-bar">
        <div class="filter-group">
          <span class="filter-label">Filter</span>
          <select aria-label="Filter by bank or broker" .value=${this._globalBank}
            @change=${(e: Event) => (this._globalBank = (e.target as HTMLSelectElement).value)}>
            <option value="">All Banks &amp; Brokers</option>
            ${banks.map((b) => html`<option value=${b}>${b}</option>`)}
          </select>
          <select aria-label="Filter by asset class" .value=${this._globalClass}
            @change=${(e: Event) => (this._globalClass = (e.target as HTMLSelectElement).value)}>
            <option value="">All Asset Classes</option>
            <option value="etf">ETFs</option>
            <option value="stock">Stocks</option>
            <option value="crypto">Crypto</option>
            <option value="cash">Cash</option>
            <option value="other">Other</option>
          </select>
          ${activeCount > 0
            ? html`<span class="pill accent">${activeCount} active</span>`
            : ""}
        </div>
        <div class="filter-group">
          <button class="sm" title="Save current Bank, Class, Range & Tab as permanent default"
            @click=${() => this._saveDefaults()}>
            ${this._hasSavedDefaults ? "★ Update Default" : "☆ Save Default"}
          </button>
          ${activeCount > 0 || this._hasSavedDefaults
            ? html`<button class="sm" @click=${() => this._resetFilters(activeCount === 0 && this._hasSavedDefaults)}>
                ${activeCount > 0 ? "Reset Filter" : "Clear Default"}
              </button>`
            : ""}
          <button class="sm" @click=${() => (this._filterOpen = false)}>Done</button>
        </div>
      </div>
    `;
  }

  private _renderMacroBenchmarksCard() {
    const m = this._snap?.macro;
    const v = m?.values ?? {};
    const rows: Array<[string, string, string]> = [
      ["ECB Deposit Rate (Leitzins)", v.ecb_deposit_rate != null ? `${v.ecb_deposit_rate.toFixed(2)}%` : "—", "ECB SDMX"],
      ["ECB Main Refinancing (MRR)", v.ecb_main_refinancing_rate != null ? `${v.ecb_main_refinancing_rate.toFixed(2)}%` : "—", "ECB SDMX"],
      ["EURIBOR 3M / 12M", v.euribor_3m != null ? `${v.euribor_3m.toFixed(2)}% / ${v.euribor_12m != null ? v.euribor_12m.toFixed(2) + "%" : "—"}` : "—", "ECB SDMX"],
      ["€STR Overnight", v.ester_rate != null ? `${v.ester_rate.toFixed(2)}%` : "—", "ECB SDMX"],
      ["DE Tagesgeld Ø (Households)", v.bundesbank_tagesgeld_rate != null ? `${v.bundesbank_tagesgeld_rate.toFixed(2)}%` : "—", "Deutsche Bundesbank"],
      ["DE Festgeld ≤1Y Ø", v.bundesbank_festgeld_1y_rate != null ? `${v.bundesbank_festgeld_1y_rate.toFixed(2)}%` : "—", "Deutsche Bundesbank"],
      ["Eurozone 10Y AAA Yield", v.ea_10y_aaa_yield != null ? `${v.ea_10y_aaa_yield.toFixed(2)}%` : "—", "ECB SDMX"],
      ["DE Inflation (VPI / HICP)", v.de_inflation_rate != null ? `${v.de_inflation_rate.toFixed(2)}%` : "—", m?.sources?.de_inflation_rate || "Eurostat / ECB"],
      ["Eurozone HICP / Core", v.eurostat_hicp_ea != null ? `${v.eurostat_hicp_ea.toFixed(2)}% / ${v.eurostat_hicp_core_ea != null ? v.eurostat_hicp_core_ea.toFixed(2) + "%" : "—"}` : "—", "Eurostat"],
      ["ECB FX (EUR/USD · EUR/CHF)", v.ecb_eur_usd != null ? `${v.ecb_eur_usd.toFixed(4)} · ${v.ecb_eur_chf != null ? v.ecb_eur_chf.toFixed(4) : "—"}` : "—", "ECB SDMX"],
    ];
    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Macro &amp; Interest Benchmarks ${infoTip("Official rates from ECB Data Portal, Deutsche Bundesbank, Eurostat, and optional Destatis GENESIS (default refresh: 7d).")}</h3>
          <button class="sm" ?disabled=${this._busy} @click=${() => this._callAction({ type: "finance_hub/refresh_macro" }, "Macro benchmarks refreshed.")}>Refresh Macro</button>
        </div>
        <div class="grid-2">
          ${rows.map(([label, val, src]) => html`
            <div class="row-item">
              <span><strong>${label}</strong> <span class="sub">(${src})</span></span>
              <strong>${val}</strong>
            </div>
          `)}
        </div>
      </div>
    `;
  }

  private async _saveEntryOptions(entryId: string, options: Record<string, unknown>, label: string) {
    const ok = await this._callAction(
      { type: "finance_hub/update_entry_options", entry_id: entryId, options },
      `${label} synced 1:1 with HA Config Flow.`,
    );
    if (ok) {
      this._hubMariaPw = "";
      this._hubDestatisTok = "";
    }
  }

  private _renderLiveConfigSection() {
    const optsState = this._allOptions;
    if (!optsState) return nothing;
    const hub = optsState.hub;
    const entries = optsState.entries ?? [];
    const hubOpts = hub?.options ?? {};
    const fintsChoices: Array<{ entry_id: string; title: string }> = hub?.available_fints_entries ?? [];
    const includedSet = new Set<string>(hubOpts.included_fints_entries ?? []);

    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">Live Settings &amp; MariaDB Storage (1:1 Config Flow Sync) ${infoTip("All changes sync live 1:1 with Home Assistant Config Flow options in both directions.")}</h3>
          <button class="sm" ?disabled=${this._busy} @click=${() => this._load()}>Sync from HA</button>
        </div>
        ${hub
          ? html`
              <div class="banner ok" style="margin-bottom:12px;">
                <strong>Storage Backend:</strong>
                ${hubOpts.mariadb_enabled
                  ? html`<span>MariaDB active (unlimited retention if <code>retention_days = 0</code>).</span>`
                  : (optsState as any).mariadb_detected?.detected
                    ? html`<span>Local SQLite DB active (Default) · <strong>MariaDB detected</strong> (<code>${(optsState as any).mariadb_detected.host}:${(optsState as any).mariadb_detected.port}</code> — recommended for large datasets &amp; many banks).</span>`
                    : html`<span>Local SQLite DB active (Default — <code>.storage/finance_hub.db</code>, all features &amp; retention settings supported).</span>`}
              </div>
              <div class="grid-2" style="margin-bottom:14px;">
                <div class="form-stack">
                  <label class="sub">Included Connections in Hub</label>
                  <div style="display:flex;flex-wrap:wrap;gap:8px;">
                    ${fintsChoices.map((fc) => html`
                      <label style="display:flex;align-items:center;gap:4px;font-size:12px;">
                        <input type="checkbox" .checked=${includedSet.has(fc.entry_id)}
                          @change=${(e: Event) => {
                            const checked = (e.target as HTMLInputElement).checked;
                            const next = new Set(includedSet);
                            if (checked) next.add(fc.entry_id);
                            else next.delete(fc.entry_id);
                            hubOpts.included_fints_entries = Array.from(next);
                          }} />
                        <span>${fc.title}</span>
                      </label>
                    `)}
                  </div>
                  ${hub.has_tr_entries ? html`
                    <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                      <input type="checkbox" .checked=${Boolean(hubOpts.discover_traderepublic)}
                        @change=${(e: Event) => (hubOpts.discover_traderepublic = (e.target as HTMLInputElement).checked)} />
                      <span>Auto-discover Trade Republic</span>
                    </label>
                  ` : nothing}
                  ${hub.has_t212_entries ? html`
                    <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                      <input type="checkbox" .checked=${Boolean(hubOpts.discover_trading212)}
                        @change=${(e: Event) => (hubOpts.discover_trading212 = (e.target as HTMLInputElement).checked)} />
                      <span>Auto-discover Trading 212</span>
                    </label>
                  ` : nothing}
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                    <input type="checkbox" .checked=${Boolean(hubOpts.include_paper_trading)}
                      @change=${(e: Event) => (hubOpts.include_paper_trading = (e.target as HTMLInputElement).checked)} />
                    <span>Include paper/demo trading accounts (e.g. Alpaca Paper)</span>
                  </label>
                  <div class="form-grid" style="margin-top:0;">
                    <select .value=${String(hubOpts.inflation_mode ?? "auto")}
                      @change=${(e: Event) => (hubOpts.inflation_mode = (e.target as HTMLSelectElement).value)}>
                      <option value="auto">Inflation: Auto (ECB DE HICP)</option>
                      <option value="manual">Inflation: Manual</option>
                    </select>
                    <input type="number" step="0.1" min="0" max="50" placeholder="Inflation %"
                      .value=${String(hubOpts.inflation_rate ?? 2.2)}
                      @input=${(e: Event) => (hubOpts.inflation_rate = Number((e.target as HTMLInputElement).value))} />
                  </div>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                    <input type="checkbox" .checked=${Boolean(hubOpts.enable_granular_entities)}
                      @change=${(e: Event) => (hubOpts.enable_granular_entities = (e.target as HTMLInputElement).checked)} />
                    <span>Create per-position entities (granular)</span>
                  </label>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                    <input type="checkbox" .checked=${Boolean(hubOpts.ff_backfill_enabled)}
                      @change=${(e: Event) => (hubOpts.ff_backfill_enabled = (e.target as HTMLInputElement).checked)} />
                    <span>42-month Finanzfluss cashflow backfill (opt-in, deduplicated)</span>
                  </label>
                  <label style="display:flex;align-items:center;gap:6px;font-size:12px;">
                    <input type="checkbox" .checked=${Boolean(hubOpts.amortize_annual_in_stats)}
                      @change=${(e: Event) => (hubOpts.amortize_annual_in_stats = (e.target as HTMLInputElement).checked)} />
                    <span>Amortize annual recurring payments monthly in statistics (1/12)</span>
                  </label>
                  <div class="form-grid" style="margin-top:6px;">
                    <select .value=${String(hubOpts.pwa_auth_mode ?? "ingress_only")}
                      aria-label="Standalone PWA login mode"
                      @change=${(e: Event) => (hubOpts.pwa_auth_mode = (e.target as HTMLSelectElement).value)}>
                      <option value="ingress_only">PWA Auth: Ingress / HA Session Only (Default)</option>
                      <option value="oidc">PWA Auth: Home Assistant OIDC Server SSO</option>
                      <option value="none">PWA Auth: None — No Login (Not Recommended)</option>
                    </select>
                    <input placeholder="Allowed OIDC groups (owner,admin)"
                      .value=${String(hubOpts.pwa_allowed_groups ?? "owner,admin")}
                      @input=${(e: Event) => (hubOpts.pwa_allowed_groups = (e.target as HTMLInputElement).value)} />
                  </div>
                </div>

                <div class="form-stack">
                  <label style="display:flex;align-items:center;gap:6px;font-weight:600;">
                    <input type="checkbox" .checked=${Boolean(hubOpts.mariadb_enabled)}
                      @change=${(e: Event) => (hubOpts.mariadb_enabled = (e.target as HTMLInputElement).checked)} />
                    <span>Enable MariaDB Persistence &amp; Cache Store</span>
                  </label>
                  <div class="form-grid" style="margin-top:0;">
                    <input placeholder="Host (core-mariadb)" .value=${String(hubOpts.mariadb_host ?? "core-mariadb")}
                      @input=${(e: Event) => (hubOpts.mariadb_host = (e.target as HTMLInputElement).value)} />
                    <input type="number" min="1" max="65535" placeholder="Port (3306)" .value=${String(hubOpts.mariadb_port ?? 3306)}
                      @input=${(e: Event) => (hubOpts.mariadb_port = Number((e.target as HTMLInputElement).value))} />
                  </div>
                  <div class="form-grid" style="margin-top:0;">
                    <input placeholder="Database (fints_wealth)" .value=${String(hubOpts.mariadb_database ?? "fints_wealth")}
                      @input=${(e: Event) => (hubOpts.mariadb_database = (e.target as HTMLInputElement).value)} />
                    <input placeholder="User (fints)" .value=${String(hubOpts.mariadb_user ?? "fints")}
                      @input=${(e: Event) => (hubOpts.mariadb_user = (e.target as HTMLInputElement).value)} />
                  </div>
                  <div class="form-grid" style="margin-top:0;">
                    <input type="password" placeholder=${hub.mariadb_password_set ? "Password (saved — leave blank to keep)" : "MariaDB Password"}
                      .value=${this._hubMariaPw}
                      @input=${(e: Event) => (this._hubMariaPw = (e.target as HTMLInputElement).value)} />
                    <input type="number" min="0" max="36500" placeholder="Retention days (0 = unlimited)"
                      .value=${String(hubOpts.retention_days ?? 0)}
                      @input=${(e: Event) => (hubOpts.retention_days = Number((e.target as HTMLInputElement).value))} />
                  </div>
                  <div class="form-grid" style="margin-top:0;">
                    <input type="number" min="1" max="30" placeholder="Macro refresh days (default 7)"
                      .value=${String(hubOpts.macro_scan_interval_days ?? 7)}
                      @input=${(e: Event) => (hubOpts.macro_scan_interval_days = Number((e.target as HTMLInputElement).value))} />
                    <input type="password" placeholder=${hub.destatis_token_set ? "Destatis token (saved — leave blank)" : "Destatis GENESIS token (optional)"}
                      .value=${this._hubDestatisTok}
                      @input=${(e: Event) => (this._hubDestatisTok = (e.target as HTMLInputElement).value)} />
                  </div>
                  <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                    <button class="sm" ?disabled=${this._busy} @click=${async () => {
                      if (!this.hass) return;
                      this._busy = true;
                      try {
                        const res = await this.hass.callWS<any>({
                          type: "finance_hub/test_mariadb",
                          host: hubOpts.mariadb_host,
                          port: Number(hubOpts.mariadb_port ?? 3306),
                          database: hubOpts.mariadb_database,
                          user: hubOpts.mariadb_user,
                          ...(this._hubMariaPw ? { password: this._hubMariaPw } : {}),
                        });
                        this._mariaTestMsg = res.ok
                          ? `MariaDB OK (${(res.tables ?? []).length} tables)`
                          : `MariaDB Error: ${res.error}`;
                      } catch (e) {
                        this._mariaTestMsg = `MariaDB Error: ${e instanceof Error ? e.message : String(e)}`;
                      } finally {
                        this._busy = false;
                      }
                    }}>Test MariaDB</button>
                    <button class="primary sm" ?disabled=${this._busy}
                      @click=${() => this._saveEntryOptions(hub.entry_id, {
                        ...hubOpts,
                        ...(this._hubMariaPw ? { REDACTED_SECRET_65676: this._hubMariaPw } : {}),
                        ...(this._hubDestatisTok ? { destatis_api_token: this._hubDestatisTok } : {}),
                      }, "Hub options")}>Save Hub Settings</button>
                  </div>
                  ${this._mariaTestMsg ? html`<div class="sub">${this._mariaTestMsg}</div>` : nothing}
                </div>
              </div>
            `
          : nothing}

        ${entries.length
          ? html`
              <hr style="border:none;border-top:1px solid var(--border);margin:10px 0;" />
              <h4 class="card-title" style="margin-bottom:8px;">Per-Connection Options (${entries.length})</h4>
              ${entries.map((ce) => {
                const isOpen = this._expandedEntryId === ce.entry_id;
                const co = ce.options ?? {};
                return html`
                  <div class="row-item" style="flex-direction:column;align-items:stretch;gap:8px;">
                    <div style="display:flex;justify-content:space-between;align-items:center;">
                      <span><strong>${ce.title}</strong> <span class="pill">${ce.connection_type}</span> <span class="sub">(${co.scan_interval}s)</span></span>
                      <button class="sm" @click=${() => (this._expandedEntryId = isOpen ? "" : ce.entry_id)}>${isOpen ? "Close" : "Configure"}</button>
                    </div>
                    ${isOpen
                      ? html`
                          <div class="form-grid" style="margin-top:0;">
                            <label class="sub">Scan interval (min ${ce.min_interval}s)
                              <input type="number" min=${ce.min_interval} .value=${String(co.scan_interval)}
                                @input=${(e: Event) => (co.scan_interval = Number((e.target as HTMLInputElement).value))} />
                            </label>
                            ${ce.connection_type === "fints" || ce.connection_type === "enable_banking"
                              ? html`
                                  <label class="sub">Transaction days (1-365)
                                    <input type="number" min="1" max="365" .value=${String(co.transaction_days)}
                                      @input=${(e: Event) => (co.transaction_days = Number((e.target as HTMLInputElement).value))} />
                                  </label>
                                `
                              : nothing}
                          </div>
                          ${ce.connection_type === "fints"
                            ? html`
                                <div class="form-grid" style="margin-top:0;">
                                  <input placeholder="FinTS Product ID" .value=${String(co.product_id ?? "")}
                                    @input=${(e: Event) => (co.product_id = (e.target as HTMLInputElement).value)} />
                                  <input placeholder="TAN Medium" .value=${String(co.tan_medium ?? "")}
                                    @input=${(e: Event) => (co.tan_medium = (e.target as HTMLInputElement).value)} />
                                </div>
                              `
                            : nothing}
                          <div style="display:flex;flex-wrap:wrap;gap:12px;font-size:12px;align-items:center;">
                            ${ce.connection_type === "fints" || ce.connection_type === "enable_banking"
                              ? html`
                                  <label style="display:flex;align-items:center;gap:4px;">
                                    <input type="checkbox" .checked=${Boolean(co.fetch_transactions)}
                                      @change=${(e: Event) => (co.fetch_transactions = (e.target as HTMLInputElement).checked)} />
                                    <span>Fetch transactions</span>
                                  </label>
                                `
                              : nothing}
                            <label style="display:flex;align-items:center;gap:4px;">
                              <input type="checkbox" .checked=${Boolean(co.keep_cached_on_unavailable)}
                                @change=${(e: Event) => (co.keep_cached_on_unavailable = (e.target as HTMLInputElement).checked)} />
                              <span>Keep cache when unavailable</span>
                            </label>
                            <label style="display:flex;align-items:center;gap:4px;">
                              <input type="checkbox" .checked=${Boolean(co.keep_cache_on_remove)}
                                @change=${(e: Event) => (co.keep_cache_on_remove = (e.target as HTMLInputElement).checked)} />
                              <span>Keep cache on remove</span>
                            </label>
                            <button class="primary sm" ?disabled=${this._busy}
                              @click=${() => this._saveEntryOptions(ce.entry_id, co, ce.title)}>Save</button>
                          </div>
                        `
                      : nothing}
                  </div>
                `;
              })}
            `
          : nothing}
      </div>
    `;
  }

  private _renderSmartInsightsCard() {
    const si = (this._snap?.plus as any)?.smart_insights;
    if (!si) return nothing;
    const lang = this._lang();
    const runwayCls = si.runway_status === "strong" ? "pos" : si.runway_status === "healthy" ? "accent" : "warn";
    return html`
      <div class="card">
        <div class="card-head">
          <h3 class="card-title">${tr(lang, "smart_insights")} ${infoTip("Automated calculations: Emergency Fund Runway, Portfolio Concentration (HHI), 4% SWR & FIRE progress, MTD Spend Pace, and Exemption Order tax shield.")}</h3>
        </div>
        <div class="grid">
          <div class="kpi">
            <div class="k">${tr(lang, "runway_label")} ${infoTip(tr(lang, "runway_tip"))}</div>
            <div class="v">${Number(si.emergency_runway_months || 0).toFixed(1)} mo</div>
            <div class="v-sub"><span class="pill ${runwayCls}">${si.runway_status}</span>${si.runway_target_gap > 0 ? ` · 6m gap: ${fmtEur(si.runway_target_gap)}` : " · 6m+ covered"}</div>
          </div>
          <div class="kpi">
            <div class="k">${tr(lang, "hhi_label")} ${infoTip(tr(lang, "hhi_tip"))}</div>
            <div class="v">${Number(si.effective_holdings || 0).toFixed(1)} eff.</div>
            <div class="v-sub">Top-1: ${Number(si.top_1_pct || 0).toFixed(1)}% · Top-3: ${Number(si.top_3_pct || 0).toFixed(1)}%${si.concentration_warning ? " ⚠" : ""}</div>
          </div>
          <div class="kpi">
            <div class="k">${tr(lang, "fire_label")} ${infoTip(tr(lang, "fire_tip"))}</div>
            <div class="v">${fmtEur(si.swr_4pct_monthly, 0)}/mo</div>
            <div class="v-sub">FI: ${Number(si.fire_progress_pct || 0).toFixed(1)}%${si.years_to_fi != null ? ` · ~${si.years_to_fi} yrs` : ""}</div>
          </div>
          <div class="kpi">
            <div class="k">${tr(lang, "pace_label")} ${infoTip(tr(lang, "pace_tip"))}</div>
            <div class="v">${fmtEur(si.mtd_projected_expenses, 0)}</div>
            <div class="v-sub ${Number(si.spend_pace_delta_pct || 0) <= 0 ? "pos" : "neg"}">${fmtPct(si.spend_pace_delta_pct)} vs Ø</div>
          </div>
          <div class="kpi">
            <div class="k">${tr(lang, "exemption_label")} ${infoTip(tr(lang, "exemption_tip"))}</div>
            <div class="v">${fmtEur(si.exemption_remaining, 0)} free</div>
            <div class="v-sub">Used: ${Number(si.exemption_utilization_pct || 0).toFixed(0)}% · Tax saved ~${fmtEur(si.estimated_tax_saved, 0)}</div>
          </div>
        </div>
      </div>
    `;
  }

  private async _triggerPwaShortcut() {
    if (this._installPrompt) {
      try {
        await this._installPrompt.prompt();
        this._installPrompt = null;
        return;
      } catch {
        // Fall through to shortcut modal
      }
    }
    this._pwaModalOpen = true;
  }

  private _renderBankingApp() {
    const lang = this._lang();
    const p = this._snap?.portfolio;
    const banks = this._allBanks();
    const cashAccs = (p?.cash_accounts ?? []).filter((a) => this._matchesBank(a.broker || a.name));
    const depots = (p?.depots_list ?? []).filter((d) => this._matchesBank(d.broker || d.name));
    const positions = (p?.all_positions ?? []).filter((pos) => this._matchesBank(pos.broker));
    const txs = (this._snap?.transactions ?? []).filter((t) => {
      if (this._bankingAcc) {
        const accKey = String(this._bankingAcc.iban || this._bankingAcc.name || "").toLowerCase();
        const txAcc = String((t as any).account_id || "").toLowerCase();
        const hay = `${t.applicant_name || ""} ${t.purpose || ""}`.toLowerCase();
        return (accKey && txAcc.includes(accKey)) || (this._bankingAcc.broker && hay.includes(String(this._bankingAcc.broker).toLowerCase()));
      }
      const hay = `${t.applicant_name || ""} ${t.purpose || ""} ${(t as any).account_id || ""}`.toLowerCase();
      return !this._globalBank || hay.includes(this._globalBank.toLowerCase());
    });

    if (this._bankingAcc) {
      const acc = this._bankingAcc;
      return html`
        <div class="card">
          <div class="card-head">
            <button class="sm" @click=${() => (this._bankingAcc = null)}>${tr(lang, "back_to_banking")}</button>
            <span class="pill accent">${acc.broker || acc.kind || "Account"}</span>
          </div>
          <div style="display:flex;align-items:center;gap:12px;margin:8px 0 14px;">
            ${this._renderLogo(acc.broker || acc.name)}
            <div>
              <div class="sub">${acc.iban || acc.account_category || ""}</div>
              <div style="font-size:1.7rem;font-weight:700;">${fmtEur(acc.balance, 2)}</div>
              ${acc.interest_rate != null ? html`<span class="pill accent">${Number(acc.interest_rate).toFixed(2)}% p.a.</span>` : nothing}
            </div>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(lang, "recent_transfers")} (${txs.length})</h3></div>
          ${txs.slice(0, 40).map((t) => html`
            <div class="row-item">
              <span>
                <strong>${(t as any).display_name || t.applicant_name || t.purpose || "—"}</strong>
                <div class="sub">${fmtDate(t.date, this.hass?.locale?.language || "de-DE")} · <span class="pill">${t.category || "Other"}</span></div>
              </span>
              <strong class="${Number(t.amount || 0) >= 0 ? "pos" : "neg"}">${fmtEur(t.amount, 2)}</strong>
            </div>
          `)}
          ${!txs.length ? html`<div class="empty">No transactions mapped to this account yet.</div>` : nothing}
        </div>
      `;
    }

    const totalCash = cashAccs.reduce((s, a) => s + Number(a.balance || 0), 0);
    const totalDepot = positions.reduce((s, x) => s + Number(x.market_value ?? x.value ?? 0), 0) || depots.reduce((s, d) => s + Number(d.balance || 0), 0);
    const totalAll = totalCash + totalDepot;

    return html`
      <div class="pills" style="margin-bottom:12px;overflow-x:auto;flex-wrap:nowrap;padding-bottom:4px;">
        <button class="sm ${!this._globalBank ? "active" : ""}" @click=${() => (this._globalBank = "")}>${tr(lang, "all_banks_short")}</button>
        ${banks.map((b) => html`
          <button class="sm ${this._globalBank === b ? "active" : ""}" @click=${() => (this._globalBank = this._globalBank === b ? "" : b)}>${b}</button>
        `)}
      </div>

      <div class="card" style="background:linear-gradient(135deg, color-mix(in srgb, var(--accent) 18%, var(--surface)), var(--surface));">
        <div class="sub">${this._globalBank || tr(lang, "all_banks_short")}</div>
        <div style="font-size:2rem;font-weight:800;letter-spacing:-0.02em;margin:4px 0 10px;">${fmtEur(totalAll, 2)}</div>
        <div style="display:flex;gap:16px;flex-wrap:wrap;margin-bottom:12px;">
          <div><span class="sub">${tr(lang, "liquid_cash")}:</span> <strong>${fmtEur(totalCash, 2)}</strong></div>
          <div><span class="sub">${tr(lang, "invested_depot")}:</span> <strong>${fmtEur(totalDepot, 2)}</strong></div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button class="primary sm" @click=${() => (this._tab = "cashflow")}>+ Buchung</button>
          <button class="sm" @click=${() => this._callAction({ type: "finance_hub/sync_now" }, "Sync triggered.")}>↻ Sync</button>
          <button class="sm" @click=${() => (this._tab = "cash")}>% Zinsen</button>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(lang, "accounts_pockets")} (${cashAccs.length + depots.length})</h3></div>
          ${cashAccs.map((a) => html`
            <div class="row-item clickable-row" @click=${() => (this._bankingAcc = a)}>
              <span style="display:flex;align-items:center;gap:8px;">
                ${this._renderLogo(a.broker || a.name)}
                <span>
                  <strong>${a.name}</strong>
                  <div class="sub">${a.broker || "Bank"} · ${(a as any).account_category || "girokonto"}${a.interest_rate ? ` · ${Number(a.interest_rate).toFixed(2)}% p.a.` : ""}</div>
                </span>
              </span>
              <strong>${fmtEur(a.balance, 2)} ›</strong>
            </div>
          `)}
          ${depots.map((d) => html`
            <div class="row-item clickable-row" @click=${() => (this._bankingAcc = d)}>
              <span style="display:flex;align-items:center;gap:8px;">
                ${this._renderLogo(d.broker || d.name)}
                <span><strong>${d.name}</strong><div class="sub">${d.broker || "Depot"} · Depot</div></span>
              </span>
              <strong>${fmtEur(d.balance, 2)} ›</strong>
            </div>
          `)}
        </div>

        <div class="card">
          <div class="card-head"><h3 class="card-title">${tr(lang, "holdings")} (${positions.length})</h3></div>
          ${positions.slice(0, 15).map((pos) => {
            const val = Number(pos.market_value ?? pos.value ?? 0);
            const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
            return html`
              <div class="row-item clickable-row" @click=${() => this._openSecurityDetail(pos)}>
                <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                  ${this._renderLogo(pos.name || pos.isin, pos.logo_url)}
                  <span style="min-width:0;">
                    <strong>${pos.name || pos.isin}</strong>
                    <div class="sub">${pos.broker || "—"} · ${pos.isin || ""}</div>
                  </span>
                </span>
                <div class="num">
                  <strong>${fmtEur(val, 2)}</strong>
                  <div class="${pnlPct >= 0 ? "pos" : "neg"}" style="font-size:0.75rem;">${fmtPct(pnlPct)}</div>
                </div>
              </div>
            `;
          })}
          ${!positions.length ? html`<div class="empty">${tr(lang, "no_pos_data")}</div>` : nothing}
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "recent_transfers")}</h3></div>
        ${txs.slice(0, 20).map((t) => html`
          <div class="row-item">
            <span>
              <strong>${(t as any).display_name || t.applicant_name || t.purpose || "—"}</strong>
              <div class="sub">${fmtDate(t.date, this.hass?.locale?.language || "de-DE")} · <span class="pill">${t.category || "Other"}</span></div>
            </span>
            <strong class="${Number(t.amount || 0) >= 0 ? "pos" : "neg"}">${fmtEur(t.amount, 2)}</strong>
          </div>
        `)}
      </div>
    `;
  }

  private _renderDetailModal() {
    const pos = this._detailPos;
    if (!pos) return nothing;
    const lang = this._lang();
    const val = Number(pos.market_value ?? pos.value ?? 0);
    const pnl = Number(pos.profit_loss || 0);
    const pnlPct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
    const isin = (pos.isin || "").toUpperCase();
    const bookings = (this._snap?.transactions ?? []).filter((t) => {
      const hay = `${t.purpose || ""} ${t.applicant_name || ""}`.toUpperCase();
      return (isin && hay.includes(isin)) || (pos.name && hay.includes(pos.name.toUpperCase().slice(0, 14)));
    }).slice(0, 8);
    const detail = this._informerDetail;
    const yah = this._yahooDetail;
    const pts = (yah?.chart_points ?? []) as Array<{ ts: number; close: number }>;
    const renderSparkline = () => {
      if (pts.length < 2) return nothing;
      const minP = Math.min(...pts.map((x) => x.close));
      const maxP = Math.max(...pts.map((x) => x.close));
      const span = maxP - minP || 1;
      const w = 560;
      const h = 110;
      const d = pts
        .map((pt, i) => {
          const x = (i / (pts.length - 1)) * w;
          const y = h - 8 - ((pt.close - minP) / span) * (h - 16);
          return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(" ");
      const up = pts[pts.length - 1].close >= pts[0].close;
      return svg`
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:110px;display:block;margin:6px 0;">
          <path d="${d}" fill="none" stroke="${up ? "var(--pos)" : "var(--neg)"}" stroke-width="2.2" />
        </svg>
      `;
    };

    return html`
      <div class="pwa-modal-backdrop" @click=${() => (this._detailPos = null)}>
        <div class="detail-modal" @click=${(e: Event) => e.stopPropagation()}>
          <div class="card-head">
            <div style="display:flex;align-items:center;gap:10px;min-width:0;">
              ${this._renderLogo(pos.name || pos.isin, pos.logo_url)}
              <div style="min-width:0;">
                <h3 class="card-title" style="margin:0;">${pos.name || pos.isin || tr(lang, "detail_title")}</h3>
                <div class="sub">${pos.isin || pos.ticker || "—"} · ${pos.broker || "—"} · ${String(pos.asset_class || "").toUpperCase()}</div>
              </div>
            </div>
            <button class="sm" @click=${() => (this._detailPos = null)}>✕</button>
          </div>

          <div class="grid" style="margin-bottom:12px;">
            <div class="kpi"><div class="k">${tr(lang, "value")}</div><div class="v">${fmtEur(val, 2)}</div><div class="v-sub">${pos.quantity != null ? `${Number(pos.quantity).toFixed(4)} ${tr(lang, "qty")}` : ""}</div></div>
            <div class="kpi"><div class="k">PnL</div><div class="v ${pnl >= 0 ? "pos" : "neg"}">${fmtEur(pnl, 2)}</div><div class="v-sub">${fmtPct(pnlPct)}</div></div>
            ${yah?.price != null ? html`<div class="kpi"><div class="k">Live (${yah.symbol})</div><div class="v">${yah.price} ${yah.currency || ""}</div><div class="v-sub ${Number(yah.change_pct || 0) >= 0 ? "pos" : "neg"}">${yah.change_pct != null ? fmtPct(yah.change_pct) : ""}</div></div>` : nothing}
          </div>

          <div class="card" style="padding:10px;margin-bottom:12px;background:var(--surface-2);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong class="sub">${tr(lang, "price_chart")}</strong>
              <div class="pills">
                ${(["1d", "5d", "1mo", "3mo", "1y"] as const).map((r) => html`
                  <button class="sm ${this._secChartRange === r ? "active" : ""}" @click=${() => this._openSecurityDetail(pos, r)}>${r.toUpperCase()}</button>
                `)}
              </div>
            </div>
            ${this._secDetailBusy ? html`<div class="sub">Loading Yahoo Finance & Informer...</div>` : renderSparkline()}
            <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:6px;">
              ${detail?.url ? html`<a href=${detail.url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : isin ? html`<a href=${`https://www.finanzfluss.de/informer/suche/?q=${isin}`} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : nothing}
              ${yah?.yahoo_url ? html`<a href=${yah.yahoo_url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_yahoo")}</a>` : nothing}
            </div>
          </div>

          ${bookings.length
            ? html`
                <h4 class="card-title" style="margin-bottom:6px;">${tr(lang, "bookings")} (${bookings.length})</h4>
                ${bookings.map((b) => html`
                  <div class="row-item">
                    <span><strong>${fmtDate(b.date, this.hass?.locale?.language || "de-DE")}</strong> <span class="sub">${String(b.purpose || b.applicant_name || "").slice(0, 56)}</span></span>
                    <strong class="${Number(b.amount || 0) >= 0 ? "pos" : "neg"}">${fmtEur(b.amount, 2)}</strong>
                  </div>
                `)}
              `
            : nothing}

          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">
            ${pos.broker ? html`<button class="sm" @click=${() => { this._globalBank = pos.broker || ""; this._detailPos = null; }}>Filter: ${pos.broker}</button>` : nothing}
            <button class="sm" @click=${() => { this._txSearch = pos.isin || pos.name || ""; this._tab = "cashflow"; this._detailPos = null; }}>${tr(lang, "open_in_bookings")}</button>
            <button class="primary sm" @click=${() => (this._detailPos = null)}>${tr(lang, "close")}</button>
          </div>
        </div>
      </div>
    `;
  }

  private _renderPwaModal() {
    if (!this._pwaModalOpen) return nothing;
    const directUrl = `${window.location.origin}/api/finance_hub/pwa/`;
    const haDeepLink = "homeassistant://navigate/finance-hub";
    const lang = this._lang();
    return html`
      <div class="pwa-modal-backdrop" @click=${() => (this._pwaModalOpen = false)}>
        <div class="pwa-modal" @click=${(e: Event) => e.stopPropagation()}>
          <div class="card-head">
            <h3 class="card-title">${lang === "de" ? "Finance Hub App & Shortcut" : "Finance Hub App & Shortcut"}</h3>
            <button class="sm" @click=${() => (this._pwaModalOpen = false)}>✕</button>
          </div>
          <div class="form-stack" style="gap:10px;">
            <button class="primary" @click=${async () => {
              if (this._installPrompt) {
                await this._installPrompt.prompt();
                this._installPrompt = null;
                this._pwaModalOpen = false;
              } else {
                try {
                  await navigator.clipboard.writeText(directUrl);
                } catch { /* ignore */ }
                this._setToast(
                  lang === "de"
                    ? "URL kopiert! Chrome (⋮ → Zum Startbildschirm) oder Safari (Teilen → Zum Home-Bildschirm) nutzen."
                    : "URL copied! Use Chrome (⋮ → Add to Home screen) or Safari (Share → Add to Home Screen).",
                );
              }
            }}>
              📱 ${lang === "de" ? "Als Homescreen Shortcut (Browser PWA)" : "Add as Homescreen Shortcut (Browser PWA)"}
            </button>

            <button class="sm" style="text-align:left;padding:10px 12px;" @click=${async () => {
              try {
                await navigator.clipboard.writeText(directUrl);
              } catch { /* ignore */ }
              this._setToast(
                lang === "de"
                  ? "Für eigene PWA ohne HA-Scope: /api/finance_hub/pwa/ öffnen (OIDC oder Ingress Auth in den Einstellungen konfigurierbar)."
                  : "For an isolated PWA without HA scope: open /api/finance_hub/pwa/ (OIDC or Ingress auth configurable in Settings).",
              );
            }}>
              🌐 ${lang === "de" ? "Separater Externer Port / Subdomain + HA Login" : "External Port / Subdomain + HA Login"}
            </button>

            <button class="sm" style="text-align:left;padding:10px 12px;" @click=${async () => {
              try {
                await navigator.clipboard.writeText(haDeepLink);
              } catch { /* ignore */ }
              window.location.href = haDeepLink;
              this._setToast(
                lang === "de"
                  ? "HA App Deep-Link kopiert (homeassistant://navigate/finance-hub) — als Android/iOS Launcher-Widget nutzbar."
                  : "HA App deep-link copied (homeassistant://navigate/finance-hub) for Android/iOS launcher shortcut.",
              );
            }}>
              ⚡ ${lang === "de" ? "HA App Deep-Link Shortcut (ohne Browser)" : "HA App Deep-Link Shortcut (Native)"}
            </button>
          </div>
          <p class="sub" style="margin-top:10px;line-height:1.4;">
            ${lang === "de"
              ? "Hinweis: Web-Apps können wie Telegram Mini Apps keinen Homescreen-Icon-Dialog ohne Browser/OS-Menü erzwingen, da HA bereits eine Root-PWA auf / registriert. Mit eigener Subdomain/Port oder dem HA Deep-Link startet der Hub direkt eigenständig."
              : "Note: Unlike native apps (Telegram), browsers cannot bypass the OS Add-to-Home-Screen prompt while HA owns /. Use a dedicated subdomain/port or the HA deep-link for a direct standalone launch."}
          </p>
          <div style="display:flex;gap:8px;align-items:center;margin-top:8px;">
            <input readonly .value=${directUrl} style="flex:1;font-size:12px;" />
            <button class="sm" @click=${async () => {
              try {
                await navigator.clipboard.writeText(directUrl);
                this._setToast(lang === "de" ? "URL kopiert." : "URL copied.");
              } catch {
                this._setToast("Copy URL from input box.");
              }
            }}>Copy</button>
          </div>
        </div>
      </div>
    `;
  }

  private _openSystem(sub: "config" | "about" = "config", entryId?: string): void {
    this._tab = "system";
    this._sysTab = sub;
    if (entryId) this._preferredEntryId = entryId;
    this._syncUrl();
    if (
      sub === "config" &&
      this.hass?.callApi &&
      !this._cfg.loading &&
      (!this._cfg.entries || (entryId && this._cfg.selectedEntryId !== entryId))
    ) {
      void this._loadConfig(entryId ?? this._preferredEntryId);
    }
    if (sub === "about" && this._about.subTab === "issues" && !this._about.issues && !this._about.issuesLoading) {
      void this._loadIssues();
    }
  }

  private async _loadConfig(entryId?: string): Promise<void> {
    if (!this.hass?.callApi) return;
    this._cfg = { ...this._cfg, loading: true, error: "", savedMsg: "" };
    try {
      const api = this.hass.callApi;
      const entries =
        this._cfg.entries && this._cfg.entries.length > 0
          ? this._cfg.entries
          : await api<any[]>("GET", `config/config_entries/entry?domain=${encodeURIComponent(repoMeta.domain)}`);
      if (!entries.length) {
        this._cfg = { ...this._cfg, entries: [], flow: null, values: {}, stepHistory: [], loading: false };
        return;
      }
      const target = entries.find((e) => e.entry_id === entryId) ?? entries[0];
      if (target.supports_options === false) {
        this._cfg = {
          ...this._cfg,
          entries,
          selectedEntryId: target.entry_id,
          flow: null,
          values: {},
          stepHistory: [],
          loading: false,
        };
        if (this._tab === "system" && this._sysTab === "config") this._syncUrl();
        return;
      }
      const hasTranslations =
        this._cfg.liveTranslations !== undefined && Object.keys(this._cfg.liveTranslations).length > 0;
      const translationsPromise: Promise<Record<string, string>> = hasTranslations
        ? Promise.resolve(this._cfg.liveTranslations!)
        : this.hass.callWS
          ? this.hass
              .callWS<{ resources?: Record<string, string> }>({
                type: "frontend/get_translations",
                category: "options",
                integration: repoMeta.domain,
                language: this.hass.locale?.language || "en",
              })
              .then((res) => res?.resources ?? {})
              .catch(() => ({}))
          : Promise.resolve({});
      const [flow, liveTranslations] = await Promise.all([
        api<any>("POST", "config/config_entries/options/flow", { handler: target.entry_id }),
        translationsPromise,
      ]);
      this._cfg = {
        ...this._cfg,
        entries,
        selectedEntryId: target.entry_id,
        flow,
        stepHistory: flow?.step_id ? [flow.step_id] : [],
        values: extractFlowValues(flow),
        liveTranslations,
        loading: false,
        error: "",
      };
      if (this._tab === "system" && this._sysTab === "config") {
        this._syncUrl();
      }
    } catch (err) {
      this._cfg = { ...this._cfg, loading: false, error: err instanceof Error ? err.message : String(err) };
    }
  }

  private async _saveConfig(overrideValues?: Record<string, unknown>): Promise<void> {
    const flowId = this._cfg.flow?.flow_id;
    if (!this.hass || !flowId) return;
    this._cfg = { ...this._cfg, saving: true, error: "", savedMsg: "" };
    try {
      const next = await submitIntegrationOptionsFlow(
        this.hass as any,
        flowId,
        overrideValues ?? this._cfg.values,
      );
      if (next.type === "form" || next.type === "menu") {
        const hist = [...(this._cfg.stepHistory ?? []), next.step_id || next.type];
        this._cfg = {
          ...this._cfg,
          saving: false,
          flow: next,
          stepHistory: hist,
          values: next.type === "form" ? extractFlowValues(next) : this._cfg.values,
        };
      } else {
        this._cfg = { ...this._cfg, saving: false, flow: next, savedMsg: "Options saved." };
      }
    } catch (err) {
      this._cfg = { ...this._cfg, saving: false, error: err instanceof Error ? err.message : String(err) };
    }
  }

  private async _reloadEntry(entryId: string): Promise<void> {
    if (!this.hass) return;
    this._cfg = { ...this._cfg, reloadingEntry: true, error: "" };
    try {
      await reloadIntegrationConfigEntry(this.hass as any, entryId);
      await this._loadConfig(entryId);
    } catch (err) {
      this._cfg = { ...this._cfg, error: err instanceof Error ? err.message : String(err) };
    } finally {
      this._cfg = { ...this._cfg, reloadingEntry: false };
    }
  }

  private async _loadIssues(force = false): Promise<void> {
    if (!force && this._about.issues && Date.now() - this._issuesFetchedAt < 5 * 60 * 1000) {
      return;
    }
    this._about = { ...this._about, issuesLoading: true, issuesError: "" };
    try {
      const issues = await Promise.race([
        fetchOpenGitHubIssues(repoMeta.githubRepo),
        new Promise<never>((_, reject) =>
          window.setTimeout(() => reject(new Error("GitHub API timeout (5s)")), 5000),
        ),
      ]);
      this._issuesFetchedAt = Date.now();
      this._about = { ...this._about, issues, issuesLoading: false };
    } catch (err) {
      this._about = { ...this._about, issuesLoading: false, issuesError: err instanceof Error ? err.message : String(err) };
    }
  }

  render() {
    const lang = this._lang();
    const tabs: Array<HaNavItem<Exclude<TabId, "system">>> = [
      { id: "overview", label: tr(lang, "tab_overview"), shortLabel: "Home", icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/></svg>` },
      { id: "banking", label: tr(lang, "tab_banking"), shortLabel: "Banking", icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M20 4H4c-1.11 0-1.99.89-1.99 2L2 18c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V6c0-1.11-.89-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/></svg>` },
      { id: "portfolio", label: tr(lang, "tab_portfolio"), shortLabel: "Portfolio", icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M11 2v20c-5.07-.5-9-4.79-9-10s3.93-9.5 9-10zm2.03 0v8.99H22c-.47-4.74-4.24-8.52-8.97-8.99zm0 11.01V22c4.74-.47 8.5-4.25 8.97-8.99h-8.97z"/></svg>` },
      { id: "cashflow", label: tr(lang, "tab_cashflow"), shortLabel: "Cashflow", icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z"/></svg>` },
      { id: "accounts", label: tr(lang, "tab_accounts"), shortLabel: "More", icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M4 10v7h3v-7H4zm6 0v7h3v-7h-3zM2 22h19v-3H2v3zm14-12v7h3v-7h-3zm-4.5-9L2 6v2h19V6l-9.5-5z"/></svg>` },
    ];
    const activeFilters = (this._globalBank ? 1 : 0) + (this._globalClass ? 1 : 0);
    const brandIcon = svg`<svg width="18" height="18" viewBox="0 0 32 32" fill="none">
      <polygon points="16,2 29,16 16,30 3,16" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="2.2"/>
      <polyline points="10,20 14,15 17,18 22,11" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>`;
    const cmdItems: CommandPaletteItem[] = [
      { id: "t-ov", group: "Views", title: "Home / Overview", rightText: "Tab", run: () => (this._tab = "overview") },
      { id: "t-bk", group: "Views", title: "Banking & Contracts", rightText: "Tab", run: () => (this._tab = "banking") },
      { id: "t-pf", group: "Views", title: "Portfolio & X-Ray", rightText: "Tab", run: () => (this._tab = "portfolio") },
      { id: "t-ca", group: "Views", title: "Cash & Interest Hub", rightText: "Tab", run: () => (this._tab = "cash") },
      { id: "t-cf", group: "Views", title: "Cashflow & Ledger", rightText: "Tab", run: () => (this._tab = "cashflow") },
      { id: "t-ac", group: "Views", title: "Accounts, Goals & Import", rightText: "Tab", run: () => (this._tab = "accounts") },
      { id: "t-sy", group: "Views", title: "Settings & About (PWA Auth)", rightText: "Config", run: () => this._openSystem("config") },
      { id: "a-pr", group: "Actions", title: this._privacyHidden ? "Show balances" : "Hide balances (Privacy Blur)", rightText: "Eye", run: () => { this._privacyHidden = setStoredFaserfPrivacy(!this._privacyHidden, this); } },
      { id: "a-sy", group: "Actions", title: "Sync Now", rightText: "Action", run: () => void this._callAction({ type: "finance_hub/sync_now" }, "Sync triggered.") },
      { id: "a-pw", group: "Actions", title: "Install Standalone PWA", rightText: "PWA", run: () => this._triggerPwaShortcut() },
      ...((this._snap?.portfolio?.all_positions ?? []).slice(0, 40).map((pos) => ({
        id: `pos-${pos.isin || pos.name}`,
        group: "Positions",
        title: String(pos.name || pos.isin || "Position"),
        subtitle: `${pos.broker || ""} ${pos.isin || ""}`.trim(),
        rightText: fmtEur(pos.market_value ?? pos.value ?? 0),
        run: () => { this._tab = "portfolio"; void this._openSecurityDetail(pos); },
      }))),
    ];

    const actions = html`
      <button
        class="ha-icon-btn"
        title="Quick Search (Ctrl+K)"
        aria-label="Quick Search"
        @click=${() => { this._cmdOpen = true; this._cmdQuery = ""; }}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>
        </svg>
      </button>
      ${renderPrivacyToggle(
        this._privacyHidden,
        () => { this._privacyHidden = setStoredFaserfPrivacy(!this._privacyHidden, this); },
        this._privacyHidden ? "Show balances" : "Hide balances (Privacy Blur)",
      )}
      ${this._snap
        ? html`
            <button
              class=${this._filterOpen ? "ha-icon-btn active" : "ha-icon-btn"}
              title=${tr(lang, "filter")}
              aria-label="Filter banks and asset classes"
              @click=${() => (this._filterOpen = !this._filterOpen)}
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <path d="M10 18h4v-2h-4v2zM3 6v2h18V6H3zm3 7h12v-2H6v2z" />
              </svg>
              ${activeFilters > 0 ? html`<span class="ha-badge-dot"></span>` : nothing}
            </button>
          `
        : nothing}
      <button
        class="ha-icon-btn ha-desktop-action"
        title=${tr(lang, "lang_auto_tip")}
        aria-label=${tr(lang, "lang_auto_tip")}
        style="font-size:0.75rem;font-weight:700;min-width:34px;"
        @click=${() => this._toggleLang()}
      >${lang.toUpperCase()}</button>
      <button
        class="ha-icon-btn ha-desktop-action"
        title=${tr(lang, "pwa_shortcut")}
        aria-label=${tr(lang, "pwa_shortcut")}
        @click=${() => this._triggerPwaShortcut()}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M17 1.01L7 1c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14zm-4-6h2l-3 3-3-3h2V9h2v4z" />
        </svg>
      </button>
      <button
        class="ha-icon-btn"
        ?disabled=${this._busy}
        title=${tr(lang, "refresh_data")}
        aria-label=${tr(lang, "refresh_data")}
        @click=${() => this._load()}
      >
        <svg class=${this._busy ? "ha-spin" : ""} width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z" />
        </svg>
      </button>
      <div class="ha-mobile-more-wrap">
        <button
          class="ha-icon-btn"
          title="More"
          aria-label="More actions"
          @click=${() => (this._moreMenuOpen = !this._moreMenuOpen)}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z" />
          </svg>
        </button>
        ${this._moreMenuOpen
          ? html`
              <div class="ha-overflow-menu">
                <button class="ha-overflow-item" @click=${() => { this._toggleLang(); this._moreMenuOpen = false; }}>
                  <span>${tr(lang, "lang_auto_tip")}</span><strong>${lang.toUpperCase()}</strong>
                </button>
                <button class="ha-overflow-item" @click=${() => { this._triggerPwaShortcut(); this._moreMenuOpen = false; }}>
                  <span>${tr(lang, "pwa_shortcut")}</span><span>📲</span>
                </button>
              </div>
            `
          : nothing}
      </div>
    `;
    return html`
      ${renderHaTopBar({
        host: this,
        title: "Finance & Banking Hub",
        icon: brandIcon,
        actions,
        standalone: this.standalone,
        showBack: this._tab !== "overview",
        onBack: () => this._setTab("overview"),
      })}
      <div class="ha-content">
        ${this._tab === "system"
          ? html`
              <div class="ha-subtabs">
                <button class="ha-subtab ${this._sysTab === "config" ? "active" : ""}" @click=${() => this._openSystem("config")}>
                  Integration Config
                </button>
                <button class="ha-subtab ${this._sysTab === "about" ? "active" : ""}" @click=${() => this._openSystem("about")}>
                  About & README
                </button>
              </div>
              ${this._sysTab === "config"
                ? renderConfigView(
                    repoMeta.domain,
                    this._cfg,
                    (k, v) => (this._cfg = { ...this._cfg, values: { ...this._cfg.values, [k]: v } }),
                    () => void this._saveConfig(),
                    (eid) => void this._loadConfig(eid),
                    this,
                    {
                      meta: repoMeta,
                      onReloadEntry: (eid) => void this._reloadEntry(eid),
                      onOpenReadme: (secId) => {
                        this._sysTab = "about";
                        this._about = { ...this._about, subTab: "readme", readmeSectionId: secId };
                      },
                    },
                  )
                : renderAboutView(
                    repoMeta,
                    this._about,
                    (patch) => {
                      this._about = { ...this._about, ...patch };
                      this._syncUrl();
                      if (patch.subTab === "issues" && !this._about.issues && !this._about.issuesLoading) {
                        void this._loadIssues();
                      }
                    },
                    () => void this._loadIssues(true),
                  )}
            `
          : html`
              ${this._snap ? this._renderFilterBar() : ""}
              ${!this._snap
                ? this._busy
                  ? html`<div class="ha-tab-enter">${renderSkeletonCards(4, 92)}${renderSkeletonRows(3, 120)}</div>`
                  : html`<div class="card"><div class="empty">Waiting for Home Assistant Finance Hub...</div></div>`
                : html`<div class="ha-tab-enter">${this._tab === "overview"
                    ? this._renderOverview()
                    : this._tab === "banking"
                      ? this._renderBankingApp()
                      : this._tab === "portfolio"
                        ? this._renderPortfolio()
                        : this._tab === "cash"
                          ? this._renderCashHub()
                          : this._tab === "cashflow"
                            ? this._renderCashflow()
                            : this._renderAccounts()}</div>`}
            `}
      </div>
      ${renderHaNav(tabs, this._tab === "system" ? "overview" : this._tab, (id) => this._setTab(id), "Finance & Banking Hub sections", {
        active: this._tab === "system",
        label: "Config & About",
        onClick: () => this._openSystem(this._sysTab),
      })}
      ${this._renderDetailModal()}
      ${this._renderPwaModal()}
      ${renderBottomSheet({
        open: Boolean(this._xrayDrilldown),
        title: this._xrayDrilldown?.title ?? "Breakdown",
        subtitle: `${this._xrayDrilldown?.items.length ?? 0} contributing positions`,
        onClose: () => (this._xrayDrilldown = null),
        body: html`
          ${(this._xrayDrilldown?.items ?? []).map((it) => html`
            <div class="row-item">
              <span><strong>${it.name || it.isin || "—"}</strong>${it.isin ? html`<div class="sub">${it.isin}</div>` : nothing}</span>
              <strong class="faserf-num privacy-val">${it.value != null ? fmtEur(it.value, 2) : "—"}</strong>
            </div>
          `)}
        `,
      })}
      ${renderCommandPalette({
        open: this._cmdOpen,
        query: this._cmdQuery,
        items: cmdItems,
        onQuery: (q: string) => (this._cmdQuery = q),
        onClose: () => (this._cmdOpen = false),
      })}
      ${this._tab === "overview" || this._tab === "banking" || this._tab === "cashflow"
        ? renderFab({
            label: "Booking",
            compact: this.narrow,
            onClick: () => { this._tab = "cashflow"; },
          })
        : nothing}
      ${this._error || this._msg
        ? html`
            <div class="ha-toast ${this._error ? "err" : "ok"}" role="status">
              <span>${this._error || this._msg}</span>
              <button class="sm" @click=${() => { this._error = ""; this._msg = ""; }}>✕</button>
            </div>
          `
        : nothing}
    `;
  }
}
