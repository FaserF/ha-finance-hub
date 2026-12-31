import { LitElement, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import repoMeta from "virtual:ha-repo-meta";
import {
  getStoredFaserfPrivacy,
  renderBottomSheet,
  renderCommandPalette,
  renderHaNav,
  renderHaTopBar,
  renderSkeletonCards,
  renderSkeletonRows,
  setStoredFaserfPrivacy,
  type AboutViewState,
  type ConfigViewState,
} from "@faserf/ha-ui";
import {
  exportMmTsvAction,
  loadConfigAction,
  loadIssuesAction,
  lookupInformerAction,
  openSecurityDetailAction,
  runMmImportAction,
  saveConfigAction,
  startTrLoginAction,
  loadTrQrAction,
} from "./panel-actions";
import type { CopilotSnapshot, HassLike, PositionItem } from "../../types";
import type { ChartRange, NetWorthSeriesToggle } from "./charts";
import { type Lang, resolveLang, tr } from "./i18n";
import {
  BRAND_ICON,
  buildCommandItems,
  buildPanelViewContext,
  getPanelTabs,
  getPanelTitleMap,
  renderPanelFilterBar,
  renderPanelHeaderActions,
} from "./panel-chrome";
import { renderBookingModal, renderDetailModal, renderPwaModal, scheduleCategorySuggest } from "./panel-modals";
import {
  loadSavedDefaults,
  resolveRouteState,
  saveDefaultsToStorage,
  syncLocationUrl,
} from "./panel-routing";
import { panelStyles } from "./styles";
import { fmtEur } from "./utils/format";
import { renderBankingView } from "./views/banking";
import { renderCashflowView } from "./views/cashflow";
import { renderMoreView } from "./views/more";
import { renderOverviewView } from "./views/overview";
import { renderPortfolioView } from "./views/portfolio";
import type { MoreSubTab, PerfRange, SortKey, TabId, XRayDim } from "./views/types";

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
  @state() private _moreMenuOpen = false;
  @state() private _filterOpen = false;
  @state() private _bookingModalOpen = false;
  @state() private _pwaModalOpen = false;
  @state() private _xrayDrilldown: { title: string; items: Array<{ name?: string; isin?: string; value?: number }> } | null = null;
  @state() private _detailPos: PositionItem | null = null;
  @state() private _secChartRange: "1d" | "5d" | "1mo" | "3mo" | "1y" = "1mo";
  @state() private _yahooDetail: Record<string, any> | null = null;
  @state() private _secDetailBusy = false;

  @state() private _tab: TabId = "overview";
  @state() private _moreTab: MoreSubTab = "interest";
  @state() private _ui: Record<string, any> = { cashflowSub: "overview", bankingSub: "transactions", contractsMode: "contracts", lifeAreaMonths: 6, taxYear: new Date().getFullYear(), showHiddenAccs: false };
  @state() private _sysSubTab: "config" | "about" = "config";
  @state() private _preferredEntryId?: string;
  @state() private _about: AboutViewState = { subTab: "overview", readmeSectionId: repoMeta.readmeSections[0]?.id ?? "overview" };
  @state() private _cfg: ConfigViewState = { values: {} };
  private _issuesFetchedAt = 0;

  @state() private _snap?: CopilotSnapshot;
  @state() private _busy = false;
  @state() private _error = "";
  @state() private _msg = "";
  private _loadInFlight: Promise<void> | null = null;
  private _loadFailed = false;
  private _toastTimer?: number;

  @state() private _range: ChartRange = "90D";
  @state() private _perfRange: PerfRange = "1Y";
  @state() private _hoverIdx: number | null = null;
  @state() private _twrorHoverIdx: number | null = null;
  @state() private _chartSeries: NetWorthSeriesToggle = { net_worth: true, depot: false, cash: false };
  @state() private _allocDonutIdx: number | null = null;
  @state() private _catDonutIdx: number | null = null;
  @state() private _barMonthIdx: number | null = null;
  @state() private _barRange: "12M" | "ALL" = "12M";

  @state() private _globalBank = "";
  @state() private _globalClass = "";
  @state() private _hasSavedDefaults = false;
  @state() private _langOverride: "auto" | Lang = "auto";

  @state() private _xrayDim: XRayDim = "regions";
  @state() private _posSearch = "";
  @state() private _sortKey: SortKey = "value";
  @state() private _sortAsc = false;
  @state() private _moversRange: "1D" | "MAX" = "MAX";
  @state() private _breakdownEnabled = true;
  @state() private _tagId = "";
  @state() private _tagVal = "";
  @state() private _bookingSearch = "";
  @state() private _informerQuery = "";
  @state() private _informerBusy = false;
  @state() private _informerDetail: Record<string, any> | null = null;
  @state() private _informerResults: Array<Record<string, any>> = [];

  @state() private _txSearch = "";
  @state() private _showInternal = false;
  @state() private _onlyUnreviewed = false;
  @state() private _txSourceFilter: "all" | "bank" | "manual" | "cash" = "all";
  @state() private _txPayFilter = "all";
  @state() private _statsMode: "expense" | "income" = "expense";
  @state() private _statsScope: "annually" | "ytd" | "monthly" = "annually";
  @state() private _statsYear = new Date().getFullYear().toString();
  @state() private _ledgerMonth = new Date().toISOString().slice(0, 7);
  @state() private _ledgerDailyView = true;
  @state() private _budgetCat = "";
  @state() private _budgetLimit = "";
  @state() private _rulePat = "";
  @state() private _ruleCat = "";
  @state() private _recName = "";
  @state() private _recAmt = "";
  @state() private _recCadence: "monthly" | "quarterly" | "yearly" | "weekly" = "monthly";
  @state() private _recStart = new Date().toISOString().slice(0, 10);
  @state() private _stsEditOpen = false;
  @state() private _stsSalaryDay = "28";
  @state() private _stsIncomeOverride = "";

  @state() private _txType: "expense" | "income" | "transfer" = "expense";
  @state() private _txAmt = "";
  @state() private _txDate = new Date().toISOString().slice(0, 10);
  @state() private _txCat = "Groceries";
  @state() private _txAcc = "Bargeld";
  @state() private _txPaymentMethod = "";
  @state() private _txNote = "";
  @state() private _txEditId = "";

  @state() private _editingRateKey = "";
  @state() private _editingRateVal = "";
  @state() private _goalName = "";
  @state() private _goalTarget = "";
  @state() private _simMonthly = "0";
  @state() private _simMonthlyEdited = false;
  @state() private _simAutoMonths = 0;
  @state() private _simReturn = "7";
  @state() private _simYears = "15";

  @state() private _maId = "";
  @state() private _maName = "";
  @state() private _maBal = "";
  @state() private _maType = "girokonto";
  @state() private _maIban = "";
  @state() private _maRate = "";
  @state() private _impAcc = "";
  @state() private _impSrc = "ing_csv";
  @state() private _impContent = "";
  @state() private _mmImportPrompt: { imported: number; skipped: number; years: string[]; dryRun: boolean; hasEntry: boolean } | null = null;
  @state() private _allOptions: { hub: any; entries: any[] } | null = null;
  @state() private _expandedEntryId = "";
  @state() private _hubMariaPw = "";
  @state() private _hubDestatisTok = "";

  @state() private _trPhone = "";
  @state() private _trPin = "";
  @state() private _trCode = "";
  @state() private _trProcessId = "";
  @state() private _trAction = "DEVICE_CONFIRMATION";
  @state() private _trCookie = "";
  @state() private _trRefresh = "";
  @state() private _trAuthTab: "qr" | "push" | "cookie" = "qr";
  @state() private _trQrCode = "";
  @state() private _trQrMsg = "";
  @state() private _trAddonDetected: boolean | null = null;
  @state() private _bankingAcc: any = null;

  private _installPrompt: any = null;
  private _onBeforeInstall = (e: Event) => { e.preventDefault(); this._installPrompt = e; };
  private _onKeyDown = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      this._cmdOpen = !this._cmdOpen;
      this._cmdQuery = "";
    } else if (e.key === "Escape") {
      this._cmdOpen = false;
      this._xrayDrilldown = null;
      this._detailPos = null;
      this._bookingModalOpen = false;
      this._pwaModalOpen = false;
      this._moreMenuOpen = false;
    }
  };
  private _onLocationChanged = () => this._applyRouteFromLocation(false);

  connectedCallback(): void {
    super.connectedCallback();
    this._loadDefaults();
    this._applyRouteFromLocation(true);
    try {
      const cached = localStorage.getItem("fh_snap_cache_v1");
      if (cached) this._snap = JSON.parse(cached) as CopilotSnapshot;
    } catch {
      // Ignore corrupt/restricted storage
    }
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
    } catch {
      // Ignore restricted environments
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

  protected updated(changed: Map<string, unknown>): void {
    if (changed.has("route") && changed.get("route") !== undefined) this._applyRouteFromLocation(false);
    if (changed.has("hass") && this.hass) {
      if (!this._snap && !this._busy) void this._load();
      if (this._tab === "more" && this._moreTab === "settings" && this._sysSubTab === "config" && this.hass.callApi && !this._cfg.loading && !this._cfg.entries) {
        void this._loadConfig(this._preferredEntryId);
      }
    }
  }

  private _lang(): Lang { return resolveLang(this.hass?.locale?.language, this._langOverride); }
  private _locale(): string { return this._lang() === "de" ? "de-DE" : "en-US"; }

  private _setTab(tab: TabId, moreSub?: MoreSubTab): void {
    this._tab = tab;
    this._bankingAcc = null;
    this._moreMenuOpen = false;
    if (moreSub) this._moreTab = moreSub;
    if (tab === "more" && this._moreTab === "settings" && this._sysSubTab === "config" && this.hass?.callApi && !this._cfg.entries) {
      void this._loadConfig(this._preferredEntryId);
    }
    syncLocationUrl(this._tab, this._moreTab, this._tab === "cashflow" ? this._ui.cashflowSub : this._tab === "banking" ? this._ui.bankingSub : undefined, this._globalBank);
  }

  private _applyRouteFromLocation(isInitial = false): void {
    const r = resolveRouteState(isInitial);
    if (r.globalBank) this._globalBank = r.globalBank;
    if (r.tab) this._tab = r.tab;
    if (r.moreTab) this._moreTab = r.moreTab;
    if (r.sub) this._ui = { ...this._ui, [r.tab === "banking" ? "bankingSub" : "cashflowSub"]: r.sub };
    if (r.sysSubTab) this._sysSubTab = r.sysSubTab;
    if (r.preferredEntryId !== undefined) this._preferredEntryId = r.preferredEntryId;
  }

  private _loadDefaults(): void {
    const d = loadSavedDefaults();
    if (!d) return;
    if (d.bank !== undefined) this._globalBank = d.bank;
    if (d.assetClass !== undefined) this._globalClass = d.assetClass;
    if (d.range) this._range = d.range;
    if (typeof d.showInternal === "boolean") this._showInternal = d.showInternal;
    if (d.lang === "auto" || d.lang === "de" || d.lang === "en") this._langOverride = d.lang;
    this._hasSavedDefaults = true;
  }

  private _saveDefaults(): void {
    const ok = saveDefaultsToStorage({ bank: this._globalBank, assetClass: this._globalClass, range: this._range, tab: this._tab, showInternal: this._showInternal, lang: this._langOverride });
    if (ok) { this._hasSavedDefaults = true; this._setToast(tr(this._lang(), "save_default")); }
    else this._setToast("Storage unavailable", true);
  }

  private _setToast(msg: string, isError = false): void {
    if (this._toastTimer) window.clearTimeout(this._toastTimer);
    this._error = isError ? msg : "";
    this._msg = isError ? "" : msg;
    this._toastTimer = window.setTimeout(() => { this._msg = ""; this._error = ""; }, 4200);
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    if (this._loadInFlight) return this._loadInFlight;
    this._busy = true;
    this._loadFailed = false;
    this._error = "";
    const run = async () => {
      try {
        const timeoutErr = new Promise<never>((_, reject) =>
          window.setTimeout(() => reject(new Error("Snapshot timeout (15s)")), 15000),
        );
        const snap = await Promise.race([
          this.hass!.callWS<CopilotSnapshot>({ type: "finance_hub/copilot_snapshot" }),
          timeoutErr,
        ]);
        this._snap = snap;
        try {
          localStorage.setItem("fh_snap_cache_v1", JSON.stringify(snap));
        } catch {
          // Quota exceeded or restricted storage
        }
        const cfg = snap.safe_to_spend_config;
        if (cfg) {
          if (cfg.salary_day) this._stsSalaryDay = String(cfg.salary_day);
          if (cfg.monthly_income_override != null) this._stsIncomeOverride = String(cfg.monthly_income_override);
        }
        if (!this._simMonthlyEdited && snap.analytics?.monthly_series?.length) {
          const recent = snap.analytics.monthly_series.slice(-12);
          const avg = recent.reduce((acc, m) => acc + (Number(m.income || 0) - Number(m.expenses || 0)), 0) / recent.length;
          this._simMonthly = String(Math.max(0, Math.round(avg)));
          this._simAutoMonths = recent.length;
        }
        if (this.hass?.callWS) {
          this.hass.callWS<{ hub: any; entries: any[] }>({ type: "finance_hub/get_all_options" }).then((r) => (this._allOptions = r)).catch(() => undefined);
        }
      } catch (err) {
        this._loadFailed = true;
        this._setToast(err instanceof Error ? err.message : String(err), true);
      } finally {
        this._busy = false;
        this._loadInFlight = null;
      }
    };
    this._loadInFlight = run();
    return this._loadInFlight;
  }

  private async _callAction(payload: Record<string, unknown>, okMsg: string): Promise<boolean> {
    if (!this.hass) return false;
    this._busy = true;
    try {
      await this.hass.callWS(payload);
      this._setToast(okMsg);
      await this._load();
      return true;
    } catch (err) {
      this._setToast(err instanceof Error ? err.message : String(err), true);
      return false;
    } finally {
      this._busy = false;
    }
  }

  private _allBanks(): string[] {
    const set = new Set<string>();
    const p = this._snap?.portfolio;
    Object.keys(p?.by_broker || {}).forEach((b) => b && set.add(b));
    (p?.cash_accounts || []).forEach((c) => c.broker && set.add(c.broker));
    (p?.all_positions || []).forEach((x) => x.broker && set.add(x.broker));
    return [...set].sort((a, b) => a.localeCompare(b));
  }

  private _matchesBank(name: string | undefined | null): boolean {
    if (!this._globalBank) return true;
    const t = this._globalBank.toLowerCase();
    const v = String(name || "").toLowerCase();
    return v === t || v.includes(t) || t.includes(v);
  }

  private _matchesClass(cls: string | undefined | null): boolean {
    return !this._globalClass || String(cls || "").toLowerCase() === this._globalClass;
  }

  private _availableHistoryDays(): number {
    const dates = (this._snap?.snapshots ?? []).map((s) => s.date).filter(Boolean).sort();
    if (!dates.length) return 0;
    const first = new Date(dates[0]).getTime();
    return Number.isNaN(first) ? 0 : Math.max(1, Math.round((Date.now() - first) / 86400000));
  }

  private _isRangeAvailable(r: string, availDays: number): boolean {
    if (r === "7D" || r === "MAX") return true;
    if (r === "30D") return availDays >= 7;
    if (r === "90D") return availDays >= 20;
    if (r === "1Y") return availDays >= 60;
    return availDays >= 2;
  }

  private _openSecurityDetail(pos: PositionItem, range?: "1d" | "5d" | "1mo" | "3mo" | "1y") { return openSecurityDetailAction(this, pos, range); }

  private _openAddBooking(tx?: CopilotSnapshot["transactions"][number]) {
    if (tx) {
      const amt = Number(tx.amount || 0);
      this._txEditId = tx.id || "";
      this._txType = tx.is_internal ? "transfer" : amt >= 0 ? "income" : "expense";
      this._txAmt = String(Math.abs(amt));
      this._txDate = String(tx.date || "").slice(0, 10) || new Date().toISOString().slice(0, 10);
      this._txCat = tx.category || "Other";
      this._txAcc = String(tx.account_id || "").replace(/^manual:/, "") || this._txAcc;
      this._txPaymentMethod = String(tx.payment_method || "");
      this._txNote = tx.display_name || tx.applicant_name || "";
    } else {
      this._txEditId = ""; this._txAmt = ""; this._txNote = "";
    }
    this._bookingModalOpen = true;
  }

  private _lookupInformer(query: string) { return lookupInformerAction(this, query); }
  private _loadConfig(entryId?: string): Promise<void> { return loadConfigAction(this, entryId); }
  private _saveConfig(): Promise<void> { return saveConfigAction(this); }
  private _loadIssues(force = false): Promise<void> { return loadIssuesAction(this, force); }
  private _runMmImport(dryRun: boolean): Promise<void> { return runMmImportAction(this, dryRun); }
  private _exportMmTsv(): Promise<void> { return exportMmTsvAction(this); }
  private _startTrLogin(): Promise<void> { return startTrLoginAction(this); }
  private _loadTrQr(forceRefresh = false): Promise<void> { return loadTrQrAction(this, forceRefresh); }

  render() {
    const lang = this._lang();
    const locale = this._locale();
    const activeFilters = (this._globalBank ? 1 : 0) + (this._globalClass ? 1 : 0);
    const tabs = getPanelTabs(lang);
    const titleMap = getPanelTitleMap(lang);
    const viewCtx = buildPanelViewContext(this, lang, locale);

    return html`
      ${renderHaTopBar({
        host: this, title: titleMap[this._tab], icon: BRAND_ICON,
        actions: renderPanelHeaderActions(this, lang, activeFilters),
        standalone: this.standalone, showBack: Boolean(this._bankingAcc), onBack: () => (this._bankingAcc = null),
      })}
      <div class="ha-content">
        ${renderPanelFilterBar(this, lang, activeFilters)}
        ${!viewCtx
          ? this._busy
            ? html`<div class="ha-tab-enter">${renderSkeletonCards(4, 92)}${renderSkeletonRows(3, 110)}</div>`
            : html`<div class="card"><div class="empty">${this._loadFailed ? (this._error || tr(lang, "load_failed")) : tr(lang, "waiting_ha")}<div style="margin-top:10px;"><button type="button" class="primary sm" @click=${() => void this._load()}>${tr(lang, "retry")}</button></div></div></div>`
          : html`<div class="ha-tab-enter">${this._tab === "overview" ? renderOverviewView(viewCtx) : this._tab === "banking" ? renderBankingView(viewCtx) : this._tab === "portfolio" ? renderPortfolioView(viewCtx) : this._tab === "cashflow" ? renderCashflowView(viewCtx) : renderMoreView(viewCtx)}</div>`}
      </div>
      ${renderHaNav(
        tabs,
        this._tab === "more" ? "overview" : this._tab,
        (id) => this._setTab(id),
        tr(lang, "app_title"),
        {
          active: this._tab === "more",
          label: tr(lang, "nav_more"),
          onClick: () => this._setTab("more", this._moreTab || "moneymanager"),
        },
      )}
      ${renderBookingModal({
        open: this._bookingModalOpen, lang, busy: this._busy, txEditId: this._txEditId, txType: this._txType,
        txAmt: this._txAmt, txDate: this._txDate, txCat: this._txCat, txAcc: this._txAcc, txPaymentMethod: this._txPaymentMethod, txNote: this._txNote,
        onClose: () => (this._bookingModalOpen = false), onPatch: (patch) => Object.assign(this, patch), onNoteInput: (v) => scheduleCategorySuggest(this, v),
        onSave: async () => {
          const ok = await this._callAction({ type: "finance_hub/add_manual_transaction", tx_id: this._txEditId, tx_type: this._txType, amount: Number(this._txAmt), date: this._txDate, category: this._txCat, account: this._txAcc, payment_method: this._txPaymentMethod || this._txAcc, note: this._txNote }, tr(lang, "save_lbl"));
          if (ok) this._bookingModalOpen = false;
        },
      })}
      ${renderDetailModal({
        pos: this._detailPos, lang, locale, secChartRange: this._secChartRange, secDetailBusy: this._secDetailBusy, yahooDetail: this._yahooDetail, informerDetail: this._informerDetail,
        onClose: () => (this._detailPos = null), onRangeChange: (pos, r) => void this._openSecurityDetail(pos, r),
        onOpenInBookings: (pos) => { this._txSearch = pos.isin || pos.name || ""; this._setTab("cashflow"); this._detailPos = null; },
      })}
      ${renderPwaModal(this._pwaModalOpen, lang, () => (this._pwaModalOpen = false), async (url) => {
        if (this._installPrompt) { await this._installPrompt.prompt(); this._installPrompt = null; this._pwaModalOpen = false; }
        else { try { await navigator.clipboard.writeText(url); } catch { /* ignore */ } this._setToast(url); }
      })}
      ${renderBottomSheet({
        open: Boolean(this._xrayDrilldown), title: this._xrayDrilldown?.title ?? "", subtitle: `${this._xrayDrilldown?.items.length ?? 0}`, onClose: () => (this._xrayDrilldown = null),
        body: html`${(this._xrayDrilldown?.items ?? []).map((it) => html`<div class="row-item"><span><strong>${it.name || it.isin || "—"}</strong>${it.isin ? html`<div class="sub">${it.isin}</div>` : nothing}</span><strong class="faserf-num privacy-val">${it.value != null ? fmtEur(it.value, 2, locale) : "—"}</strong></div>`)}`,
      })}
      ${renderCommandPalette({ open: this._cmdOpen, query: this._cmdQuery, items: buildCommandItems(this, tabs, lang, locale), onQuery: (q: string) => (this._cmdQuery = q), onClose: () => (this._cmdOpen = false) })}
      ${this._error || this._msg ? html`<div class="ha-toast ${this._error ? "err" : "ok"}" role="status"><span>${this._error || this._msg}</span><button type="button" class="sm" @click=${() => { this._error = ""; this._msg = ""; }}>✕</button></div>` : nothing}
    `;
  }
}
