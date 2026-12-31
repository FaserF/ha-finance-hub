import { html, nothing, type TemplateResult } from "lit";
import { tr } from "../i18n";
import { fmtEur, fmtPct, formatAccountCategory } from "../utils/format";
import { renderMoneyManagerView } from "./moneymanager";
import type { MoreSubTab, PanelViewContext } from "./types";

export function renderMoreView(ctx: PanelViewContext): TemplateResult {
  const { lang } = ctx;
  const subTabs: Array<[MoreSubTab, string]> = [
    ["moneymanager", tr(lang, "nav_moneymanager")],
    ["interest", tr(lang, "more_interest")],
    ["goals", tr(lang, "more_goals")],
    ["connections", tr(lang, "more_connections")],
    ["settings", tr(lang, "more_settings")],
  ];

  return html`
    <div class="subtabs">
      ${subTabs.map(([id, label]) => html`
        <button
          type="button"
          class="sm ${ctx.moreTab === id ? "active" : ""}"
          @click=${() => { ctx.setTab("more", id); }}
        >${label}</button>
      `)}
    </div>

    ${ctx.moreTab === "moneymanager"
      ? renderMoneyManagerView(ctx)
      : ctx.moreTab === "interest"
        ? renderInterestSection(ctx)
        : ctx.moreTab === "goals"
          ? renderGoalsSection(ctx)
          : ctx.moreTab === "connections"
            ? renderConnectionsSection(ctx)
            : renderSettingsSection(ctx)}
  `;
}

function renderInterestSection(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const p = snap.portfolio;
  const cashAccs = (p?.cash_accounts ?? []).filter((a) => ctx.matchesBank(a.broker || a.name));
  const realYield = Number(p?.real_cash_yield_percent ?? 0);
  const m = snap.macro?.values ?? {};

  return html`
    <div class="grid">
      <div class="kpi"><div class="k">${formatAccountCategory("girokonto", lang)}</div><div class="v privacy-val">${fmtEur(p?.girokonto_total, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${formatAccountCategory("tagesgeld", lang)}</div><div class="v privacy-val">${fmtEur(p?.tagesgeld_total, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${formatAccountCategory("verrechnungskonto", lang)}</div><div class="v privacy-val">${fmtEur(p?.verrechnungskonto_total, 2, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "proj_annual_int")}</div><div class="v pos privacy-val">${fmtEur(p?.expected_annual_interest, 2, locale)}</div><div class="v-sub">${fmtEur(p?.expected_monthly_interest, 2, locale)} ${tr(lang, "per_month")}</div></div>
    </div>

    <div class="grid">
      <div class="kpi"><div class="k">${tr(lang, "weighted_cash_yield")}</div><div class="v">${fmtPct(p?.weighted_cash_interest_rate, false, locale)}</div><div class="v-sub">EZB: ${fmtPct(p?.ecb_deposit_rate, false, locale)}</div></div>
      <div class="kpi"><div class="k">${tr(lang, "real_yield_inf")}</div><div class="v ${realYield >= 0 ? "pos" : "neg"}">${fmtPct(realYield, true, locale)}</div><div class="v-sub">Inflation: ${fmtPct(p?.inflation_rate, false, locale)}</div></div>
    </div>

    <div class="card">
      <div class="card-head"><h3 class="card-title">${tr(lang, "liquid_accounts")}</h3></div>
      ${cashAccs.map((a) => {
        const key = String(a.iban || a.name || "");
        const isEditing = ctx.editingRateKey === key && key !== "";
        return html`
          <div class="row-item">
            <span style="display:flex;align-items:center;gap:9px;min-width:0;">
              ${ctx.renderBankBadge(a.broker || a.name)}
              <span style="min-width:0;">
                <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${a.name}</div>
                <div class="sub">${a.broker} · ${Number(a.interest_rate || 0).toFixed(2).replace(".", locale.startsWith("de") ? "," : ".")}% p.a.</div>
              </span>
            </span>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
              ${isEditing
                ? html`
                    <input type="number" step="0.05" style="width:72px;" .value=${ctx.editingRateVal}
                      @input=${(e: Event) => ctx.setState({ _editingRateVal: (e.target as HTMLInputElement).value })} />
                    <button type="button" class="primary sm" @click=${async () => {
                      const val = ctx.editingRateVal.trim() === "" ? null : Number(ctx.editingRateVal);
                      if (await ctx.callAction({ type: "finance_hub/set_account_interest_rate", account_key: key, interest_rate: val }, tr(lang, "save_lbl"))) {
                        ctx.setState({ _editingRateKey: "" });
                      }
                    }}>✓</button>
                  `
                : html`<button type="button" class="sm" title=${tr(lang, "edit_rate")} @click=${() => ctx.setState({ _editingRateKey: key, _editingRateVal: String(a.interest_rate ?? 0) })}>✎</button>`}
              <strong class="privacy-val nowrap">${fmtEur(a.balance, 2, locale)}</strong>
            </div>
          </div>
        `;
      })}
    </div>

    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "macro_benchmarks")}</h3>
        <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.callAction({ type: "finance_hub/refresh_macro" }, tr(lang, "refresh_macro"))}>${tr(lang, "refresh_macro")}</button>
      </div>
      ${([
        ["ECB Deposit Rate", m.ecb_deposit_rate],
        ["EURIBOR 3M", m.euribor_3m],
        ["DE Tagesgeld Ø", m.bundesbank_tagesgeld_rate],
        ["DE Festgeld ≤1Y Ø", m.bundesbank_festgeld_1y_rate],
        ["DE Inflation (HICP)", m.de_inflation_rate],
      ] as Array<[string, number | undefined]>).map(([label, val]) => html`
        <div class="row-item">
          <span>${label}</span>
          <strong>${val != null ? fmtPct(val, false, locale) : "—"}</strong>
        </div>
      `)}
    </div>
  `;
}

function renderGoalsSection(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const plus = snap.plus;
  const goals = plus?.goals ?? [];
  const realEstate = plus?.real_estate ?? [];
  const nw = Number(snap.portfolio?.total_net_worth || 0);
  const inf = Number(snap.portfolio?.inflation_rate ?? 2.2);
  const m = Math.max(0, Number(ctx.simMonthly || 0));
  const r = Number(ctx.simReturn || 0) / 100 / 12;
  const yrs = Math.max(1, Math.min(50, Number(ctx.simYears || 15)));
  const months = yrs * 12;
  const projected = r > 0 ? nw * Math.pow(1 + r, months) + m * ((Math.pow(1 + r, months) - 1) / r) : nw + m * months;
  const projectedReal = projected / Math.pow(1 + Math.max(0, inf) / 100, yrs);

  return html`
    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "financial_goals")} (${goals.length})</h3></div>
        ${goals.length
          ? goals.map((g) => html`
              <div class="bar-row">
                <div class="bar-head">
                  <span><strong>${g.name}</strong></span>
                  <span style="display:flex;align-items:center;gap:6px;">
                    <span class="privacy-val">${fmtEur(g.current_amount, 0, locale)} / ${fmtEur(g.target_amount, 0, locale)} (${g.progress_pct}%)</span>
                    ${g.id ? html`<button type="button" class="sm" aria-label=${tr(lang, "delete")} @click=${() => void ctx.callAction({ type: "finance_hub/delete_goal", goal_id: g.id }, tr(lang, "delete"))}>✕</button>` : nothing}
                  </span>
                </div>
                <div class="bar-track"><div class="bar-fill" style="width:${g.progress_pct}%"></div></div>
              </div>
            `)
          : html`<div class="empty">${tr(lang, "no_goals_yet")}</div>`}
        <div class="form-grid" style="margin-top:10px;">
          <input aria-label=${tr(lang, "goal_name")} placeholder=${tr(lang, "goal_name")} .value=${ctx.goalName} @input=${(e: Event) => ctx.setState({ _goalName: (e.target as HTMLInputElement).value })} />
          <input type="number" aria-label=${tr(lang, "goal_target")} placeholder=${tr(lang, "goal_target")} .value=${ctx.goalTarget} @input=${(e: Event) => ctx.setState({ _goalTarget: (e.target as HTMLInputElement).value })} />
          <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.goalName || !ctx.goalTarget}
            @click=${async () => {
              if (await ctx.callAction({ type: "finance_hub/set_goal", name: ctx.goalName, target_amount: Number(ctx.goalTarget), current_amount: 0 }, tr(lang, "goal_add"))) {
                ctx.setState({ _goalName: "", _goalTarget: "" });
              }
            }}>${tr(lang, "goal_add")}</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "wealth_sim")}</h3></div>
        <div class="form-grid" style="margin-top:0;">
          <input type="number" placeholder="€/Mo" .value=${ctx.simMonthly} @input=${(e: Event) => ctx.setState({ _simMonthly: (e.target as HTMLInputElement).value, _simMonthlyEdited: true })} />
          <input type="number" step="0.5" placeholder="% p.a." .value=${ctx.simReturn} @input=${(e: Event) => ctx.setState({ _simReturn: (e.target as HTMLInputElement).value })} />
          <input type="number" placeholder=${lang === "de" ? "Jahre" : "Years"} .value=${ctx.simYears} @input=${(e: Event) => ctx.setState({ _simYears: (e.target as HTMLInputElement).value })} />
        </div>
        <div class="grid" style="margin-top:12px;margin-bottom:0;">
          <div class="kpi"><div class="k">Nominal (${yrs}${lang === "de" ? "J" : "Y"})</div><div class="v pos privacy-val">${fmtEur(projected, 0, locale)}</div></div>
          <div class="kpi"><div class="k">${tr(lang, "real_adj")}</div><div class="v privacy-val">${fmtEur(projectedReal, 0, locale)}</div></div>
        </div>
      </div>
    </div>

    ${realEstate.length
      ? html`
          <div class="card">
            <div class="card-head"><h3 class="card-title">${tr(lang, "real_estate")}</h3></div>
            ${realEstate.map((re) => html`
              <div class="row-item">
                <span><strong>${re.name}</strong><div class="sub">${lang === "de" ? "Eigenkapital" : "Equity"}: ${fmtEur(re.equity, 0, locale)}</div></span>
                <span class="row-amount privacy-val"><strong>${fmtEur(re.current_value, 0, locale)}</strong></span>
              </div>
            `)}
          </div>
        `
      : nothing}
  `;
}

function renderConnectionsSection(ctx: PanelViewContext): TemplateResult {
  const { snap, lang } = ctx;
  const conns = snap.connections ?? [];
  const trStatus = snap.traderepublic;
  const trNeedsReauth = conns.some((c) => c.type === "native_traderepublic" && (!c.online || c.needs_reauth));

  return html`
    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "connected_inst")} (${conns.length})</h3>
        <div class="filters">
          <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.callAction({ type: "finance_hub/sync_now", full_sync: true }, tr(lang, "full_sync"))}>${tr(lang, "full_sync")}</button>
          <button type="button" class="primary sm" ?disabled=${ctx.busy} @click=${() => ctx.callAction({ type: "finance_hub/sync_now" }, tr(lang, "sync_now"))}>${tr(lang, "sync_now")}</button>
        </div>
      </div>
      ${conns.length
        ? conns.map((c) => {
            const label = c.display_title || c.title;
            const tone = c.needs_reauth ? "neg" : c.online ? "pos" : "warn";
            const statusText = c.needs_reauth
              ? tr(lang, "status_reauth")
              : c.online
                ? tr(lang, "status_online")
                : tr(lang, "status_cached");
            return html`
              <div class="row-item">
                <span style="display:flex;align-items:center;gap:10px;min-width:0;">
                  ${ctx.renderBankBadge(label)}
                  <span style="min-width:0;">
                    <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${label}</div>
                    <div class="sub">${c.provider_kind || "Bank"}</div>
                  </span>
                </span>
                <span class="pill ${tone} nowrap">${statusText}</span>
              </div>
            `;
          })
        : html`<div class="empty">${tr(lang, "no_data")}</div>`}
    </div>

    ${trStatus || trNeedsReauth
      ? html`
          <div class="card" style="${trNeedsReauth ? "border-color:color-mix(in srgb, var(--warn) 45%, var(--border));" : ""}">
            <div class="card-head">
              <h3 class="card-title">${tr(lang, "tr_reauth_title")}</h3>
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <span class="pill ${ctx.trAddonDetected ?? trStatus?.addon_detected ? "pos" : "warn"}">${ctx.trAddonDetected ?? trStatus?.addon_detected ? tr(lang, "tr_addon_ok") : tr(lang, "tr_addon_missing")}</span>
                <span class="pill ${trStatus?.keep_alive_ok ? "pos" : "warn"}">${trStatus?.keep_alive_ok ? tr(lang, "status_online") : tr(lang, "status_reauth")}</span>
                <button type="button" class="sm" @click=${async () => {
                  try {
                    const res = await ctx.hass?.callWS?.<{ detected?: boolean; is_logged_in?: boolean; url?: string }>({ type: "finance_hub/tr_addon_status" });
                    ctx.setState({ _trAddonDetected: Boolean(res?.detected) });
                    ctx.setToast(`${tr(lang, "addon_status")}: ${res?.detected ? (res.is_logged_in ? tr(lang, "status_online") : tr(lang, "tr_addon_ok")) : tr(lang, "tr_addon_missing")}`);
                  } catch (err) {
                    ctx.setToast(err instanceof Error ? err.message : String(err), true);
                  }
                }}>${tr(lang, "addon_status")}</button>
              </div>
            </div>
            <p class="sub" style="margin:0 0 10px;">${tr(lang, "tr_reauth_hint")}</p>
            <div class="ha-seg-group" style="margin-bottom:10px;">
              <button type="button" class="ha-seg-btn ${ctx.trAuthTab === "qr" ? "active" : ""}" @click=${() => { ctx.setState({ _trAuthTab: "qr" }); if (!ctx.trQrCode) ctx.loadTrQr(false); }}>${tr(lang, "tr_tab_qr")}</button>
              <button type="button" class="ha-seg-btn ${ctx.trAuthTab === "push" ? "active" : ""}" @click=${() => ctx.setState({ _trAuthTab: "push" })}>${tr(lang, "tr_tab_push")}</button>
              <button type="button" class="ha-seg-btn ${ctx.trAuthTab === "cookie" ? "active" : ""}" @click=${() => ctx.setState({ _trAuthTab: "cookie" })}>${tr(lang, "tr_tab_cookie")}</button>
            </div>
            ${ctx.trAuthTab === "qr"
              ? html`
                  <div style="display:flex;flex-direction:column;gap:8px;align-items:flex-start;">
                    <div style="display:flex;gap:8px;flex-wrap:wrap;">
                      <button type="button" class="primary sm" ?disabled=${ctx.busy} @click=${() => ctx.loadTrQr(Boolean(ctx.trQrCode))}>${ctx.trQrCode ? tr(lang, "tr_qr_refresh") : tr(lang, "tr_qr_load")}</button>
                    </div>
                    ${ctx.trQrCode
                      ? html`<img src=${ctx.trQrCode} alt="Trade Republic QR" style="width:188px;height:188px;border-radius:12px;background:var(--surface);padding:8px;" />`
                      : nothing}
                    ${ctx.trQrMsg ? html`<div class="sub">${ctx.trQrMsg}</div>` : nothing}
                  </div>
                `
              : ctx.trAuthTab === "push"
                ? html`
                    <div class="form-grid" style="margin-top:0;">
                      <input placeholder="+49..." .value=${ctx.trPhone} @input=${(e: Event) => ctx.setState({ _trPhone: (e.target as HTMLInputElement).value })} />
                      <input type="password" placeholder="PIN" .value=${ctx.trPin} @input=${(e: Event) => ctx.setState({ _trPin: (e.target as HTMLInputElement).value })} />
                      <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.trPhone || !ctx.trPin} @click=${ctx.startTrLogin}>App-Push Login</button>
                    </div>
                    ${ctx.trProcessId
                      ? html`
                          ${ctx.trAction ? html`<div class="sub" style="margin-top:6px;">${ctx.trAction}</div>` : nothing}
                          <div class="form-grid">
                            <input placeholder="2FA Code" .value=${ctx.trCode} @input=${(e: Event) => ctx.setState({ _trCode: (e.target as HTMLInputElement).value })} />
                            <button type="button" class="primary sm" ?disabled=${ctx.busy}
                              @click=${async () => {
                                if (await ctx.callAction({ type: "finance_hub/tr_login_verify", process_id: ctx.trProcessId, code: ctx.trCode, phone_number: ctx.trPhone, pin: ctx.trPin }, tr(lang, "status_online"))) {
                                  ctx.setState({ _trProcessId: "", _trCode: "", _trPin: "" });
                                }
                              }}>${tr(lang, "save_lbl")}</button>
                          </div>
                        `
                      : nothing}
                  `
                : html`
                    <div class="form-grid" style="margin-top:0;">
                      <input type="password" placeholder="tr_session" .value=${ctx.trCookie} @input=${(e: Event) => ctx.setState({ _trCookie: (e.target as HTMLInputElement).value })} />
                      <input type="password" placeholder="tr_refresh" .value=${ctx.trRefresh} @input=${(e: Event) => ctx.setState({ _trRefresh: (e.target as HTMLInputElement).value })} />
                      <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.trCookie}
                        @click=${async () => {
                          if (await ctx.callAction({ type: "finance_hub/tr_set_cookie", session_token: ctx.trCookie, refresh_token: ctx.trRefresh }, tr(lang, "save_lbl"))) {
                            ctx.setState({ _trCookie: "", _trRefresh: "" });
                          }
                        }}>${tr(lang, "save_lbl")}</button>
                    </div>
                  `}
            <details class="ha-disclosure" style="margin-top:10px;">
              <summary>${tr(lang, "tr_pros_cons")}</summary>
              <ul class="sub" style="margin:6px 0 0;padding-left:18px;display:flex;flex-direction:column;gap:4px;">
                <li>${tr(lang, "tr_pc_addon")}</li>
                <li>${tr(lang, "tr_pc_push")}</li>
                <li>${tr(lang, "tr_pc_cookie")}</li>
                <li>${tr(lang, "tr_pc_psd2")}</li>
              </ul>
            </details>
          </div>
        `
      : nothing}
  `;
}

function renderSettingsSection(ctx: PanelViewContext): TemplateResult {
  const { snap, lang, locale } = ctx;
  const manual = snap.manual_accounts ?? [];

  return html`
    <div class="card">
      <div class="card-head">
        <h3 class="card-title">${tr(lang, "nav_more")} · ${tr(lang, "more_settings")}</h3>
        <div class="filters">
          <button type="button" class="sm" @click=${ctx.toggleLang}>${tr(lang, "lang_auto_tip")} (${lang.toUpperCase()})</button>
          <button type="button" class="sm" @click=${ctx.triggerPwa}>${tr(lang, "pwa_shortcut")}</button>
        </div>
      </div>
      <div class="ha-seg-group" style="margin-bottom:12px;">
        <button type="button" class="ha-seg-btn ${ctx.sysSubTab === "config" ? "active" : ""}" @click=${() => { ctx.setState({ _sysSubTab: "config" }); void ctx.loadConfig(); }}>${tr(lang, "storage_settings")}</button>
        <button type="button" class="ha-seg-btn ${ctx.sysSubTab === "about" ? "active" : ""}" @click=${() => ctx.setState({ _sysSubTab: "about" })}>${lang === "de" ? "Über & Hilfe" : "About & Help"}</button>
      </div>
      ${ctx.sysSubTab === "config" ? html`<div style="display:flex;justify-content:flex-end;margin-bottom:8px;"><button type="button" class="sm" @click=${async () => {
        try {
          const res = await ctx.hass?.callWS?.<{ ok?: boolean; error?: string }>({ type: "finance_hub/test_mariadb" });
          ctx.setToast(res?.ok ? `${tr(lang, "test_mariadb")}: OK` : `${tr(lang, "test_mariadb")}: ${res?.error || "Error"}`, !res?.ok);
        } catch (err) {
          ctx.setToast(err instanceof Error ? err.message : String(err), true);
        }
      }}>${tr(lang, "test_mariadb")}</button></div>${ctx.configContent}` : ctx.aboutContent}
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "manual_accounts")} (${manual.length})</h3></div>
        ${manual.map((m) => html`
          <div class="row-item">
            <span><strong>${m.name}</strong> <span class="pill">${formatAccountCategory(m.type, lang)}</span></span>
            <span style="display:flex;align-items:center;gap:6px;">
              <strong class="privacy-val">${fmtEur(m.balance, 2, locale)}</strong>
              <button type="button" class="sm" aria-label="Edit" @click=${() => ctx.setState({ _maId: m.id, _maName: m.name, _maBal: String(m.balance), _maType: m.type, _maIban: (m as { iban?: string }).iban || "", _maRate: (m as { interest_rate?: number }).interest_rate != null ? String((m as { interest_rate?: number }).interest_rate) : "" })}>✎</button>
              <button type="button" class="sm" aria-label=${tr(lang, "delete")} @click=${() => void ctx.callAction({ type: "finance_hub/delete_manual_account", account_id: m.id }, tr(lang, "delete"))}>✕</button>
            </span>
          </div>
        `)}
        <div class="form-stack">
          <input placeholder="ID" .value=${ctx.maId} @input=${(e: Event) => ctx.setState({ _maId: (e.target as HTMLInputElement).value })} />
          <input placeholder="Name" .value=${ctx.maName} @input=${(e: Event) => ctx.setState({ _maName: (e.target as HTMLInputElement).value })} />
          <div class="form-grid" style="margin-top:0;">
            <input type="number" step="0.01" placeholder=${lang === "de" ? "Saldo €" : "Balance €"} .value=${ctx.maBal} @input=${(e: Event) => ctx.setState({ _maBal: (e.target as HTMLInputElement).value })} />
            <select .value=${ctx.maType} @change=${(e: Event) => ctx.setState({ _maType: (e.target as HTMLSelectElement).value })}>
              <option value="girokonto">${lang === "de" ? "Girokonto" : "Checking"}</option>
              <option value="tagesgeld">${lang === "de" ? "Tagesgeld" : "Savings"}</option>
              <option value="festgeld">${lang === "de" ? "Festgeld" : "Fixed Deposit"}</option>
              <option value="depot">${lang === "de" ? "Depot" : "Brokerage"}</option>
              <option value="cash">${lang === "de" ? "Bargeld" : "Cash"}</option>
              <option value="real_estate">${lang === "de" ? "Immobilie" : "Real Estate"}</option>
            </select>
          </div>
          <div class="form-grid" style="margin-top:0;">
            <input placeholder="IBAN" .value=${ctx.maIban} @input=${(e: Event) => ctx.setState({ _maIban: (e.target as HTMLInputElement).value })} />
            <input type="number" step="0.01" placeholder="% p.a." .value=${ctx.maRate} @input=${(e: Event) => ctx.setState({ _maRate: (e.target as HTMLInputElement).value })} />
          </div>
          <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.maId || !ctx.maName || !ctx.maBal}
            @click=${async () => {
              if (await ctx.callAction({ type: "finance_hub/upsert_manual_account", account_id: ctx.maId, name: ctx.maName, balance: Number(ctx.maBal), account_type: ctx.maType, iban: ctx.maIban, interest_rate: ctx.maRate || null }, tr(lang, "save_lbl"))) {
                ctx.setState({ _maId: "", _maName: "", _maBal: "", _maIban: "", _maRate: "" });
              }
            }}>${tr(lang, "save_lbl")}</button>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h3 class="card-title">${tr(lang, "import_export")}</h3></div>
        <div class="filters" style="margin-bottom:10px;">
          <button type="button" class="sm" ?disabled=${ctx.busy} @click=${() => ctx.runMmImport(true)}>Dry-Run</button>
          <button type="button" class="primary sm" ?disabled=${ctx.busy} @click=${() => ctx.runMmImport(false)}>Import</button>
          <button type="button" class="sm" ?disabled=${ctx.busy} @click=${ctx.exportMmTsv}>Export TSV</button>
        </div>
        ${ctx.mmImportPrompt
          ? html`<div class="banner ok">${ctx.mmImportPrompt.imported} ${lang === "de" ? "neu" : "new"} · ${ctx.mmImportPrompt.skipped} ${lang === "de" ? "Duplikate" : "duplicates"}</div>`
          : nothing}
        <details class="ha-disclosure">
          <summary>CSV / JSON Import</summary>
          <div class="form-stack">
            <input placeholder="Account ID" .value=${ctx.impAcc} @input=${(e: Event) => ctx.setState({ _impAcc: (e.target as HTMLInputElement).value })} />
            <select .value=${ctx.impSrc} @change=${(e: Event) => ctx.setState({ _impSrc: (e.target as HTMLSelectElement).value })}>
              <option value="ing_csv">ING CSV</option>
              <option value="revolut_csv">Revolut CSV</option>
              <option value="generic_csv">Generic CSV</option>
              <option value="json">JSON</option>
            </select>
            <textarea rows="4" .value=${ctx.impContent} @input=${(e: Event) => ctx.setState({ _impContent: (e.target as HTMLTextAreaElement).value })}></textarea>
            <button type="button" class="primary sm" ?disabled=${ctx.busy || !ctx.impAcc || !ctx.impContent}
              @click=${async () => {
                if (await ctx.callAction({ type: "finance_hub/import_transactions", account_id: ctx.impAcc, source_type: ctx.impSrc, csv_content: ctx.impContent }, "Imported")) {
                  ctx.setState({ _impContent: "" });
                }
              }}>Import</button>
          </div>
        </details>
      </div>
    </div>
  `;
}
