import { resolveInitialPanelRoute } from "@faserf/ha-ui";
import repoMeta from "virtual:ha-repo-meta";
import type { ChartRange } from "./charts";
import type { Lang } from "./i18n";
import type { MoreSubTab, TabId } from "./views/types";

export const STORAGE_DEFAULTS_KEY = "finance_hub_copilot_defaults_v1";

export interface SavedDefaults {
  bank?: string;
  assetClass?: string;
  range?: ChartRange;
  tab?: TabId;
  showInternal?: boolean;
  lang?: "auto" | Lang;
}

export function loadSavedDefaults(): SavedDefaults | null {
  try {
    const raw = localStorage.getItem(STORAGE_DEFAULTS_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as SavedDefaults;
  } catch {
    return null;
  }
}

export function saveDefaultsToStorage(defaults: SavedDefaults): boolean {
  try {
    localStorage.setItem(STORAGE_DEFAULTS_KEY, JSON.stringify(defaults));
    return true;
  } catch {
    return false;
  }
}

export function syncLocationUrl(tab: TabId, moreTab: MoreSubTab, sub?: string, bank?: string): void {
  try {
    const url = new URL(window.location.href);
    const p = url.searchParams;
    if (tab === "overview") p.delete("tab");
    else p.set("tab", tab === "more" && moreTab === "settings" ? "settings" : tab);
    if (sub && sub !== "overview" && sub !== "transactions") p.set("sub", sub);
    else p.delete("sub");
    if (bank) p.set("bank", bank);
    else p.delete("bank");
    const next = `${url.pathname}${p.toString() ? `?${p.toString()}` : ""}${url.hash}`;
    if (next !== `${window.location.pathname}${window.location.search}${window.location.hash}`) {
      window.history.replaceState(window.history.state, "", next);
    }
  } catch {
    // Ignore
  }
}

export interface RouteResolution {
  globalBank?: string;
  tab?: TabId;
  moreTab?: MoreSubTab;
  sub?: string;
  sysSubTab?: "config" | "about";
  preferredEntryId?: string;
}

export function resolveRouteState(isInitial: boolean): RouteResolution {
  const res: RouteResolution = {};
  try {
    const params = new URLSearchParams(window.location.search || "");
    const tab = (params.get("tab") || params.get("view") || "").toLowerCase();
    const bank = params.get("bank");
    const sub = params.get("sub");
    if (bank) res.globalBank = bank;
    if (sub) res.sub = sub;
    if (params.get("config_entry") || tab === "settings" || tab === "config") {
      res.tab = "more";
      res.moreTab = "settings";
      res.sysSubTab = "config";
      res.preferredEntryId = params.get("config_entry") || undefined;
    } else if (tab === "about") {
      res.tab = "more";
      res.moreTab = "settings";
      res.sysSubTab = "about";
    } else if (tab === "cash") {
      res.tab = "more";
      res.moreTab = "interest";
    } else if (tab === "accounts") {
      res.tab = "more";
      res.moreTab = "connections";
    } else if (tab === "moneymanager" || tab === "ledger" || tab === "haushaltsbuch") {
      res.tab = "more";
      res.moreTab = "moneymanager";
    } else if (["overview", "banking", "portfolio", "cashflow", "more"].includes(tab)) {
      res.tab = tab as TabId;
    } else if (isInitial) {
      const init = resolveInitialPanelRoute(repoMeta.panelConfig, window.location.search || "");
      if (init.tab === "system") {
        res.tab = "more";
        res.moreTab = "settings";
        res.sysSubTab = init.sysTab;
        res.preferredEntryId = init.entryId;
      }
    }
  } catch {
    // Ignore
  }
  return res;
}
