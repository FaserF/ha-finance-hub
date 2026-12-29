import { css } from "lit";
import {
  haAboutStyles,
  haBottomSheetStyles,
  haCommandPaletteStyles,
  haConfigStyles,
  haFintechStyles,
  haPanelShellStyles,
  haUiPrimitiveStyles,
  haUiTokens,
} from "@faserf/ha-ui";

export const panelStyles = [
  haUiTokens,
  haPanelShellStyles,
  haUiPrimitiveStyles,
  haFintechStyles,
  haBottomSheetStyles,
  haCommandPaletteStyles,
  haAboutStyles,
  haConfigStyles,
  css`
  :host {
    --cyan: var(--info, var(--faserf-info));
    --fh-chart-1: var(--accent, var(--faserf-accent));
    --fh-chart-2: var(--ok, var(--faserf-ok));
    --fh-chart-3: var(--info, var(--faserf-info));
    --fh-chart-4: var(--warn, var(--faserf-warn));
    --fh-chart-5: var(--err, var(--faserf-err));
    --fh-chart-6: var(--muted, var(--faserf-text-muted));
  }

  /* Universal overflow-proof mobile header + dock clearance */
  .ha-topbar { width: 100%; max-width: 100%; }
  .ha-topbar-left { flex: 1 1 auto; min-width: 0; overflow: hidden; }
  .ha-topbar-right { flex: 0 0 auto; min-width: 0; }
  .ha-topbar-title-wrap { flex: 1 1 auto; min-width: 0; overflow: hidden; }
  .ha-overflow-menu { max-width: calc(100vw - 24px); }
  .ha-content { padding-bottom: calc(96px + env(safe-area-inset-bottom, 0px)); }
  @media (max-width: 519px) {
    .ha-topbar {
      gap: 4px;
      padding-left: max(4px, env(safe-area-inset-left, 0px));
      padding-right: max(6px, env(safe-area-inset-right, 0px));
    }
    .ha-topbar-left, .ha-topbar-right { gap: 2px; }
    .ha-topbar .ha-icon-btn { min-width: 38px; min-height: 38px; width: 38px; height: 38px; }
    .ha-topbar-title { font-size: 0.96rem; }
    .ha-dock { gap: 6px; left: max(8px, env(safe-area-inset-left, 0px)); right: max(8px, env(safe-area-inset-right, 0px)); }
    .ha-nav-strip { min-width: 0; overflow: hidden; gap: 2px; padding: 4px; }
    .ha-nav-strip button { min-width: 0; flex: 1 1 0; padding: 6px 2px; font-size: 0.65rem; }
    .ha-dock-action { width: 46px; height: 46px; }
    .ha-bento-top { flex-wrap: wrap; gap: 4px; }
    .ha-bento-label { white-space: normal; line-height: 1.2; }
  }

  /* Mobile KPI responsive helper */
  .kpi-grid-4 {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  @media (min-width: 720px) {
    .kpi-grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  }
  /* WCAG 2.2 AA Focus rings */
  button:focus-visible,
  input:focus-visible,
  select:focus-visible,
  textarea:focus-visible,
  a:focus-visible,
  summary:focus-visible,
  .clickable-row:focus-visible,
  .bar-row-clickable:focus-visible,
  .touch-legend:focus-visible,
  .ha-seg-btn:focus-visible,
  .ha-status-pill:focus-visible,
  .ha-briefing-item:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  .ha-status-pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px;
    border-radius: 999px; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--muted); font: inherit; font-size: 0.74rem; font-weight: 600;
    cursor: pointer; white-space: nowrap; max-width: 100%;
  }
  .ha-status-pill .ha-status-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: var(--muted); }
  .ha-status-pill.ok { color: var(--pos); border-color: color-mix(in srgb, var(--pos) 30%, transparent); background: color-mix(in srgb, var(--pos) 10%, transparent); }
  .ha-status-pill.ok .ha-status-dot { background: var(--pos); }
  .ha-status-pill.warn { color: var(--warn); border-color: color-mix(in srgb, var(--warn) 35%, transparent); background: color-mix(in srgb, var(--warn) 10%, transparent); }
  .ha-status-pill.warn .ha-status-dot { background: var(--warn); }
  .ha-status-pill.err { color: var(--neg); border-color: color-mix(in srgb, var(--neg) 35%, transparent); background: color-mix(in srgb, var(--neg) 10%, transparent); }
  .ha-status-pill.err .ha-status-dot { background: var(--neg); }

  .ha-greeting-bar {
    display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between;
    gap: 10px; margin-bottom: 14px; padding: 2px 2px 0;
  }
  .ha-greeting-title { margin: 0; font-size: 1.3rem; font-weight: 800; letter-spacing: -0.025em; line-height: 1.2; }
  .ha-greeting-sub { margin: 3px 0 0; font-size: 0.83rem; color: var(--muted); }

  .ha-briefing-strip { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; }
  @media (min-width: 640px) { .ha-briefing-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } }
  .ha-briefing-item {
    display: flex; align-items: flex-start; gap: 10px; padding: 11px 12px;
    border-radius: 12px; background: var(--surface-2); border: 1px solid var(--ha-ui-hairline, var(--border));
    font-size: 0.82rem; line-height: 1.38; text-align: left; color: inherit; font-family: inherit; width: 100%;
  }
  .ha-briefing-item.clickable { cursor: pointer; transition: border-color 140ms ease; }
  .ha-briefing-item.clickable:hover { border-color: var(--accent); }
  .ha-briefing-dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 5px; flex-shrink: 0; background: var(--accent); }
  .ha-briefing-dot.pos { background: var(--pos); }
  .ha-briefing-dot.warn { background: var(--warn); }
  .ha-briefing-dot.neg { background: var(--neg); }

  .ha-brand-badge {
    width: 34px; height: 34px; border-radius: 10px; flex-shrink: 0;
    display: inline-flex; align-items: center; justify-content: center;
    font-size: 0.7rem; font-weight: 800; letter-spacing: -0.02em;
    border: 1px solid rgba(255, 255, 255, 0.08);
  }

  .ha-disclosure { margin-top: 10px; border-top: 1px solid var(--border); padding-top: 6px; }
  .ha-disclosure > summary {
    cursor: pointer; list-style: none; display: flex; align-items: center; justify-content: space-between;
    gap: 8px; padding: 8px 4px; font-size: 0.8rem; font-weight: 600; color: var(--muted); user-select: none;
  }
  .ha-disclosure > summary::-webkit-details-marker { display: none; }
  .ha-disclosure > summary::after { content: "▾"; font-size: 0.82rem; transition: transform 160ms ease; }
  .ha-disclosure[open] > summary::after { transform: rotate(180deg); }

  button {
    border: 1px solid var(--border); border-radius: 9px; padding: 7px 13px;
    cursor: pointer; font: inherit; font-size: 0.84rem; font-weight: 500;
    background: var(--surface); color: var(--primary-text-color);
    transition: background 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
  }
  button:hover:not(:disabled) { border-color: var(--accent); }
  button:disabled { opacity: 0.52; cursor: not-allowed; }
  button.primary { background: var(--accent); color: var(--accent-fg, var(--surface)); border-color: transparent; font-weight: 600; }
  button.sm { padding: 5px 10px; font-size: 0.76rem; border-radius: 8px; }
  button.sm.active { background: var(--accent); color: var(--accent-fg, var(--surface)); border-color: transparent; font-weight: 600; }

  .card {
    background: var(--ha-ui-glass-bg);
    border: 1px solid var(--ha-ui-hairline, var(--ha-ui-glass-border));
    border-radius: 16px; padding: 16px; margin-bottom: 12px;
    box-shadow: var(--ha-ui-glass-highlight), 0 4px 18px rgba(0, 0, 0, 0.06);
    backdrop-filter: var(--ha-ui-glass-blur); -webkit-backdrop-filter: var(--ha-ui-glass-blur);
  }
  .card-head {
    display: flex; flex-wrap: wrap; justify-content: space-between;
    align-items: center; gap: 10px; margin-bottom: 12px;
  }
  .card-title {
    margin: 0; font-size: 0.96rem; font-weight: 700; letter-spacing: -0.01em;
    display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap;
  }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; margin-bottom: 12px; }
  @media (min-width: 640px) {
    .grid { grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 14px; }
    .grid-2 { grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 14px; margin-bottom: 14px; }
  }
  .kpi {
    background: var(--ha-ui-glass-bg); border: 1px solid var(--ha-ui-hairline, var(--ha-ui-glass-border));
    border-radius: 14px; padding: 13px 14px; min-width: 0;
  }
  .k {
    font-size: 0.72rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em;
    font-weight: 700; display: inline-flex; align-items: center; gap: 4px; max-width: 100%;
  }
  .v { font-size: 1.24rem; font-weight: 800; margin-top: 4px; letter-spacing: -0.02em; font-variant-numeric: tabular-nums; }
  .v-sub { font-size: 0.76rem; color: var(--muted); margin-top: 3px; }
  .hero { font-size: clamp(1.9rem, 7vw, 2.35rem); font-weight: 800; letter-spacing: -0.03em; margin: 4px 0 8px; line-height: 1.1; }
  .sub { font-size: 0.78rem; color: var(--muted); }
  .nowrap { white-space: nowrap; flex-shrink: 0; }

  .pill {
    display: inline-flex; align-items: center; gap: 4px; font-size: 0.73rem; font-weight: 600;
    padding: 3px 9px; border-radius: 999px; background: var(--surface-2); color: var(--primary-text-color);
  }
  .pill.pos { background: var(--faserf-ok-soft, rgba(16, 185, 129, 0.14)); color: var(--pos); }
  .pill.neg { background: var(--faserf-err-soft, rgba(239, 68, 68, 0.14)); color: var(--neg); }
  .pill.warn { background: var(--faserf-warn-soft, rgba(245, 158, 11, 0.14)); color: var(--warn); }
  .pill.accent { background: color-mix(in srgb, var(--accent) 16%, transparent); color: color-mix(in srgb, var(--accent) 80%, var(--primary-text-color)); }
  .pos { color: var(--pos); }
  .neg { color: var(--neg); }
  .pills { display: flex; flex-wrap: wrap; gap: 5px; }

  .chart-wrap { position: relative; margin-top: 10px; }
  svg.chart { width: 100%; height: auto; aspect-ratio: 740 / 196; max-height: 220px; display: block; overflow: visible; }
  .chart-meta-row {
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 8px; margin-bottom: 8px;
  }
  .chart-tooltip-inline { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 0.8rem; }
  .chart-tooltip {
    display: flex; flex-wrap: wrap; gap: 12px; align-items: center;
    padding: 8px 12px; border-radius: 10px; background: var(--surface-2);
    border: 1px solid var(--border); font-size: 0.79rem; margin-bottom: 8px;
  }
  .chart-axis-x { display: flex; justify-content: space-between; font-size: 0.72rem; color: var(--muted); margin-top: 4px; }

  .donut-layout { display: flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 20px; }
  .donut-legend { flex: 1; min-width: 170px; display: flex; flex-direction: column; gap: 6px; width: 100%; }
  .legend-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 0.84rem; }
  .dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; margin-right: 7px; flex-shrink: 0; }

  .bar-row { margin-bottom: 10px; }
  .bar-row-clickable { cursor: pointer; border-radius: 8px; padding: 4px 6px; margin: 0 -6px 6px; }
  .bar-row-clickable:hover { background: var(--surface-2); }
  .bar-head { display: flex; justify-content: space-between; font-size: 0.83rem; margin-bottom: 4px; gap: 8px; }
  .bar-track { height: 7px; border-radius: 999px; background: var(--surface-2); overflow: hidden; }
  .bar-fill { height: 100%; border-radius: 999px; background: var(--accent); transition: width 0.25s ease; }
  .bar-fill.over { background: var(--neg); }

  .row-item {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 10px 0; border-bottom: 1px solid var(--border); font-size: 0.86rem; min-width: 0;
  }
  .row-item > :first-child { min-width: 0; flex: 1 1 auto; }
  .row-item:last-child { border-bottom: none; }
  .row-amount {
    display: inline-flex; align-items: center; gap: 4px;
    white-space: nowrap; flex-shrink: 0; font-variant-numeric: tabular-nums;
  }
  .chip-strip {
    display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 12px;
    scrollbar-width: none;
  }
  .chip-strip::-webkit-scrollbar { display: none; }
  .chip-strip button { flex: 0 0 auto; white-space: nowrap; }

  .subtabs { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 12px; scrollbar-width: none; }
  .subtabs::-webkit-scrollbar { display: none; }
  .subtabs button { flex: 0 0 auto; }

  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.84rem; }
  th {
    text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--border);
    color: var(--muted); font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.04em;
    cursor: pointer; user-select: none; white-space: nowrap;
  }
  td { padding: 9px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }

  .filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  input, select, textarea {
    padding: 8px 11px; border-radius: 9px; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--primary-text-color); font: inherit; font-size: 0.84rem;
  }
  select option { background: var(--surface); color: var(--primary-text-color); }
  textarea { width: 100%; resize: vertical; font-family: monospace; font-size: 0.8rem; }
  .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 8px; margin-top: 10px; }
  .form-stack { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
  .banner { padding: 10px 14px; border-radius: 10px; margin-bottom: 12px; font-size: 0.84rem; border: 1px solid var(--border); background: var(--surface-2); }
  .banner.ok { border-color: color-mix(in srgb, var(--pos) 40%, transparent); background: var(--faserf-ok-soft, rgba(16, 185, 129, 0.1)); color: var(--pos); }
  .empty { color: var(--muted); font-size: 0.84rem; padding: 12px 0; }

  .filter-bar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 8px; padding: 9px 12px; margin-bottom: 12px;
    background: var(--ha-ui-glass-bg); border: 1px solid var(--ha-ui-hairline, var(--border)); border-radius: 14px;
  }
  .filter-group { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
  .filter-label { font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
  .info-btn {
    display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    width: 24px; height: 24px; min-width: 24px; min-height: 24px; padding: 0; margin-left: 3px;
    border-radius: 50%; border: 1px solid var(--border); background: var(--surface-2);
    color: var(--muted); font-size: 0.68rem; font-weight: 700; line-height: 1; text-transform: lowercase; cursor: help;
  }
  .info-pop {
    margin-top: 6px; padding: 7px 10px; border-radius: 8px; background: var(--surface-2);
    border: 1px solid var(--border); color: var(--primary-text-color); font-size: 0.76rem;
    font-weight: 400; line-height: 1.35; text-transform: none; letter-spacing: 0;
  }
  .touch-chart { touch-action: pan-y; user-select: none; -webkit-user-select: none; cursor: crosshair; }
  .touch-legend {
    width: 100%; background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 6px 8px; min-height: 36px; text-align: left; color: inherit; font: inherit; cursor: pointer;
  }
  .touch-legend:hover, .touch-legend.active { background: var(--surface-2); border-color: var(--accent); }
  .pwa-modal-backdrop {
    position: fixed; inset: 0; z-index: 90; background: rgba(0, 0, 0, 0.56);
    backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    display: flex; align-items: flex-end; justify-content: center; padding: 16px;
    padding-bottom: max(16px, env(safe-area-inset-bottom));
  }
  .pwa-modal, .detail-modal {
    width: 100%; max-width: 480px; max-height: 86vh; overflow-y: auto;
    background: var(--ha-ui-glass-elevated); border: 1px solid var(--ha-ui-glass-border);
    border-radius: 18px; padding: 18px;
    box-shadow: var(--ha-ui-glass-highlight), var(--ha-ui-shadow-float);
  }
  .detail-modal { max-width: 680px; }
  @media (min-width: 640px) { .pwa-modal-backdrop { align-items: center; } }
  @media (pointer: coarse) {
    button, select, input, .ha-seg-btn, .ha-status-pill { min-height: 44px; }
    .info-btn { min-width: 44px; min-height: 44px; }
  }
  .asset-logo-wrap {
    position: relative; width: 30px; height: 30px; border-radius: 9px; flex-shrink: 0;
    background: color-mix(in srgb, var(--accent) 14%, var(--surface-2));
    color: var(--accent); display: inline-flex; align-items: center; justify-content: center;
    font-size: 0.7rem; font-weight: 700; overflow: hidden; border: 1px solid var(--border);
  }
  .asset-logo-wrap img { width: 100%; height: 100%; object-fit: cover; display: block; background: var(--surface); }
  .fh-info-tip {
    display: inline-flex; align-items: center; justify-content: center; width: 16px; height: 16px;
    border-radius: 50%; border: 1px solid var(--border); font-size: 0.65rem; font-weight: 700;
    color: var(--muted); cursor: help; vertical-align: middle;
  }
  .fh-skel { border-radius: 8px; background: var(--surface-2); opacity: 0.65; animation: fh-pulse 1.4s ease-in-out infinite; }
  @keyframes fh-pulse { 0%, 100% { opacity: 0.45; } 50% { opacity: 0.85; } }
  .clickable-row { cursor: pointer; border-radius: 8px; }
  .clickable-row:hover { background: var(--surface-2); }
  .ha-desktop-action { display: none !important; }
  @media (min-width: 640px) {
    .ha-desktop-action { display: inline-flex !important; }
  }
  @media (prefers-reduced-motion: reduce) {
    .ha-seg-btn, .ha-briefing-item, .ha-disclosure > summary::after, button, .bar-fill, .ha-spin, svg circle, svg path {
      transition: none !important;
      animation: none !important;
    }
  }
`,
];
