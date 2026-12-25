# Getting Started

## Prerequisites

- Home Assistant Core **2026.12.0** or newer
- HACS / Home Assistant Marketplace (recommended) or manual install into `/config/custom_components/finance_hub`

## Installation

1. Add `https://github.com/FaserF/ha-finance-hub` via Home Assistant Marketplace / HACS and download **Finance & Banking Hub**.
2. Restart Home Assistant.
3. Open **Settings → Devices & Services → Add Integration** and search for **Finance & Banking Hub**.
4. Accept the data processing summary (all banking credentials remain strictly local in HA's encrypted config entry storage).
5. Select your bank, broker, or provider and complete the guided flow.

## Configuration Parameters

Key options in **Settings → Devices & Services → Finance Hub → Configure**:

| Option | Default | Description |
| :--- | :--- | :--- |
| `scan_interval` | provider default | Polling interval in seconds |
| `transaction_days` | `30` | Lookback window for transaction sync |
| `fetch_transactions` | `true` | Enable transaction history polling |
| `tan_medium` | `""` | Preferred TAN medium for FinTS 3.0 |
| `keep_cached_on_unavailable` | `true` | Keep last valid values during transient outages |

## Removal Instructions

1. Go to **Settings → Devices & Services → Finance & Banking Hub**.
2. Open the entry menu (`⋮`) and select **Delete**.
3. Optionally remove the integration from Home Assistant Marketplace / HACS and restart Home Assistant.
