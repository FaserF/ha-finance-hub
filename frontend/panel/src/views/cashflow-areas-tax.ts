import { html, nothing, type TemplateResult } from "lit";
import { tr } from "../i18n";
import { fmtEur } from "../utils/format";
import type { PanelViewContext } from "./types";

export function renderCashflowAreasView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const data = (snap.life_areas ?? {}) as Record<string, any>;
  const areas = (data.areas ?? []) as Array<Record<string, any>>;
  const presets = (data.presets ?? []) as Array<Record<string, any>>;
  return html`
    ${presets.length
      ? html`
          <div class="card">
            <div class="card-head"><h3 class="card-title">${tr(lang, "areas_presets")}</h3></div>
            <div class="chip-strip">
              ${presets.map(
                (p) => html`<button type="button" class="sm" ?disabled=${ctx.busy}
                  @click=${() => void ctx.callAction({ type: "finance_hub/life_area_upsert", name: p.name, emoji: p.emoji, categories: p.categories, contract_keys: p.contract_keys }, p.name)}>
                  ${p.emoji} ${p.name} +
                </button>`,
              )}
            </div>
          </div>
        `
      : nothing}
    ${areas.length
      ? areas.map(
          (a) => html`
            <div class="card">
              <div class="card-head">
                <h3 class="card-title">${a.emoji || "📌"} ${a.name}</h3>
                <button type="button" class="sm" @click=${() => void ctx.callAction({ type: "finance_hub/life_area_delete", area_id: a.id }, tr(lang, "cancel"))}>✕</button>
              </div>
              <div class="grid" style="grid-template-columns:repeat(2,minmax(0,1fr));margin-bottom:8px;">
                <div class="kpi"><div class="k">${tr(lang, "areas_avg_mo")}</div><div class="v privacy-val">${fmtEur(a.monthly_avg ?? 0, 2, locale)}</div></div>
                <div class="kpi"><div class="k">${tr(lang, "areas_fixed_mo")}</div><div class="v privacy-val">${fmtEur(a.fixed_monthly ?? 0, 2, locale)}</div></div>
              </div>
              ${(a.breakdown ?? []).slice(0, 6).map(
                (it: Record<string, any>) => html`
                  <div class="row-item">
                    <span>${it.name} <span class="sub">(${it.count}×)</span></span>
                    <strong class="privacy-val">${fmtEur(it.monthly_avg ?? 0, 2, locale)}/mo</strong>
                  </div>
                `,
              )}
            </div>
          `,
        )
      : html`<div class="card"><div class="empty">${tr(lang, "no_data")}</div></div>`}
  `;
}

export function renderCashflowTaxView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale, uiState, setUiState } = ctx;
  const tax = (snap.tax_summary ?? {}) as Record<string, any>;
  const years = (tax.years ?? []) as string[];
  const selYear = String(uiState.taxYear || years[0] || new Date().getFullYear());
  const cur = (tax.by_year?.[selYear] ?? {}) as Record<string, { total?: number; items?: Array<Record<string, any>> }>;
  const groups = ["donations", "memberships", "insurances", "tax_payments"] as const;
  return html`
    <div class="card-head" style="margin-bottom:10px;">
      <div class="ha-seg-group">
        ${years.map((y) => html`<button type="button" class="ha-seg-btn ${selYear === y ? "active" : ""}" @click=${() => setUiState({ taxYear: y })}>${y}</button>`)}
      </div>
      <span class="sub">${tr(lang, "tax_disclaimer")}</span>
    </div>
    ${groups.map((g) => {
      const grp = cur[g] ?? { total: 0, items: [] };
      return html`
        <div class="card">
          <div class="card-head">
            <h3 class="card-title">${tr(lang, `tax_${g}`)}</h3>
            <strong class="privacy-val">${fmtEur(grp.total ?? 0, 2, locale)}</strong>
          </div>
          ${(grp.items ?? []).length
            ? (grp.items ?? []).map(
                (it) => html`
                  <div class="row-item">
                    <span>${it.name} <span class="sub">(${it.count}×)</span></span>
                    <span style="display:flex;align-items:center;gap:6px;">
                      <strong class="privacy-val">${fmtEur(it.total ?? 0, 2, locale)}</strong>
                      ${it.tx_ids?.length
                        ? html`<button type="button" class="sm" title=${tr(lang, "tax_exclude")} @click=${async () => {
                            for (const id of it.tx_ids as string[]) {
                              await ctx.callAction({ type: "finance_hub/tax_override", tx_id: id, mode: "exclude" }, tr(lang, "tax_exclude"));
                            }
                          }}>✕</button>`
                        : nothing}
                    </span>
                  </div>
                `,
              )
            : html`<div class="empty">${tr(lang, "no_data")}</div>`}
        </div>
      `;
    })}
  `;
}
