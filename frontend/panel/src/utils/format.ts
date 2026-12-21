import type { Lang } from "../i18n";

export const fmtEur = (n: number | undefined | null, decimals = 0, locale = "de-DE"): string =>
  new Intl.NumberFormat(locale || "de-DE", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(Number(n || 0));

export const fmtPct = (n: number | undefined | null, signed = true, locale = "de-DE"): string => {
  const v = Number(n || 0);
  const sign = signed && v > 0 ? "+" : "";
  const formatted = new Intl.NumberFormat(locale || "de-DE", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(v);
  return `${sign}${formatted}${locale.startsWith("de") ? " %" : "%"}`;
};

export const fmtDate = (iso: string | undefined | null, locale = "de-DE"): string => {
  if (!iso) return "—";
  const raw = String(iso).slice(0, 10);
  const parts = raw.split("-");
  if (parts.length !== 3) return raw;
  const dt = new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  if (Number.isNaN(dt.getTime())) return raw;
  return new Intl.DateTimeFormat(locale || "de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).format(dt);
};

export const fmtCompactEur = (n: number, locale = "de-DE"): string => {
  const abs = Math.abs(n);
  const dec = locale.startsWith("de") ? "," : ".";
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2).replace(".", dec)}M €`;
  if (abs >= 1_000) return `${(n / 1_000).toFixed(abs >= 100_000 ? 0 : 1).replace(".", dec)}k €`;
  return `${Math.round(n)} €`;
};

export interface BankBrand {
  initials: string;
  bg: string;
  fg: string;
}

export function getBankBrand(rawName?: string | null): BankBrand {
  const low = String(rawName || "").toLowerCase();
  if (low.includes("ing")) return { initials: "ING", bg: "#ff6200", fg: "#ffffff" };
  if (low.includes("trade republic")) return { initials: "TR", bg: "#18181b", fg: "#ffffff" };
  if (low.includes("revolut")) return { initials: "R", bg: "#0075eb", fg: "#ffffff" };
  if (low.includes("paypal")) return { initials: "PP", bg: "#0070ba", fg: "#ffffff" };
  if (low.includes("trading 212") || low.includes("trading212")) return { initials: "T212", bg: "#00a7e1", fg: "#ffffff" };
  if (low.includes("finanzfluss")) return { initials: "FF", bg: "#2563eb", fg: "#ffffff" };
  if (low.includes("alpaca")) return { initials: "AL", bg: "#d97706", fg: "#ffffff" };
  if (low.includes("dkb")) return { initials: "DKB", bg: "#0069b4", fg: "#ffffff" };
  if (low.includes("c24")) return { initials: "C24", bg: "#0055ff", fg: "#ffffff" };
  if (low.includes("n26")) return { initials: "N26", bg: "#36a18b", fg: "#ffffff" };
  if (low.includes("sparkasse")) return { initials: "S", bg: "#ee0000", fg: "#ffffff" };
  if (low.includes("scalable")) return { initials: "SC", bg: "#0f172a", fg: "#f8fafc" };
  const parts = String(rawName || "?").trim().split(/\s+/).filter(Boolean);
  const initials = (parts.slice(0, 2).map((w) => w[0] || "").join("") || "?").toUpperCase();
  return { initials, bg: "color-mix(in srgb, var(--accent) 22%, var(--surface-2))", fg: "var(--accent)" };
}

export function formatAccountCategory(cat: string | undefined | null, lang: Lang): string {
  const low = String(cat || "").toLowerCase();
  if (lang === "en") {
    if (low === "girokonto") return "Checking";
    if (low === "tagesgeld") return "Savings";
    if (low === "festgeld") return "Term Deposit";
    if (low === "verrechnungskonto") return "Broker Cash";
    if (low === "depot") return "Depot";
    if (low === "cash") return "Cash";
    return cat ? String(cat) : "Account";
  }
  if (low === "girokonto") return "Girokonto";
  if (low === "tagesgeld") return "Tagesgeld";
  if (low === "festgeld") return "Festgeld";
  if (low === "verrechnungskonto") return "Verrechnungskonto";
  if (low === "depot") return "Depot";
  if (low === "cash") return "Bargeld";
  return cat ? String(cat) : "Konto";
}

export function getGreeting(lang: Lang, userName?: string | null): string {
  const hour = new Date().getHours();
  const cleanName = String(userName || "").trim().split(/\s+/)[0] || "";
  const suffix = cleanName ? `, ${cleanName}` : "";
  if (lang === "en") {
    if (hour < 11) return `Good morning${suffix}`;
    if (hour < 18) return `Good day${suffix}`;
    return `Good evening${suffix}`;
  }
  if (hour < 11) return `Guten Morgen${suffix}`;
  if (hour < 18) return `Guten Tag${suffix}`;
  return `Guten Abend${suffix}`;
}

export function formatRangeLabel(range: string, lang: Lang): string {
  if (lang === "de") {
    if (range === "7D") return "7T";
    if (range === "30D") return "30T";
    if (range === "90D") return "90T";
    if (range === "1Y") return "1J";
    if (range === "1D") return "1T";
  }
  return range;
}

export const fmtRangeLabel = formatRangeLabel;
