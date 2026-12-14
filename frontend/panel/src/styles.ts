import { css } from "lit";

export const panelStyles = css`
  :host {
    display: block;
    min-height: 100vh;
    background: var(--primary-background-color, #0f172a);
    color: var(--primary-text-color, #f8fafc);
    font-family: var(--paper-font-body1_-_font-family, system-ui, -apple-system, sans-serif);
    --accent: var(--primary-color, #6366f1);
    --pos: #10b981;
    --neg: #ef4444;
    --warn: #f59e0b;
    --cyan: #06b6d4;
    --surface: var(--card-background-color, #1e293b);
    --surface-2: var(--secondary-background-color, rgba(148, 163, 184, 0.08));
    --border: var(--divider-color, rgba(148, 163, 184, 0.16));
    --muted: var(--secondary-text-color, #94a3b8);
  }
  * { box-sizing: border-box; }
  .wrap { max-width: 1240px; margin: 0 auto; padding: 20px 18px 48px; }
  header {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 18px;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand-mark {
    width: 36px; height: 36px; border-radius: 10px;
    background: linear-gradient(135deg, #6366f1, #06b6d4);
    display: grid; place-items: center; color: #fff; font-weight: 800; font-size: 1.05rem;
    box-shadow: 0 4px 14px rgba(99, 102, 241, 0.35);
  }
  h1 { margin: 0; font-size: 1.3rem; letter-spacing: -0.02em; font-weight: 700; }
  .sub { font-size: 0.78rem; color: var(--muted); }
  .nav {
    display: flex; flex-wrap: wrap; gap: 6px;
    background: var(--surface); border: 1px solid var(--border);
    padding: 4px; border-radius: 12px;
  }
  button {
    border: 1px solid var(--border); border-radius: 9px; padding: 7px 13px;
    cursor: pointer; font: inherit; font-size: 0.84rem; font-weight: 500;
    background: var(--surface); color: var(--primary-text-color);
    transition: background 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
  }
  button:hover:not(:disabled) { border-color: var(--accent); }
  button:disabled { opacity: 0.55; cursor: not-allowed; }
  .nav button { border: none; background: transparent; padding: 7px 12px; }
  .nav button.active {
    background: var(--accent); color: var(--text-primary-color, #fff); font-weight: 600;
    box-shadow: 0 2px 8px rgba(99, 102, 241, 0.28);
  }
  button.primary { background: var(--accent); color: #fff; border-color: transparent; font-weight: 600; }
  button.sm { padding: 4px 10px; font-size: 0.76rem; border-radius: 7px; }
  button.sm.active { background: var(--accent); color: #fff; border-color: transparent; font-weight: 600; }

  .card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 16px; padding: 18px; margin-bottom: 14px;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.04);
  }
  .card-head {
    display: flex; flex-wrap: wrap; justify-content: space-between;
    align-items: center; gap: 10px; margin-bottom: 12px;
  }
  .card-title { margin: 0; font-size: 0.98rem; font-weight: 700; letter-spacing: -0.01em; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 14px; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; margin-bottom: 14px; }
  .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px; }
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
  .pill.accent { background: rgba(99, 102, 241, 0.16); color: var(--accent); }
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
    background: var(--surface); border: 1px solid var(--border); border-radius: 13px;
  }
  .filter-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .filter-label {
    font-size: 0.72rem; font-weight: 700; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--muted);
  }
  .filter-bar select { padding: 5px 10px; font-size: 0.81rem; border-radius: 8px; }
`;
