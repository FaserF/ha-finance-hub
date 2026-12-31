import { html, nothing, type TemplateResult } from "lit";
import { tr } from "../i18n";
import { fmtDate, fmtEur } from "../utils/format";
import type { PanelViewContext } from "./types";

const CADENCE_ORDER = [
  "monthly",
  "four_weekly",
  "bimonthly",
  "quarterly",
  "semiannual",
  "yearly",
  "biweekly",
  "weekly",
];

const CADENCE_LABEL: Record<string, { de: string; en: string }> = {
  weekly: { de: "Wöchentlich", en: "Weekly" },
  biweekly: { de: "Alle 2 Wochen", en: "Biweekly" },
  four_weekly: { de: "Alle 4 Wochen", en: "Every 4 weeks" },
  monthly: { de: "Monatlich", en: "Monthly" },
  bimonthly: { de: "Alle 2 Monate", en: "Bimonthly" },
  quarterly: { de: "Vierteljährlich", en: "Quarterly" },
  semiannual: { de: "Halbjährlich", en: "Semiannual" },
  yearly: { de: "Jährlich", en: "Yearly" },
};

export function renderCashflowContractsView(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale, uiState, setUiState } = ctx;
  const contracts = (snap.contracts_lifecycle ?? snap.analytics?.subscriptions ?? []) as Array<Record<string, any>>;
  const merges = (snap.contract_merge_candidates ?? []) as Array<Record<string, any>>;
  const ins = (snap.insurances_summary ?? {}) as Record<string, any>;
  const mode = String(uiState.contractsMode || "contracts");
  const editKey = String(uiState.editingContractKey || "");

  const renderMergeBanner = () =>
    merges.length
      ? html`
          <div class="card" style="border-color:var(--warn);">
            <div class="card-head"><h3 class="card-title">${tr(lang, "contract_merge_title")}</h3><span class="pill warn">${merges.length}</span></div>
            ${merges.map(
              (m) => html`
                <div class="row-item">
                  <span style="min-width:0;">
                    <div><strong>${m.contract_name}</strong> ↔ <strong>${m.candidate_name}</strong></div>
                    <div class="sub">${fmtDate(m.candidate_date, locale)} · ${fmtEur(m.candidate_amount, 2, locale)} · ${Math.round(Number(m.similarity || 0) * 100)}%</div>
                  </span>
                  <span style="display:flex;gap:6px;">
                    <button type="button" class="primary sm" @click=${() => void ctx.callAction({ type: "finance_hub/contract_merge", contract_key: m.contract_key, candidate_key: m.candidate_key, accept: true }, lang === "de" ? "Zusammengeführt" : "Merged")}>${lang === "de" ? "Ja" : "Yes"}</button>
                    <button type="button" class="sm" @click=${() => void ctx.callAction({ type: "finance_hub/contract_merge", contract_key: m.contract_key, candidate_key: m.candidate_key, accept: false }, lang === "de" ? "Verworfen" : "Dismissed")}>${lang === "de" ? "Nein" : "No"}</button>
                  </span>
                </div>
              `,
            )}
          </div>
        `
      : nothing;

  const renderEditor = (c: Record<string, any>) => {
    const draft = (uiState.contractDraft ?? {}) as Record<string, any>;
    const share = draft.share_pct ?? c.share_pct ?? 100;
    const notice = draft.notice_period_days ?? c.notice_period_days ?? "";
    const endDate = draft.contract_end_date ?? c.contract_end_date ?? "";
    const autoRenew = draft.auto_renew_months ?? c.auto_renew_months ?? "";
    const manualAmt = draft.manual_amount ?? c.manual_amount ?? "";
    const remind = draft.remind_cancellation ?? Boolean(c.remind_cancellation);
    const managedVia = draft.managed_via ?? c.insurance_meta?.managed_via ?? "direct";
    const claimContact = draft.claim_contact ?? c.insurance_meta?.claim_contact ?? "";
    const patchDraft = (p: Record<string, unknown>) => setUiState({ contractDraft: { ...draft, ...p } });

    return html`
      <div style="margin-top:8px;padding:12px;border:1px solid var(--border);border-radius:12px;background:var(--surface-2, var(--surface));">
        <div class="form-grid" style="margin-top:0;">
          <label class="sub">${tr(lang, "contract_share_lbl")}
            <input type="number" min="0" max="100" .value=${String(share)} @input=${(e: Event) => patchDraft({ share_pct: Number((e.target as HTMLInputElement).value) })} />
          </label>
          <label class="sub">${tr(lang, "contract_manual_amt")}
            <input type="number" step="0.01" .value=${String(manualAmt)} @input=${(e: Event) => patchDraft({ manual_amount: (e.target as HTMLInputElement).value })} />
          </label>
          <label class="sub">${tr(lang, "contract_notice_days")}
            <input type="number" min="0" .value=${String(notice)} @input=${(e: Event) => patchDraft({ notice_period_days: (e.target as HTMLInputElement).value })} />
          </label>
          <label class="sub">${tr(lang, "contract_end_date")}
            <input type="date" .value=${String(endDate)} @input=${(e: Event) => patchDraft({ contract_end_date: (e.target as HTMLInputElement).value })} />
          </label>
          <label class="sub">${tr(lang, "contract_auto_renew")}
            <input type="number" min="0" .value=${String(autoRenew)} @input=${(e: Event) => patchDraft({ auto_renew_months: (e.target as HTMLInputElement).value })} />
          </label>
          ${c.is_insurance
            ? html`
                <label class="sub">${lang === "de" ? "Verwaltet über" : "Managed via"}
                  <select .value=${String(managedVia)} @change=${(e: Event) => patchDraft({ managed_via: (e.target as HTMLSelectElement).value })}>
                    <option value="direct">${lang === "de" ? "Direkt" : "Direct"}</option>
                    <option value="broker">${lang === "de" ? "Makler" : "Broker"}</option>
                    <option value="app">App (Clark/Getsafe)</option>
                    <option value="portal">${lang === "de" ? "Vergleichsportal" : "Portal"}</option>
                    <option value="employer">${lang === "de" ? "Arbeitgeber" : "Employer"}</option>
                  </select>
                </label>
                <label class="sub">${lang === "de" ? "Schaden melden" : "Claim contact"}
                  <input type="text" .value=${String(claimContact)} @input=${(e: Event) => patchDraft({ claim_contact: (e.target as HTMLInputElement).value })} />
                </label>
              `
            : nothing}
        </div>
        <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px;">
          <label class="sub" style="display:flex;align-items:center;gap:5px;">
            <input type="checkbox" .checked=${remind} @change=${(e: Event) => patchDraft({ remind_cancellation: (e.target as HTMLInputElement).checked })} />
            ${tr(lang, "contract_remind")}
          </label>
          <button type="button" class="sm" @click=${() => patchDraft({ share_pct: 50 })}>50%</button>
          <button type="button" class="sm" @click=${() => patchDraft({ share_pct: 100 })}>100%</button>
          <button type="button" class="sm" @click=${async () => {
            await ctx.callAction({ type: "finance_hub/contract_update", merchant_key: c.merchant_key, manual_amount: null, manual_cadence: null }, tr(lang, "contract_reset_auto"));
            setUiState({ editingContractKey: "", contractDraft: {} });
          }}>${tr(lang, "contract_reset_auto")}</button>
          <button type="button" class="sm" @click=${async () => {
            await ctx.callAction({ type: "finance_hub/contract_update", merchant_key: c.merchant_key, status: "cancelled" }, tr(lang, "contract_cancelled"));
            setUiState({ editingContractKey: "", contractDraft: {} });
          }}>${tr(lang, "contract_cancelled")}</button>
          <button type="button" class="primary sm" ?disabled=${ctx.busy} @click=${async () => {
            const payload: Record<string, unknown> = {
              type: "finance_hub/contract_update",
              merchant_key: c.merchant_key,
              share_pct: Number(share),
              manual_amount: String(manualAmt).trim() === "" ? null : Number(manualAmt),
              notice_period_days: String(notice).trim() === "" ? null : Number(notice),
              contract_end_date: String(endDate).trim() || null,
              auto_renew_months: String(autoRenew).trim() === "" ? null : Number(autoRenew),
              remind_cancellation: Boolean(remind),
            };
            if (c.is_insurance) {
              payload.insurance_meta = { ...(c.insurance_meta || {}), managed_via: managedVia, claim_contact: claimContact };
            }
            const ok = await ctx.callAction(payload, tr(lang, "save_lbl"));
            if (ok) setUiState({ editingContractKey: "", contractDraft: {} });
          }}>${tr(lang, "save_lbl")}</button>
          <button type="button" class="sm" @click=${() => setUiState({ editingContractKey: "", contractDraft: {} })}>${tr(lang, "cancel")}</button>
        </div>
      </div>
    `;
  };

  const renderContractRow = (c: Record<string, any>) => {
    const key = String(c.merchant_key || c.name || "");
    const status = String(c.status || "suggested");
    const effMo = Number(c.effective_monthly_cost ?? c.monthly_cost ?? 0);
    const effYr = Number(c.effective_annual_cost ?? effMo * 12);
    const isEditing = editKey === key;
    return html`
      <div style="padding:8px 0;border-bottom:1px solid var(--border);">
        <div class="row-item" style="border-bottom:none;padding:0;">
          <span style="min-width:0;flex:1;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              ${c.logo_url ? ctx.renderLogo(c.name || c.merchant, c.logo_url) : nothing}
              <strong>${c.name || c.merchant}</strong>
              <span class="pill ${status === "confirmed" ? "ok" : status === "cancelled" ? "neg" : ""}">${tr(lang, `contract_${status}`)}</span>
              ${Number(c.share_pct ?? 100) < 100 ? html`<span class="pill">${Number(c.share_pct)}%</span>` : nothing}
              ${c.price_alert === "price_hike" ? html`<span class="pill neg">+${Number(c.price_change_pct || 0).toFixed(1)}%</span>` : nothing}
              ${c.cancellation_reminder_level ? html`<span class="pill warn">${tr(lang, "contract_deadline_lbl")}: ${fmtDate(c.last_cancellation_date, locale)}</span>` : nothing}
            </div>
            <div class="sub">
              ${c.category || ""} · ${fmtEur(effYr, 0, locale)} ${tr(lang, "contract_per_year")}
              ${c.last_cancellation_date && !c.cancellation_reminder_level ? ` · ${tr(lang, "contract_deadline_lbl")}: ${fmtDate(c.last_cancellation_date, locale)}` : ""}
              ${c.rhythm_change_suggestion ? html` · <span class="warn">${tr(lang, "contract_rhythm_change")}: ${c.rhythm_change_suggestion}</span>` : nothing}
            </div>
          </span>
          <span style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;justify-content:flex-end;">
            <span class="row-amount privacy-val"><strong>${fmtEur(effMo, 2, locale)}</strong><span class="sub">/mo</span></span>
            ${status === "suggested"
              ? html`
                  <button type="button" class="primary sm" @click=${() => void ctx.callAction({ type: "finance_hub/contract_update", merchant_key: key, status: "confirmed" }, tr(lang, "contract_confirmed"))}>✓</button>
                  <button type="button" class="sm" @click=${() => void ctx.callAction({ type: "finance_hub/contract_update", merchant_key: key, status: "rejected" }, tr(lang, "contract_reject"))}>✕</button>
                `
              : nothing}
            <button type="button" class="sm" @click=${() => setUiState({ editingContractKey: isEditing ? "" : key, contractDraft: {} })}>${tr(lang, "contract_edit")}</button>
          </span>
        </div>
        ${isEditing ? renderEditor(c) : nothing}
      </div>
    `;
  };

  if (mode === "insurances") {
    const items = (ins.items ?? []) as Array<Record<string, any>>;
    const missing = (ins.missing_checklist ?? []) as Array<Record<string, any>>;
    return html`
      <div class="card-head" style="margin-bottom:10px;">
        <div class="ha-seg-group">
          <button type="button" class="ha-seg-btn" @click=${() => setUiState({ contractsMode: "contracts" })}>${tr(lang, "contracts_tab")}</button>
          <button type="button" class="ha-seg-btn active" @click=${() => setUiState({ contractsMode: "insurances" })}>${tr(lang, "insurances_tab")}</button>
        </div>
      </div>
      <div class="grid" style="grid-template-columns:repeat(2,minmax(0,1fr));">
        <div class="kpi"><div class="k">${tr(lang, "insurances_monthly_total")}</div><div class="v privacy-val">${fmtEur(ins.monthly_total ?? 0, 2, locale)}</div></div>
        <div class="kpi"><div class="k">${tr(lang, "contract_deadline_lbl")}</div><div class="v">${ins.nearest_cancellation_date ? fmtDate(ins.nearest_cancellation_date, locale) : "—"}</div></div>
      </div>
      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "insurances_tab")} (${items.length})</h3></div>
        ${items.length ? items.map(renderContractRow) : html`<div class="empty">${tr(lang, "no_subs")}</div>`}
      </div>
      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "insurances_missing")}</h3></div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          ${missing.map((m) => html`<span class="pill">${lang === "de" ? m.label_de : m.label_en}</span>`)}
        </div>
      </div>
    `;
  }

  const grouped: Record<string, Array<Record<string, any>>> = {};
  for (const c of contracts) {
    const cad = String(c.cadence || "monthly");
    (grouped[cad] = grouped[cad] || []).push(c);
  }
  const orderedKeys = [...CADENCE_ORDER.filter((k) => grouped[k]?.length), ...Object.keys(grouped).filter((k) => !CADENCE_ORDER.includes(k))];

  return html`
    <div class="card-head" style="margin-bottom:10px;">
      <div class="ha-seg-group">
        <button type="button" class="ha-seg-btn active" @click=${() => setUiState({ contractsMode: "contracts" })}>${tr(lang, "contracts_tab")}</button>
        <button type="button" class="ha-seg-btn" @click=${() => setUiState({ contractsMode: "insurances" })}>${tr(lang, "insurances_tab")} (${ins.count ?? 0})</button>
      </div>
      <span class="pill accent privacy-val">${fmtEur(snap.analytics?.subscriptions_monthly_cost ?? 0, 2, locale)}/mo</span>
    </div>
    ${renderMergeBanner()}
    ${orderedKeys.length
      ? orderedKeys.map(
          (cad) => html`
            <div class="card">
              <div class="card-head">
                <h3 class="card-title">${CADENCE_LABEL[cad]?.[lang] || cad} (${grouped[cad].length})</h3>
              </div>
              ${grouped[cad].map(renderContractRow)}
            </div>
          `,
        )
      : html`<div class="card"><div class="empty">${tr(lang, "no_subs")}</div></div>`}
  `;
}
