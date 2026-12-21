import { LitElement, html, nothing, svg } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import repoMeta from "virtual:ha-repo-meta";
import {
  extractFlowValues,
  fetchOpenGitHubIssues,
  getStoredFaserfPrivacy,
  reloadIntegrationConfigEntry,
  renderAboutView,
  isFlowDirty,
  navigateToHaPath,
  syncPanelUrl,
  renderBottomSheet,
  renderCommandPalette,
  renderConfigView,
  renderHaNav,
  renderHaTopBar,
  renderPrivacyToggle,
  renderSkeletonCards,
  renderSkeletonRows,
  resolveInitialPanelRoute,
  setStoredFaserfPrivacy,
  submitIntegrationOptionsFlow,
  type AboutViewState,
  type CommandPaletteItem,
  type ConfigViewState,
  type HaNavItem,
} from "@faserf/ha-ui";
import type { CopilotSnapshot, HassLike, PositionItem } from "../../shared/types";
import type { ChartRange, NetWorthSeriesToggle } from "./charts";
import { type Lang, resolveLang, tr } from "./i18n";
import { panelStyles } from "./styles";
import { fmtEur, fmtPct, getBankBrand } from "./utils/format";
import { renderBankingView } from "./views/banking";
import { renderCashflowView } from "./views/cashflow";
import { renderMoreView } from "./views/more";
import { renderOverviewView } from "./views/overview";
import { renderPortfolioView } from "./views/portfolio";
import type { MoreSubTab, PanelViewContext, PerfRange, SortKey, TabId, XRayDim } from "./views/types";

const STORAGE_DEFAULTS_KEY = "finance_hub_copilot_defaults_v1";

interface SavedDefaults {
  bank?: string;
  assetClass?: string;
  range?: ChartRange;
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
  @state() private _sysSubTab: "config" | "about" = "config";
  @state() private _preferredEntryId?: string;
  @state() private _about: AboutViewState = { subTab: "overview", readmeSectionId: repoMeta.readmeSections[0]?.id ?? "overview" };
  @state() private _cfg: ConfigViewState = { values: {} };
  private _issuesFetchedAt = 0;

  @state() private _snap?: CopilotSnapshot;
  @state() private _busy = false;
  @state() private _error = "";
  @state() private _msg = "";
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
      this._moreMenuOpen = false;
    }
  };
  private _onLocationChanged = () => this._applyRouteFromLocation(false);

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
    this._syncUrl();
  }

  private _syncUrl(): void {
    try {
      const url = new URL(window.location.href);
      const p = url.searchParams;
      if (this._tab === "overview") p.delete("tab");
      else p.set("tab", this._tab === "more" && this._moreTab === "settings" ? "settings" : this._tab);
      const next = `${url.pathname}${p.toString() ? `?${p.toString()}` : ""}${url.hash}`;
      if (next !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
        window.history.replaceState(window.history.state, "", next);
      }
    } catch {
      // Ignore
    }
  }

  private _applyRouteFromLocation(isInitial = false): void {
    try {
      const params = new URLSearchParams(window.location.search || "");
      const tab = (params.get("tab") || params.get("view") || "").toLowerCase();
      const bank = params.get("bank");
      if (bank) this._globalBank = bank;
      if (params.get("config_entry") || tab === "settings" || tab === "config") {
        this._tab = "more";
        this._moreTab = "settings";
        this._sysSubTab = "config";
        this._preferredEntryId = params.get("config_entry") || undefined;
      } else if (tab === "about") {
        this._tab = "more";
        this._moreTab = "settings";
        this._sysSubTab = "about";
      } else if (tab === "cash") {
        this._tab = "more";
        this._moreTab = "interest";
      } else if (tab === "accounts") {
        this._tab = "more";
        this._moreTab = "connections";
      } else if (["overview", "banking", "portfolio", "cashflow", "more"].includes(tab)) {
        this._tab = tab as TabId;
      } else if (isInitial) {
        const res = resolveInitialPanelRoute(repoMeta.panelConfig, window.location.search || "");
        if (res.tab === "system") {
          this._tab = "more";
          this._moreTab = "settings";
          this._sysSubTab = res.sysTab;
          this._preferredEntryId = res.entryId;
        }
      }
    } catch {
      // Ignore
    }
  }

  private _loadDefaults(): void {
    try {
      const raw = localStorage.getItem(STORAGE_DEFAULTS_KEY);
      if (!raw) return;
      const d = JSON.parse(raw) as SavedDefaults;
      if (d.bank !== undefined) this._globalBank = d.bank;
      if (d.assetClass !== undefined) this._globalClass = d.assetClass;
      if (d.range) this._range = d.range;
      if (typeof d.showInternal === "boolean") this._showInternal = d.showInternal;
      if (d.lang === "auto" || d.lang === "de" || d.lang === "en") this._langOverride = d.lang;
      this._hasSavedDefaults = true;
    } catch {
      // Ignore
    }
  }

  private _saveDefaults(): void {
    try {
      localStorage.setItem(
        STORAGE_DEFAULTS_KEY,
        JSON.stringify({ bank: this._globalBank, assetClass: this._globalClass, range: this._range, tab: this._tab, showInternal: this._showInternal, lang: this._langOverride }),
      );
      this._hasSavedDefaults = true;
      this._setToast(tr(this._lang(), "save_default"));
    } catch {
      this._setToast("Storage unavailable", true);
    }
  }

  private _setToast(msg: string, isError = false): void {
    if (this._toastTimer) window.clearTimeout(this._toastTimer);
    this._error = isError ? msg : "";
    this._msg = isError ? "" : msg;
    this._toastTimer = window.setTimeout(() => { this._msg = ""; this._error = ""; }, 4200);
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    this._busy = true;
    this._error = "";
    try {
      const snap = await this.hass.callWS<CopilotSnapshot>({ type: "finance_hub/copilot_snapshot" });
      this._snap = snap;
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
      if (this.hass.callWS) {
        this.hass.callWS<{ hub: any; entries: any[] }>({ type: "finance_hub/get_all_options" }).then((r) => (this._allOptions = r)).catch(() => undefined);
      }
    } catch (err) {
      this._setToast(err instanceof Error ? err.message : String(err), true);
    } finally {
      this._busy = false;
    }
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
    if (!this._globalClass) return true;
    return String(cls || "").toLowerCase() === this._globalClass;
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

  private _renderLogo(name?: string, logoUrl?: string) {
    const label = (name || "?").trim();
    const initials = label.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase() || "?";
    return html`<span class="asset-logo-wrap"><span>${initials}</span>${logoUrl ? html`<img src=${logoUrl} alt="" loading="lazy" style="position:absolute;inset:0;" @error=${(e: Event) => { (e.target as HTMLImageElement).style.display = "none"; }} />` : nothing}</span>`;
  }

  private _renderBankBadge(name?: string) {
    const b = getBankBrand(name);
    return html`<span class="ha-brand-badge" style="background:${b.bg};color:${b.fg};">${b.initials}</span>`;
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
      // Non-fatal
    } finally {
      this._secDetailBusy = false;
    }
  }

  private _openAddBooking(tx?: CopilotSnapshot["transactions"][number]) {
    if (tx) {
      const amt = Number(tx.amount || 0);
      this._txEditId = tx.id || "";
      this._txType = tx.is_internal ? "transfer" : amt >= 0 ? "income" : "expense";
      this._txAmt = String(Math.abs(amt));
      this._txDate = String(tx.date || "").slice(0, 10) || new Date().toISOString().slice(0, 10);
      this._txCat = tx.category || "Other";
      this._txPaymentMethod = String(tx.payment_method || "");
      this._txNote = tx.display_name || tx.applicant_name || "";
    } else {
      this._txEditId = "";
      this._txAmt = "";
      this._txNote = "";
    }
    this._bookingModalOpen = true;
  }

  private async _lookupInformer(query: string) {
    if (!query.trim() || !this.hass) return;
    this._informerBusy = true;
    try {
      const res = await this.hass.callWS<{ results?: Array<Record<string, any>>; detail?: Record<string, any> | null }>({ type: "finance_hub/informer_lookup", query: query.trim() });
      this._informerDetail = res?.detail ?? null;
      this._informerResults = res?.results ?? [];
    } finally {
      this._informerBusy = false;
    }
  }

  private async _loadConfig(entryId?: string): Promise<void> {
    if (!this.hass?.callApi) return;
    this._cfg = { ...this._cfg, loading: true, error: "", savedMsg: "" };
    try {
      const entries = this._cfg.entries?.length ? this._cfg.entries : await this.hass.callApi<any[]>("GET", `config/config_entries/entry?domain=${encodeURIComponent(repoMeta.domain)}`);
      if (!entries.length) { this._cfg = { ...this._cfg, entries: [], flow: null, loading: false }; return; }
      const target = entries.find((e) => e.entry_id === entryId) ?? entries[0];
      const flow = await this.hass.callApi<any>("POST", "config/config_entries/options/flow", { handler: target.entry_id });
      this._cfg = { ...this._cfg, entries, selectedEntryId: target.entry_id, flow, stepHistory: flow?.step_id ? [flow.step_id] : [], values: extractFlowValues(flow), loading: false };
    } catch (err) {
      this._cfg = { ...this._cfg, loading: false, error: err instanceof Error ? err.message : String(err) };
    }
  }

  private async _saveConfig(): Promise<void> {
    const flowId = this._cfg.flow?.flow_id;
    if (!this.hass || !flowId) return;
    this._cfg = { ...this._cfg, saving: true, error: "" };
    try {
      const next = await submitIntegrationOptionsFlow(this.hass as any, flowId, this._cfg.values);
      this._cfg = { ...this._cfg, saving: false, flow: next, values: next.type === "form" ? extractFlowValues(next) : this._cfg.values, savedMsg: next.type === "form" ? "" : "Saved" };
    } catch (err) {
      this._cfg = { ...this._cfg, saving: false, error: err instanceof Error ? err.message : String(err) };
    }
  }

  private async _loadIssues(force = false): Promise<void> {
    if (!force && this._about.issues && Date.now() - this._issuesFetchedAt < 300000) return;
    this._about = { ...this._about, issuesLoading: true };
    try {
      const issues = await fetchOpenGitHubIssues(repoMeta.githubRepo);
      this._issuesFetchedAt = Date.now();
      this._about = { ...this._about, issues, issuesLoading: false };
    } catch (err) {
      this._about = { ...this._about, issuesLoading: false, issuesError: err instanceof Error ? err.message : String(err) };
    }
  }

  private _renderBookingModal() {
    if (!this._bookingModalOpen) return nothing;
    const lang = this._lang();
    return html`
      <div class="pwa-modal-backdrop" @click=${() => (this._bookingModalOpen = false)}>
        <div class="pwa-modal" @click=${(e: Event) => e.stopPropagation()}>
          <div class="card-head">
            <h3 class="card-title">${this._txEditId ? tr(lang, "edit_booking") : tr(lang, "new_booking")}</h3>
            <button type="button" class="sm" @click=${() => (this._bookingModalOpen = false)}>✕</button>
          </div>
          <div class="ha-seg-group" style="margin-bottom:10px;">
            <button type="button" class="ha-seg-btn ${this._txType === "expense" ? "active" : ""}" @click=${() => (this._txType = "expense")}>${tr(lang, "expense_lbl")}</button>
            <button type="button" class="ha-seg-btn ${this._txType === "income" ? "active" : ""}" @click=${() => (this._txType = "income")}>${tr(lang, "income_lbl")}</button>
            <button type="button" class="ha-seg-btn ${this._txType === "transfer" ? "active" : ""}" @click=${() => (this._txType = "transfer")}>${tr(lang, "transfer_lbl")}</button>
          </div>
          <div class="form-stack" style="margin-top:0;">
            <div class="form-grid" style="margin-top:0;">
              <input type="date" .value=${this._txDate} @input=${(e: Event) => (this._txDate = (e.target as HTMLInputElement).value)} />
              <input type="number" step="0.01" placeholder="€" .value=${this._txAmt} @input=${(e: Event) => (this._txAmt = (e.target as HTMLInputElement).value)} />
            </div>
            <input placeholder="Kategorie" .value=${this._txCat} @input=${(e: Event) => (this._txCat = (e.target as HTMLInputElement).value)} />
            <input placeholder="Konto" .value=${this._txAcc} @input=${(e: Event) => (this._txAcc = (e.target as HTMLInputElement).value)} />
            <input placeholder="Notiz / Empfänger" .value=${this._txNote} @input=${(e: Event) => (this._txNote = (e.target as HTMLInputElement).value)} />
            <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:4px;">
              <button type="button" class="sm" @click=${() => (this._bookingModalOpen = false)}>${tr(lang, "cancel")}</button>
              <button type="button" class="primary sm" ?disabled=${this._busy || !this._txAmt}
                @click=${async () => {
                  const ok = await this._callAction({
                    type: "finance_hub/add_manual_transaction",
                    id: this._txEditId,
                    tx_type: this._txType,
                    amount: Number(this._txAmt),
                    date: this._txDate,
                    category: this._txCat,
                    account: this._txAcc,
                    payment_method: this._txPaymentMethod || this._txAcc,
                    note: this._txNote,
                  }, tr(lang, "save_lbl"));
                  if (ok) this._bookingModalOpen = false;
                }}>${tr(lang, "save_lbl")}</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  private _renderDetailModal() {
    const pos = this._detailPos;
    if (!pos) return nothing;
    const lang = this._lang();
    const locale = this._locale();
    const val = Number(pos.market_value ?? pos.value ?? 0);
    const pnl = Number(pos.profit_loss || 0);
    const pct = Number(pos.profit_loss_percent ?? pos.gain_pct ?? 0);
    const yah = this._yahooDetail;
    const pts = (yah?.chart_points ?? []) as Array<{ ts: number; close: number }>;
    const spark = pts.length >= 2 ? (() => {
      const mn = Math.min(...pts.map((x) => x.close));
      const mx = Math.max(...pts.map((x) => x.close));
      const sp = mx - mn || 1;
      const d = pts.map((pt, i) => `${i === 0 ? "M" : "L"}${((i / (pts.length - 1)) * 560).toFixed(1)},${(102 - ((pt.close - mn) / sp) * 90).toFixed(1)}`).join(" ");
      return svg`<svg viewBox="0 0 560 110" style="width:100%;height:110px;display:block;margin:6px 0;"><path d="${d}" fill="none" stroke="${pts[pts.length - 1].close >= pts[0].close ? "var(--pos)" : "var(--neg)"}" stroke-width="2.2" /></svg>`;
    })() : nothing;

    return html`
      <div class="pwa-modal-backdrop" @click=${() => (this._detailPos = null)}>
        <div class="detail-modal" @click=${(e: Event) => e.stopPropagation()}>
          <div class="card-head">
            <div style="display:flex;align-items:center;gap:10px;min-width:0;">
              ${this._renderLogo(pos.display_name || pos.name || pos.isin, pos.logo_url)}
              <div style="min-width:0;">
                <h3 class="card-title">${pos.display_name || pos.name || pos.isin || tr(lang, "detail_title")}</h3>
                <div class="sub">${pos.isin || pos.ticker || "—"} · ${pos.broker || "—"}</div>
              </div>
            </div>
            <button type="button" class="sm" @click=${() => (this._detailPos = null)}>✕</button>
          </div>
          <div class="grid">
            <div class="kpi"><div class="k">${tr(lang, "value")}</div><div class="v privacy-val">${fmtEur(val, 2, locale)}</div></div>
            <div class="kpi"><div class="k">PnL</div><div class="v ${pnl >= 0 ? "pos" : "neg"} privacy-val">${fmtEur(pnl, 2, locale)}</div><div class="v-sub">${fmtPct(pct, true, locale)}</div></div>
          </div>
          <div class="card" style="padding:10px;background:var(--surface-2);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong class="sub">${tr(lang, "price_chart")}</strong>
              <div class="ha-seg-group">
                ${(["1d", "5d", "1mo", "3mo", "1y"] as const).map((r) => html`<button type="button" class="ha-seg-btn ${this._secChartRange === r ? "active" : ""}" @click=${() => this._openSecurityDetail(pos, r)}>${r.toUpperCase()}</button>`)}
              </div>
            </div>
            ${this._secDetailBusy ? html`<div class="sub" style="padding:8px 0;">…</div>` : spark}
            <div style="display:flex;gap:12px;flex-wrap:wrap;margin-top:6px;">
              ${this._informerDetail?.url ? html`<a href=${this._informerDetail.url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : pos.isin ? html`<a href=${`https://www.finanzfluss.de/informer/suche/?q=${pos.isin}`} target="_blank" rel="noopener" class="sub">${tr(lang, "open_finanzfluss")}</a>` : nothing}
              ${yah?.yahoo_url ? html`<a href=${yah.yahoo_url} target="_blank" rel="noopener" class="sub">${tr(lang, "open_yahoo")}</a>` : nothing}
            </div>
          </div>
          <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:10px;">
            <button type="button" class="sm" @click=${() => { this._txSearch = pos.isin || pos.name || ""; this._setTab("cashflow"); this._detailPos = null; }}>${tr(lang, "open_in_bookings")}</button>
            <button type="button" class="primary sm" @click=${() => (this._detailPos = null)}>${tr(lang, "close")}</button>
          </div>
        </div>
      </div>
    `;
  }

  private _renderPwaModal() {
    if (!this._pwaModalOpen) return nothing;
    const lang = this._lang();
    const url = `${window.location.origin}/api/finance_hub/pwa/`;
    return html`
      <div class="pwa-modal-backdrop" @click=${() => (this._pwaModalOpen = false)}>
        <div class="pwa-modal" @click=${(e: Event) => e.stopPropagation()}>
          <div class="card-head">
            <h3 class="card-title">${tr(lang, "pwa_shortcut")}</h3>
            <button type="button" class="sm" @click=${() => (this._pwaModalOpen = false)}>✕</button>
          </div>
          <div class="form-stack">
            <button type="button" class="primary" @click=${async () => {
              if (this._installPrompt) { await this._installPrompt.prompt(); this._installPrompt = null; this._pwaModalOpen = false; }
              else { try { await navigator.clipboard.writeText(url); } catch { /* ignore */ } this._setToast(url); }
            }}>${tr(lang, "pwa_shortcut")}</button>
            <input readonly .value=${url} />
          </div>
        </div>
      </div>
    `;
  }

  render() {
    const lang = this._lang();
    const locale = this._locale();
    const activeFilters = (this._globalBank ? 1 : 0) + (this._globalClass ? 1 : 0);

    const tabs: Array<HaNavItem<TabId>> = [
      { id: "overview", label: tr(lang, "nav_overview"), shortLabel: tr(lang, "nav_overview"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/></svg>` },
      { id: "banking", label: tr(lang, "nav_banking"), shortLabel: tr(lang, "nav_banking"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M20 4H4c-1.11 0-1.99.89-1.99 2L2 18c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V6c0-1.11-.89-2-2-2zm0 14H4v-6h16v6zm0-10H4V6h16v2z"/></svg>` },
      { id: "portfolio", label: tr(lang, "nav_portfolio"), shortLabel: tr(lang, "nav_portfolio"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M11 2v20c-5.07-.5-9-4.79-9-10s3.93-9.5 9-10zm2.03 0v8.99H22c-.47-4.74-4.24-8.52-8.97-8.99zm0 11.01V22c4.74-.47 8.5-4.25 8.97-8.99h-8.97z"/></svg>` },
      { id: "cashflow", label: tr(lang, "nav_cashflow"), shortLabel: tr(lang, "nav_cashflow"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M16 6l2.29 2.29-4.88 4.88-4-4L2 16.59 3.41 18l6-6 4 4 6.3-6.29L22 12V6z"/></svg>` },
      { id: "more", label: tr(lang, "nav_more"), shortLabel: tr(lang, "nav_more"), icon: svg`<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M4 10v7h3v-7H4zm6 0v7h3v-7h-3zM2 22h19v-3H2v3zm14-12v7h3v-7h-3zm-4.5-9L2 6v2h19V6l-9.5-5z"/></svg>` },
    ];

    const brandIcon = svg`<svg width="18" height="18" viewBox="0 0 32 32" fill="none"><polygon points="16,2 29,16 16,30 3,16" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="2.2"/><polyline points="10,20 14,15 17,18 22,11" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

    // Overflow-proof mobile header: MAX 3 icons on the right (Privacy Eye, Search, Menu ⋮)
    const actions = html`
      ${renderPrivacyToggle(
        this._privacyHidden,
        () => { this._privacyHidden = setStoredFaserfPrivacy(!this._privacyHidden, this); },
        this._privacyHidden ? tr(lang, "show_balances") : tr(lang, "hide_balances"),
      )}
      <button type="button" class="ha-icon-btn" title=${tr(lang, "quick_search")} aria-label=${tr(lang, "quick_search")} @click=${() => { this._cmdOpen = true; this._cmdQuery = ""; }}>
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
      </button>
      <button type="button" class="ha-icon-btn ha-desktop-action ${this._filterOpen ? "active" : ""}" title=${tr(lang, "filter")} aria-label=${tr(lang, "filter")} @click=${() => (this._filterOpen = !this._filterOpen)}>
        <svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor"><path d="M10 18h4v-2h-4v2zM3 6v2h18V6H3zm3 7h12v-2H6v2z"/></svg>
        ${activeFilters > 0 ? html`<span class="ha-badge-dot"></span>` : nothing}
      </button>
      <button type="button" class="ha-icon-btn ha-desktop-action" ?disabled=${this._busy} title=${tr(lang, "refresh_data")} aria-label=${tr(lang, "refresh_data")} @click=${() => void this._load()}>
        <svg class=${this._busy ? "ha-spin" : ""} width="19" height="19" viewBox="0 0 24 24" fill="currentColor"><path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>
      </button>
      <div style="position:relative;display:inline-flex;">
        <button type="button" class="ha-icon-btn" title=${tr(lang, "nav_more")} aria-label=${tr(lang, "nav_more")} @click=${() => (this._moreMenuOpen = !this._moreMenuOpen)}>
          <svg width="19" height="19" viewBox="0 0 24 24" fill="currentColor"><path d="M12 8c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm0 2c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2zm0 6c-1.1 0-2 .9-2 2s.9 2 2 2 2-.9 2-2-.9-2-2-2z"/></svg>
          ${activeFilters > 0 ? html`<span class="ha-badge-dot"></span>` : nothing}
        </button>
        ${this._moreMenuOpen
          ? html`
              <div class="ha-overflow-menu">
                <button type="button" class="ha-overflow-item" @click=${() => { this._filterOpen = !this._filterOpen; this._moreMenuOpen = false; }}><span>${tr(lang, "filter")}</span><strong>${activeFilters || ""}</strong></button>
                <button type="button" class="ha-overflow-item" @click=${() => { void this._load(); this._moreMenuOpen = false; }}><span>${tr(lang, "refresh_data")}</span><span>↻</span></button>
                <button type="button" class="ha-overflow-item" @click=${() => { this._langOverride = lang === "de" ? "en" : "de"; this._saveDefaults(); this._moreMenuOpen = false; }}><span>${tr(lang, "lang_auto_tip")}</span><strong>${lang.toUpperCase()}</strong></button>
                <button type="button" class="ha-overflow-item" @click=${() => { this._pwaModalOpen = true; this._moreMenuOpen = false; }}><span>${tr(lang, "pwa_shortcut")}</span><span>↗</span></button>
                <button type="button" class="ha-overflow-item" @click=${() => this._setTab("more", "settings")}><span>${tr(lang, "more_settings")}</span><span>›</span></button>
              </div>
            `
          : nothing}
      </div>
    `;

    const cmdItems: CommandPaletteItem[] = [
      ...tabs.map((t) => ({ id: `t-${t.id}`, group: "Views", title: t.label, run: () => this._setTab(t.id) })),
      { id: "a-bk", group: "Actions", title: tr(lang, "new_booking"), run: () => this._openAddBooking() },
      { id: "a-pr", group: "Actions", title: this._privacyHidden ? tr(lang, "show_balances") : tr(lang, "hide_balances"), run: () => { this._privacyHidden = setStoredFaserfPrivacy(!this._privacyHidden, this); } },
      { id: "a-sy", group: "Actions", title: tr(lang, "sync_now"), run: () => void this._callAction({ type: "finance_hub/sync_now" }, tr(lang, "sync_now")) },
      ...((this._snap?.portfolio?.all_positions ?? []).slice(0, 35).map((pos) => ({
        id: `pos-${pos.isin || pos.name}`,
        group: tr(lang, "holdings"),
        title: String(pos.display_name || pos.name || pos.isin || ""),
        subtitle: `${pos.broker || ""} ${pos.isin || ""}`.trim(),
        rightText: fmtEur(pos.market_value ?? pos.value ?? 0, 0, locale),
        run: () => { this._setTab("portfolio"); void this._openSecurityDetail(pos); },
      }))),
    ];

    const titleMap: Record<TabId, string> = {
      overview: tr(lang, "app_title"),
      banking: tr(lang, "nav_banking"),
      portfolio: tr(lang, "nav_portfolio"),
      cashflow: tr(lang, "nav_cashflow"),
      more: tr(lang, "nav_more"),
    };

    const viewCtx: PanelViewContext | null = this._snap ? {
      snap: this._snap,
      lang,
      locale,
      userName: this.hass?.user?.name,
      busy: this._busy,
      range: this._range,
      perfRange: this._perfRange,
      hoverIdx: this._hoverIdx,
      twrorHoverIdx: this._twrorHoverIdx,
      chartSeries: this._chartSeries,
      allocDonutIdx: this._allocDonutIdx,
      catDonutIdx: this._catDonutIdx,
      barMonthIdx: this._barMonthIdx,
      barRange: this._barRange,
      globalBank: this._globalBank,
      globalClass: this._globalClass,
      xrayDim: this._xrayDim,
      posSearch: this._posSearch,
      sortKey: this._sortKey,
      sortAsc: this._sortAsc,
      moversRange: this._moversRange,
      breakdownEnabled: this._breakdownEnabled,
      tagId: this._tagId,
      tagVal: this._tagVal,
      bookingSearch: this._bookingSearch,
      informerQuery: this._informerQuery,
      informerBusy: this._informerBusy,
      informerDetail: this._informerDetail,
      informerResults: this._informerResults,
      txSearch: this._txSearch,
      showInternal: this._showInternal,
      onlyUnreviewed: this._onlyUnreviewed,
      txSourceFilter: this._txSourceFilter,
      txPayFilter: this._txPayFilter,
      statsMode: this._statsMode,
      statsScope: this._statsScope,
      statsYear: this._statsYear,
      ledgerMonth: this._ledgerMonth,
      ledgerDailyView: this._ledgerDailyView,
      budgetCat: this._budgetCat,
      budgetLimit: this._budgetLimit,
      rulePat: this._rulePat,
      ruleCat: this._ruleCat,
      recName: this._recName,
      recAmt: this._recAmt,
      recCadence: this._recCadence,
      recStart: this._recStart,
      stsEditOpen: this._stsEditOpen,
      stsSalaryDay: this._stsSalaryDay,
      stsIncomeOverride: this._stsIncomeOverride,
      moreTab: this._moreTab,
      sysSubTab: this._sysSubTab,
      editingRateKey: this._editingRateKey,
      editingRateVal: this._editingRateVal,
      goalName: this._goalName,
      goalTarget: this._goalTarget,
      simMonthly: this._simMonthly,
      simReturn: this._simReturn,
      simYears: this._simYears,
      simAutoMonths: this._simAutoMonths,
      maId: this._maId,
      maName: this._maName,
      maBal: this._maBal,
      maType: this._maType,
      maIban: this._maIban,
      maRate: this._maRate,
      impAcc: this._impAcc,
      impSrc: this._impSrc,
      impContent: this._impContent,
      mmImportPrompt: this._mmImportPrompt,
      trPhone: this._trPhone,
      trPin: this._trPin,
      trCode: this._trCode,
      trProcessId: this._trProcessId,
      trAction: this._trAction,
      trCookie: this._trCookie,
      trRefresh: this._trRefresh,
      bankingAcc: this._bankingAcc,
      allOptions: this._allOptions,
      expandedEntryId: this._expandedEntryId,
      hubMariaPw: this._hubMariaPw,
      hubDestatisTok: this._hubDestatisTok,
      configContent: renderConfigView(
        repoMeta.domain,
        this._cfg,
        (k, v) => {
          const nextValues = { ...this._cfg.values, [k]: v };
          this._cfg = { ...this._cfg, values: nextValues, dirty: isFlowDirty(this._cfg.initialValues, nextValues) };
        },
        () => void this._saveConfig(),
        (eid) => void this._loadConfig(eid),
        this,
        {
          meta: repoMeta,
          hass: this.hass as any,
          locale: (this.hass as any)?.locale?.language?.toLowerCase().startsWith("de") || (this.hass as any)?.language?.toLowerCase().startsWith("de") ? "de" : "en",
          onBackStep: () => void this._loadConfig(this._cfg.selectedEntryId),
          onReloadEntry: (eid) => void (this.hass && reloadIntegrationConfigEntry(this.hass as any, eid).then(() => this._loadConfig(eid))),
          onOpenReadme: (secId) => { this._sysSubTab = "about"; this._about = { ...this._about, subTab: "readme", readmeSectionId: secId }; },
          onNavigateHa: (path) => navigateToHaPath(path),
          onCopyDeepLink: (url) => { void navigator.clipboard?.writeText(url); },
        },
      ),
      aboutContent: renderAboutView(
        repoMeta,
        this._about,
        (patch) => {
          this._about = { ...this._about, ...patch };
          syncPanelUrl({ tab: "system", sysTab: "about", aboutSubTab: this._about.subTab, readmeSectionId: this._about.readmeSectionId });
          if (patch.subTab === "issues" && !this._about.issues && !this._about.issuesLoading) void this._loadIssues();
        },
        () => void this._loadIssues(true),
        {
          locale: (this.hass as any)?.locale?.language?.toLowerCase().startsWith("de") || (this.hass as any)?.language?.toLowerCase().startsWith("de") ? "de" : "en",
          onNavigateHa: (path) => navigateToHaPath(path),
          onCopyText: (text) => { void navigator.clipboard?.writeText(text); },
          onOpenSettings: () => { this._sysSubTab = "config"; },
        },
      ),
      setTab: (t, sub) => this._setTab(t, sub),
      setState: (patch) => { Object.assign(this, patch); },
      callAction: (payload, okMsg) => this._callAction(payload, okMsg),
      openSecurityDetail: (pos) => void this._openSecurityDetail(pos),
      openAddBooking: (tx) => this._openAddBooking(tx),
      openXrayDrilldown: (title, items) => (this._xrayDrilldown = { title, items }),
      lookupInformer: (q) => void this._lookupInformer(q),
      renderLogo: (n, u) => this._renderLogo(n, u),
      renderBankBadge: (n) => this._renderBankBadge(n),
      matchesBank: (n) => this._matchesBank(n),
      matchesClass: (c) => this._matchesClass(c),
      allBanks: () => this._allBanks(),
      availableHistoryDays: () => this._availableHistoryDays(),
      isRangeAvailable: (r, d) => this._isRangeAvailable(r, d),
      toggleLang: () => { this._langOverride = lang === "de" ? "en" : "de"; this._saveDefaults(); },
      triggerPwa: () => (this._pwaModalOpen = true),
      shiftLedgerMonth: (delta) => {
        const [y, m] = this._ledgerMonth.split("-").map(Number);
        const dt = new Date(y, m - 1 + delta, 1);
        this._ledgerMonth = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
        this._statsYear = String(dt.getFullYear());
      },
      runMmImport: async (dryRun) => {
        if (!this.hass) return;
        this._busy = true;
        try {
          const res = await this.hass.callWS<any>({ type: "finance_hub/import_from_moneymanager", dry_run: dryRun });
          this._mmImportPrompt = { imported: res.imported, skipped: res.skipped_duplicates, years: res.years || [], dryRun, hasEntry: Boolean(res.has_mm_entry) };
          if (!dryRun) await this._load();
        } finally {
          this._busy = false;
        }
      },
      exportMmTsv: async () => {
        if (!this.hass) return;
        const res = await this.hass.callWS<any>({ type: "finance_hub/export_to_moneymanager", mode: "tsv", dry_run: false });
        const blob = new Blob([res.tsv || ""], { type: "text/tab-separated-values;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "kassenbuch-export.tsv";
        a.click();
        URL.revokeObjectURL(a.href);
      },
      startTrLogin: async () => {
        if (!this.hass) return;
        this._busy = true;
        try {
          const res = await this.hass.callWS<{ process_id: string; required_action: string }>({ type: "finance_hub/tr_login_init", phone_number: this._trPhone, pin: this._trPin });
          this._trProcessId = res.process_id;
          this._trAction = res.required_action;
        } catch (err) {
          this._setToast(err instanceof Error ? err.message : String(err), true);
        } finally {
          this._busy = false;
        }
      },
      saveConfigEntry: (eid, opts, label) => void this._callAction({ type: "finance_hub/update_entry_options", entry_id: eid, options: opts }, label),
    } : null;

    return html`
      ${renderHaTopBar({
        host: this,
        title: titleMap[this._tab],
        icon: brandIcon,
        actions,
        standalone: this.standalone,
        showBack: Boolean(this._bankingAcc),
        onBack: () => (this._bankingAcc = null),
      })}
      <div class="ha-content">
        ${this._snap && (this._filterOpen || activeFilters > 0)
          ? html`
              <div class="filter-bar">
                <div class="filter-group">
                  <select .value=${this._globalBank} @change=${(e: Event) => (this._globalBank = (e.target as HTMLSelectElement).value)}>
                    <option value="">${tr(lang, "all_banks")}</option>
                    ${this._allBanks().map((b) => html`<option value=${b}>${b}</option>`)}
                  </select>
                  <select .value=${this._globalClass} @change=${(e: Event) => (this._globalClass = (e.target as HTMLSelectElement).value)}>
                    <option value="">${tr(lang, "all_classes")}</option>
                    <option value="etf">ETFs</option>
                    <option value="stock">${tr(lang, "stocks_lbl")}</option>
                    <option value="crypto">${tr(lang, "crypto_lbl")}</option>
                    <option value="cash">${tr(lang, "cash_lbl")}</option>
                  </select>
                </div>
                <div class="filter-group">
                  <button type="button" class="sm" @click=${() => { this._globalBank = ""; this._globalClass = ""; }}>${tr(lang, "reset_filter")}</button>
                  <button type="button" class="sm" @click=${() => (this._filterOpen = false)}>${tr(lang, "done")}</button>
                </div>
              </div>
            `
          : nothing}
        ${!viewCtx
          ? this._busy
            ? html`<div class="ha-tab-enter">${renderSkeletonCards(4, 92)}${renderSkeletonRows(3, 110)}</div>`
            : html`<div class="card"><div class="empty">${tr(lang, "waiting_ha")}</div></div>`
          : html`<div class="ha-tab-enter">${this._tab === "overview"
              ? renderOverviewView(viewCtx)
              : this._tab === "banking"
                ? renderBankingView(viewCtx)
                : this._tab === "portfolio"
                  ? renderPortfolioView(viewCtx)
                  : this._tab === "cashflow"
                    ? renderCashflowView(viewCtx)
                    : renderMoreView(viewCtx)}</div>`}
      </div>
      ${renderHaNav(tabs, this._tab, (id) => this._setTab(id), tr(lang, "app_title"))}
      ${this._renderBookingModal()}
      ${this._renderDetailModal()}
      ${this._renderPwaModal()}
      ${renderBottomSheet({
        open: Boolean(this._xrayDrilldown),
        title: this._xrayDrilldown?.title ?? "",
        subtitle: `${this._xrayDrilldown?.items.length ?? 0}`,
        onClose: () => (this._xrayDrilldown = null),
        body: html`
          ${(this._xrayDrilldown?.items ?? []).map((it) => html`
            <div class="row-item">
              <span><strong>${it.name || it.isin || "—"}</strong>${it.isin ? html`<div class="sub">${it.isin}</div>` : nothing}</span>
              <strong class="faserf-num privacy-val">${it.value != null ? fmtEur(it.value, 2, locale) : "—"}</strong>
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
      ${this._error || this._msg
        ? html`<div class="ha-toast ${this._error ? "err" : "ok"}" role="status"><span>${this._error || this._msg}</span><button type="button" class="sm" @click=${() => { this._error = ""; this._msg = ""; }}>✕</button></div>`
        : nothing}
    `;
  }
}
