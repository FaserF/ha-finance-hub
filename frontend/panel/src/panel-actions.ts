import { extractFlowValues, fetchOpenGitHubIssues, submitIntegrationOptionsFlow } from "@faserf/ha-ui";
import repoMeta from "virtual:ha-repo-meta";
import type { PositionItem } from "../../types";

export async function openSecurityDetailAction(
  host: any,
  pos: PositionItem,
  range?: "1d" | "5d" | "1mo" | "3mo" | "1y",
): Promise<void> {
  host._detailPos = pos;
  const rng = range ?? host._secChartRange;
  host._secChartRange = rng;
  if (!host.hass) return;
  host._secDetailBusy = true;
  try {
    const res = await host.hass.callWS({
      type: "finance_hub/security_detail",
      query: pos.isin || pos.ticker || pos.name || "",
      isin: pos.isin || "",
      range: rng,
    });
    host._informerDetail = res?.informer?.detail ?? res?.informer ?? null;
    host._yahooDetail = res?.yahoo ?? null;
  } catch {
    /* non-fatal */
  } finally {
    host._secDetailBusy = false;
  }
}

export async function lookupInformerAction(host: any, query: string): Promise<void> {
  if (!query.trim() || !host.hass) return;
  host._informerBusy = true;
  try {
    const res = await host.hass.callWS({
      type: "finance_hub/informer_lookup",
      query: query.trim(),
    });
    host._informerDetail = res?.detail ?? null;
    host._informerResults = res?.results ?? [];
  } finally {
    host._informerBusy = false;
  }
}

export async function loadConfigAction(host: any, entryId?: string): Promise<void> {
  host._cfg = { ...host._cfg, loading: true, error: "", savedMsg: "" };
  try {
    if (!host.hass?.callApi) {
      if (host.hass?.callWS) {
        const res = await host.hass.callWS({ type: "finance_hub/get_all_options" });
        const entries = (res?.entries ?? []) as Array<Record<string, any>>;
        host._allOptions = res;
        host._cfg = {
          ...host._cfg,
          entries,
          selectedEntryId: entryId || entries[0]?.entry_id || "",
          values: res?.hub?.options ?? {},
          initialValues: res?.hub?.options ?? {},
          loading: false,
        };
      } else {
        host._cfg = { ...host._cfg, loading: false };
      }
      return;
    }
    const entries = host._cfg.entries?.length
      ? host._cfg.entries
      : await host.hass.callApi("GET", `config/config_entries/entry?domain=${encodeURIComponent(repoMeta.domain)}`);
    if (!entries.length) {
      host._cfg = { ...host._cfg, entries: [], flow: null, loading: false };
      return;
    }
    const target = entries.find((e: any) => e.entry_id === entryId) ?? entries[0];
    const flow = await host.hass.callApi("POST", "config/config_entries/options/flow", { handler: target.entry_id });
    const vals = extractFlowValues(flow);
    host._cfg = {
      ...host._cfg,
      entries,
      selectedEntryId: target.entry_id,
      flow,
      stepHistory: flow?.step_id ? [flow.step_id] : [],
      values: vals,
      initialValues: { ...vals },
      loading: false,
    };
  } catch (err) {
    host._cfg = { ...host._cfg, loading: false, error: err instanceof Error ? err.message : String(err) };
  }
}

export async function saveConfigAction(host: any): Promise<void> {
  const flowId = host._cfg.flow?.flow_id;
  if (!host.hass || !flowId) return;
  host._cfg = { ...host._cfg, saving: true, error: "" };
  try {
    const next = await submitIntegrationOptionsFlow(host.hass as any, flowId, host._cfg.values);
    host._cfg = {
      ...host._cfg,
      saving: false,
      flow: next,
      values: next.type === "form" ? extractFlowValues(next) : host._cfg.values,
      savedMsg: next.type === "form" ? "" : "Saved",
    };
  } catch (err) {
    host._cfg = { ...host._cfg, saving: false, error: err instanceof Error ? err.message : String(err) };
  }
}

export async function loadIssuesAction(host: any, force = false): Promise<void> {
  if (!force && host._about.issues && Date.now() - host._issuesFetchedAt < 300000) return;
  host._about = { ...host._about, issuesLoading: true };
  try {
    const issues = await fetchOpenGitHubIssues(repoMeta.githubRepo);
    host._issuesFetchedAt = Date.now();
    host._about = { ...host._about, issues, issuesLoading: false };
  } catch (err) {
    host._about = { ...host._about, issuesLoading: false, issuesError: err instanceof Error ? err.message : String(err) };
  }
}

export async function runMmImportAction(host: any, dryRun: boolean): Promise<void> {
  if (!host.hass) return;
  host._busy = true;
  try {
    const res = await host.hass.callWS({ type: "finance_hub/import_from_moneymanager", dry_run: dryRun });
    host._mmImportPrompt = {
      imported: res.imported,
      skipped: res.skipped_duplicates,
      years: res.years || [],
      dryRun,
      hasEntry: Boolean(res.has_mm_entry),
    };
    if (!dryRun) await host._load();
  } finally {
    host._busy = false;
  }
}

export async function exportMmTsvAction(host: any): Promise<void> {
  if (!host.hass) return;
  const res = await host.hass.callWS({ type: "finance_hub/export_to_moneymanager", mode: "tsv", dry_run: false });
  const blob = new Blob([res.tsv || ""], { type: "text/tab-separated-values;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "kassenbuch-export.tsv";
  a.click();
  URL.revokeObjectURL(a.href);
}

export async function startTrLoginAction(host: any): Promise<void> {
  if (!host.hass) return;
  host._busy = true;
  try {
    const res = await host.hass.callWS({
      type: "finance_hub/tr_login_init",
      phone_number: host._trPhone,
      pin: host._trPin,
    });
    host._trProcessId = res.process_id;
    host._trAction = res.required_action;
  } catch (err) {
    host._setToast(err instanceof Error ? err.message : String(err), true);
  } finally {
    host._busy = false;
  }
}

export async function loadTrQrAction(host: any, forceRefresh = false): Promise<void> {
  if (!host.hass) return;
  host._busy = true;
  host._trQrMsg = "";
  try {
    const res = await host.hass.callWS({
      type: "finance_hub/tr_qr_code",
      force_refresh: forceRefresh,
    });
    host._trAddonDetected = Boolean(res?.addon_detected);
    if (res?.is_logged_in) {
      host._trQrCode = "";
      host._trQrMsg = "OK";
      await host._load();
      return;
    }
    if (res?.success && res?.qr_code) {
      host._trQrCode = String(res.qr_code);
      return;
    }
    host._trQrCode = "";
    host._trQrMsg = String(res?.message || res?.error || "");
  } catch (err) {
    host._trQrMsg = err instanceof Error ? err.message : String(err);
  } finally {
    host._busy = false;
  }
}
