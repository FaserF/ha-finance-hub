import { createStandaloneHass } from "@faserf/ha-ui";
import { NetworkSupervisor, registerFaserfSW, SW_NEED_REFRESH_EVENT } from "@faserf/pwa-core";
import "../../panel/src/index";

function showBanner(message: string, actionLabel?: string, onAction?: () => void): void {
  let bar = document.getElementById("fh-pwa-banner");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "fh-pwa-banner";
    bar.setAttribute("role", "status");
    bar.setAttribute("aria-live", "polite");
    bar.style.cssText =
      "position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:9999;display:flex;align-items:center;gap:10px;padding:10px 14px;border-radius:12px;background:var(--faserf-surface-elevated,#1e293b);color:var(--faserf-text,#f8fafc);border:1px solid var(--faserf-border,rgba(255,255,255,.15));box-shadow:0 8px 24px rgba(0,0,0,.3);font:600 0.85rem/1.3 system-ui,sans-serif;max-width:calc(100vw - 24px);";
    document.body.appendChild(bar);
  }
  bar.textContent = "";
  const span = document.createElement("span");
  span.textContent = message;
  bar.appendChild(span);
  if (actionLabel && onAction) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = actionLabel;
    btn.style.cssText =
      "padding:4px 10px;border-radius:8px;border:none;background:#03a9f4;color:#fff;font-weight:700;cursor:pointer;";
    btn.addEventListener("click", onAction);
    bar.appendChild(btn);
  }
}

async function bootstrapStandalonePwa(): Promise<void> {
  const isDe = (navigator.language || "").toLowerCase().startsWith("de");
  const hass = createStandaloneHass({
    rpcUrl: "/api/finance_hub/pwa/rpc",
    sessionUrl: "/api/finance_hub/pwa/session",
  });

  const net = new NetworkSupervisor();
  net.subscribe((snap) => {
    if (snap.status === "offline") {
      showBanner(isDe ? "Offline — gespeicherte Daten angezeigt." : "Offline — cached data shown.");
    } else {
      document.getElementById("fh-pwa-banner")?.remove();
    }
  });

  registerFaserfSW({
    swUrl: "/api/finance_hub/static/pwa/sw.js",
    scope: "/api/finance_hub/static/pwa/",
    onNeedRefresh: (detail) => {
      showBanner(
        isDe ? "Update verfügbar" : "Update available",
        isDe ? "Neu laden" : "Reload",
        () => {
          void detail.update();
        },
      );
    },
  });
  void SW_NEED_REFRESH_EVENT;

  try {
    await hass.loadSession();
  } catch (err) {
    const msg = err instanceof Error ? err.message : (isDe ? "Sitzung nicht verfügbar" : "Session unavailable");
    showBanner(
      isDe ? `Anmeldung erforderlich (${msg})` : `Sign-in required (${msg})`,
      isDe ? "Neu versuchen" : "Retry",
      () => {
        window.location.reload();
      },
    );
  }

  const el = document.querySelector("finance-hub-panel") as (HTMLElement & { hass?: unknown; standalone?: boolean }) | null;
  if (el) {
    el.standalone = true;
    el.hass = hass;
  }
}

void bootstrapStandalonePwa();
