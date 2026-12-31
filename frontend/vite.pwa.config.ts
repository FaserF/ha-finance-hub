import { defineHaPanelConfig } from "@faserf/toolchain/vite/ha-panel";

export default defineHaPanelConfig({
  domain: "finance_hub",
  kind: "panel",
  entry: "pwa/src/main.ts",
  outDir: "../custom_components/finance_hub/static/pwa",
  fileName: "finance-hub-pwa.js",
  extra: {
    publicDir: "pwa/public",
  },
});
