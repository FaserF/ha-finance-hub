# Troubleshooting & FAQ

## Common Setup Errors

- `cannot_connect` / `cannot_connect_addon`: Verify endpoint URL, firewall rules, and whether the companion add-on is running.
- `invalid_auth` / `invalid_pin`: Double-check credentials. After 3 failed FinTS PIN attempts, banks may lock online banking.
- `invalid_server_url` / `invalid_redirect_url`: HTTPS is required (except `http://localhost` for local OAuth callbacks).
- `invalid_key` / `missing_app_id`: Upload an unencrypted RSA `.pem` key and supply the Enable Banking Application ID (UUID).
- `approval_pending`: Confirm the login prompt in the Trade Republic mobile app.
- **Trade Republic WS keepalive rejected (HTTP 401)**: Your `tr_session` token expired or was invalidated remotely. When a refresh token or companion add-on is configured, Finance & Banking Hub attempts one automatic rotation first. If it still fails, background WebSocket reconnects pause cleanly (single warning, no log spam) and Home Assistant opens a re-authentication prompt under **Settings → Devices & Services → Finance & Banking Hub**. For 24/7 persistence, prefer the companion add-on auth mode.
- **Duplicate auth repair issues**: Re-authentication now uses Home Assistant's built-in `config_entry_reauth_finance_hub` flow exclusively when `ConfigEntryAuthFailed` or `async_start_reauth` fires, and automatically clears any stale `auth_renewal_required` repair issue when re-authentication starts or succeeds.

## Diagnostics & Redaction

Download diagnostics from **Settings → Devices & Services → Finance & Banking Hub → ⋮ → Download diagnostics**. All sensitive credentials (`pin`, `password`, `api_key`, `ff_access_token`, `wapi_access_token`, `passcode`, tokens, private keys, IBANs, emails, and phone numbers) are automatically redacted.

## Data Handling & Privacy

- All provider credentials stay inside Home Assistant's encrypted config entry storage.
- Error/usage reporting via HA Sentinel is strictly opt-in and off by default.
- Network outages raise `UpdateFailedUnreachable` while keeping cached values when `keep_cached_on_unavailable` is enabled.
