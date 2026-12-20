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
    --cyan: #06b6d4;
  }
  button {
    border: 1px solid var(--border); border-radius: 9px; padding: 7px 13px;
    cursor: pointer; font: inherit; font-size: 0.84rem; font-weight: 500;
    background: var(--surface); color: var(--primary-text-color);
    transition: background 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
  }
  button:hover:not(:disabled) { border-color: var(--accent); }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  button.primary { background: var(--accent); color: var(--accent-fg, #fff); border-color: transparent; font-weight: 600; }
  button.sm { padding: 4px 10px; font-size: 0.76rem; border-radius: 7px; }
  button.sm.active { background: var(--accent); color: var(--accent-fg, #fff); border-color: transparent; font-weight: 600; }

  .card {
    background: var(--ha-ui-glass-bg);
    border: 1px solid var(--ha-ui-glass-border);
    border-radius: var(--card-radius, 14px);
    padding: 16px;
    margin-bottom: 12px;
    box-shadow: var(--ha-ui-glass-highlight), var(--ha-card-box-shadow, 0 4px 18px rgba(0, 0, 0, 0.08));
    backdrop-filter: var(--ha-ui-glass-blur);
    -webkit-backdrop-filter: var(--ha-ui-glass-blur);
    transition: transform var(--ha-ui-spring-fast), border-color 180ms ease;
  }
  .card-head {
    display: flex; flex-wrap: wrap; justify-content: space-between;
    align-items: center; gap: 10px; margin-bottom: 12px;
  }
  .card-title { margin: 0; font-size: 0.98rem; font-weight: 700; letter-spacing: -0.01em; }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; margin-bottom: 12px; }
  @media (min-width: 640px) {
    .grid { grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 14px; }
    .grid-2 { grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; margin-bottom: 14px; }
  }
  .kpi {
    background: var(--ha-ui-glass-bg);
    border: 1px solid var(--ha-ui-glass-border);
    border-radius: 14px;
    padding: 14px 16px;
    box-shadow: var(--ha-ui-glass-highlight);
    backdrop-filter: var(--ha-ui-glass-blur);
    -webkit-backdrop-filter: var(--ha-ui-glass-blur);
    transition: transform var(--ha-ui-spring-fast), border-color 180ms ease;
  }
  .kpi:hover {
    border-color: color-mix(in srgb, var(--accent) 36%, var(--ha-ui-glass-border));
    transform: translate3d(0, -1px, 0);
  }
  .k { font-size: 0.76rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; font-weight: 600; }
  .v { font-size: 1.28rem; font-weight: 700; margin-top: 4px; letter-spacing: -0.02em; }
  .v-sub { font-size: 0.78rem; color: var(--muted); margin-top: 3px; }
  .hero { font-size: 2.25rem; font-weight: 800; letter-spacing: -0.03em; margin: 4px 0 6px; }

  .pill {
    display: inline-flex; align-items: center; gap: 4px;
    font-size: 0.76rem; font-weight: 600; padding: 3px 9px; border-radius: 999px;
    background: var(--surface-2); color: var(--primary-text-color);
  }
  .pill.pos { background: rgba(16, 185, 129, 0.14); color: var(--pos); }
  .pill.neg { background: rgba(239, 68, 68, 0.14); color: var(--neg); }
  .pill.warn { background: rgba(245, 158, 11, 0.14); color: var(--warn); }
  .pill.accent {
    background: color-mix(in srgb, var(--accent) 18%, transparent);
    color: color-mix(in srgb, var(--accent) 75%, var(--primary-text-color));
  }
  .pos { color: var(--pos); }
  .neg { color: var(--neg); }

  .pills { display: flex; flex-wrap: wrap; gap: 5px; }
  .chart-wrap { position: relative; margin-top: 10px; }
  svg.chart { width: 100%; height: 210px; display: block; overflow: visible; }
  .chart-tooltip {
    display: flex; flex-wrap: wrap; gap: 14px; align-items: center;
    padding: 8px 12px; border-radius: 10px; background: var(--surface-2);
    border: 1px solid var(--border); font-size: 0.8rem; margin-bottom: 6px;
  }

  .donut-layout { display: flex; flex-wrap: wrap; align-items: center; gap: 22px; }
  .donut-legend { flex: 1; min-width: 180px; display: flex; flex-direction: column; gap: 8px; }
  .legend-row { display: flex; justify-content: space-between; align-items: center; font-size: 0.85rem; }
  .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 8px; }

  .bar-row { margin-bottom: 10px; }
  .bar-row-clickable { cursor: pointer; border-radius: 8px; padding: 4px 6px; margin: 0 -6px 6px; transition: background 140ms ease; }
  .bar-row-clickable:hover { background: var(--surface-2); }
  .bar-head { display: flex; justify-content: space-between; font-size: 0.84rem; margin-bottom: 4px; gap: 8px; }
  .bar-track { height: 8px; border-radius: 999px; background: var(--surface-2); overflow: hidden; }
  .bar-fill { height: 100%; border-radius: 999px; background: var(--accent); transition: width 0.25s ease; }
  .bar-fill.over { background: var(--neg); }

  .row-item {
    display: flex; justify-content: space-between; align-items: center; gap: 10px;
    padding: 9px 0; border-bottom: 1px solid var(--border); font-size: 0.87rem;
  }
  .row-item:last-child { border-bottom: none; }

  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
  th {
    text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--border);
    color: var(--muted); font-size: 0.74rem; text-transform: uppercase; letter-spacing: 0.04em;
    cursor: pointer; user-select: none; white-space: nowrap;
  }
  th:hover { color: var(--primary-text-color); }
  td { padding: 9px 8px; border-bottom: 1px solid var(--border); vertical-align: middle; }
  tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }

  .filters { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  input, select, textarea {
    padding: 8px 11px; border-radius: 9px; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--primary-text-color);
    font: inherit; font-size: 0.84rem;
  }
  select option { background: var(--surface); color: var(--primary-text-color); }
  textarea { width: 100%; resize: vertical; font-family: monospace; font-size: 0.8rem; }
  .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin-top: 10px; }
  .form-stack { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }

  .banner {
    padding: 10px 14px; border-radius: 10px; margin-bottom: 12px; font-size: 0.85rem;
    border: 1px solid var(--border); background: var(--surface-2);
  }
  .banner.err { border-color: rgba(239, 68, 68, 0.4); background: rgba(239, 68, 68, 0.1); color: var(--neg); }
  .banner.ok { border-color: rgba(16, 185, 129, 0.4); background: rgba(16, 185, 129, 0.1); color: var(--pos); }
  .empty { color: var(--muted); font-size: 0.85rem; padding: 12px 0; }

  .filter-bar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 10px; padding: 10px 14px; margin-bottom: 14px;
    background: var(--ha-ui-glass-bg); border: 1px solid var(--ha-ui-glass-border);
    border-radius: 14px;
    backdrop-filter: var(--ha-ui-glass-blur);
    -webkit-backdrop-filter: var(--ha-ui-glass-blur);
  }
  .filter-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .filter-label {
    font-size: 0.72rem; font-weight: 700; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--muted);
  }
  .filter-bar select { padding: 5px 10px; font-size: 0.81rem; border-radius: 8px; }
  .info-btn {
    display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    width: 18px; height: 18px; min-width: 18px; min-height: 18px; max-height: 18px;
    padding: 0; margin-left: 4px;
    border-radius: 50%; border: 1px solid var(--border);
    background: var(--surface-2); color: var(--muted);
    font-size: 0.68rem; font-weight: 700; line-height: 1; text-transform: lowercase;
    vertical-align: middle; cursor: help; touch-action: manipulation;
    -webkit-tap-highlight-color: transparent;
  }
  .info-btn:hover { border-color: var(--accent); color: var(--primary-text-color); }
  .info-pop {
    margin-top: 6px; padding: 7px 10px; border-radius: 8px;
    background: var(--surface-2); border: 1px solid var(--border);
    color: var(--primary-text-color); font-size: 0.76rem; font-weight: 400;
    line-height: 1.35; text-transform: none; letter-spacing: 0;
  }
  .touch-chart { touch-action: pan-y; user-select: none; -webkit-user-select: none; cursor: crosshair; }
  .touch-legend {
    width: 100%; background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 6px 8px; min-height: 36px; text-align: left; color: inherit; font: inherit;
    cursor: pointer; touch-action: manipulation; -webkit-tap-highlight-color: transparent;
    transition: background 0.14s ease, border-color 0.14s ease, transform 0.1s ease;
  }
  .touch-legend:hover, .touch-legend.active {
    background: var(--surface-2); border-color: var(--accent);
  }
  .touch-legend:active, button:active { transform: scale(0.98); }
  .pwa-modal-backdrop {
    position: fixed; inset: 0; z-index: 90; background: rgba(0, 0, 0, 0.56);
    backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    display: flex; align-items: flex-end; justify-content: center; padding: 16px;
    padding-bottom: max(16px, env(safe-area-inset-bottom));
  }
  .pwa-modal {
    width: 100%; max-width: 460px; background: var(--ha-ui-glass-elevated);
    border: 1px solid var(--ha-ui-glass-border);
    border-radius: 16px; padding: 18px;
    box-shadow: var(--ha-ui-glass-highlight), var(--ha-ui-shadow-float);
    backdrop-filter: var(--ha-ui-glass-blur); -webkit-backdrop-filter: var(--ha-ui-glass-blur);
    animation: ha-modal-in 240ms var(--ha-ui-spring) both;
  }
  @media (min-width: 640px) {
    .pwa-modal-backdrop { align-items: center; }
  }
  @media (pointer: coarse) {
    button:not(.info-btn):not(.sm), select, input { min-height: 44px; }
    button.sm { min-height: 36px; padding: 6px 11px; }
  }
  .asset-logo-wrap {
    position: relative; width: 28px; height: 28px; border-radius: 8px; flex-shrink: 0;
    background: color-mix(in srgb, var(--accent) 14%, var(--surface-2));
    color: var(--accent); display: inline-flex; align-items: center; justify-content: center;
    font-size: 0.72rem; font-weight: 700; overflow: hidden; border: 1px solid var(--border);
  }
  .asset-logo-wrap img {
    width: 100%; height: 100%; object-fit: cover; display: block; background: #fff;
  }
  .clickable-row {
    cursor: pointer; transition: background 0.14s ease; border-radius: 8px;
  }
  .clickable-row:hover {
    background: var(--surface-2);
  }
  .detail-modal {
    width: 100%; max-width: 680px; max-height: 86vh; overflow-y: auto;
    background: var(--ha-ui-glass-elevated); border: 1px solid var(--ha-ui-glass-border);
    border-radius: 16px; padding: 18px;
    box-shadow: var(--ha-ui-glass-highlight), var(--ha-ui-shadow-float);
    backdrop-filter: var(--ha-ui-glass-blur); -webkit-backdrop-filter: var(--ha-ui-glass-blur);
    animation: ha-modal-in 240ms var(--ha-ui-spring) both;
  }
`,
];
