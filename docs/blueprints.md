# Automation Blueprints

Four ready-to-use blueprints live under `blueprints/automation/finance_hub/`:

1. **`budget_alert_notify.yaml`** — notifies when a remaining-budget sensor drops below `threshold_eur`.
2. **`contract_cancellation_notify.yaml`** — notifies when a confirmed contract approaches its cancellation deadline (`finance_hub_contract_cancellation_due`).
3. **`reauth_2fa_notify.yaml`** — notifies when a connectivity entity stays `off` for 5 minutes or a `finance_hub` repair issue is created (`repairs_issue_registry_updated`).
4. **`transaction_notify.yaml`** — notifies on new transactions whose absolute amount meets `min_amount`.

## Inputs

Every blueprint uses generic Home Assistant inputs:

- `notify_service`: target notify action (default: `notify.persistent_notification`).
- `quiet_hours_entity`: optional `binary_sensor` entity ID; skips delivery when its state is `'on'`.
