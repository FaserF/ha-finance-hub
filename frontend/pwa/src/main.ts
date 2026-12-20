import { createStandaloneHass } from "@faserf/ha-ui";
import "../../panel/src/index";

async function bootstrapStandalonePwa(): Promise<void> {
  const hass = createStandaloneHass({
    rpcUrl: "/api/finance_hub/pwa/rpc",
    sessionUrl: "/api/finance_hub/pwa/session",
    authRedirectUrl: "/oauth2/start",
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
        // Fallback if served directly under HA subpath without subdomain rewrite
        navigator.serviceWorker.register("/api/finance_hub/pwa/sw.js", { scope: "/api/finance_hub/pwa/" }).catch(() => undefined);
      });
    });
  }

  await hass.loadSession().catch(() => null);
  const el = document.querySelector("finance-hub-panel") as (HTMLElement & { hass?: unknown; standalone?: boolean }) | null;
  if (el) {
    el.standalone = true;
    el.hass = hass;
  }
}

void bootstrapStandalonePwa();
