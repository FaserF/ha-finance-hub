"""Coverage tests for repairs.py, ai_insights_sensor.py, and services_extra.py."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.ha_test_mocks import mock_submodule


def _ensure_repairs_base() -> None:
    """Install a real lightweight RepairsFlow base class when repairs is mocked."""
    mock_submodule("homeassistant.data_entry_flow")
    repairs_mod = sys.modules["homeassistant.components.repairs"]
    if isinstance(getattr(repairs_mod, "RepairsFlow", None), MagicMock):

        class _FakeRepairsFlow:
            def __init__(self) -> None:
                self.hass: Any = None

            def async_show_form(
                self,
                *,
                step_id: str,
                data_schema: Any = None,
                errors: dict[str, str] | None = None,
                description_placeholders: dict[str, str] | None = None,
            ) -> dict[str, Any]:
                return {
                    "type": "form",
                    "step_id": step_id,
                    "errors": errors or {},
                    "description_placeholders": description_placeholders or {},
                }

            def async_create_entry(
                self, *, title: str = "", data: dict[str, Any] | None = None
            ) -> dict[str, Any]:
                return {"type": "create_entry", "title": title, "data": data or {}}

            def async_abort(self, *, reason: str) -> dict[str, Any]:
                return {"type": "abort", "reason": reason}

        setattr(repairs_mod, "RepairsFlow", _FakeRepairsFlow)


_ensure_repairs_base()

from homeassistant.exceptions import HomeAssistantError  # noqa: E402

from custom_components.finance_hub import repairs  # noqa: E402
from custom_components.finance_hub.ai_insights_sensor import (  # noqa: E402
    build_ai_insight_sensors,
)
from custom_components.finance_hub.const import (  # noqa: E402
    CONF_BANK_CODE,
    CONF_CONNECTION_TYPE,
    CONF_EB_APP_ID,
    CONF_EB_ASPSP_NAME,
    CONF_EB_COUNTRY,
    CONF_EB_PRIVATE_KEY,
    CONF_EB_REDIRECT_URL,
    CONF_EB_SESSION_ID,
    CONF_EB_VALID_UNTIL,
    CONF_LOGIN,
    CONF_PIN,
    CONF_SERVER,
    CONF_TAN_MEDIUM,
    CONNECTION_TYPE_ENABLE_BANKING,
    CONNECTION_TYPE_TR_NATIVE,
    DOMAIN,
    SERVICE_SYNC_PAPERLESS,
)
from custom_components.finance_hub.hub_coordinator import (  # noqa: E402
    HUB_COORDINATOR_KEY,
)
from custom_components.finance_hub.services_extra import (  # noqa: E402
    register_extended_services,
)


def _make_entry(
    data: dict[str, Any], *, entry_id: str = "e1", title: str = "Bank"
) -> MagicMock:
    e = MagicMock(
        entry_id=entry_id,
        title=title,
        domain="legacy_bank",
        data=data,
        options={},
        disabled_by=None,
    )
    e.async_start_reauth = MagicMock()
    return e


def _make_hub(
    data: dict[str, Any] | None = None, store_data: dict[str, Any] | None = None
) -> MagicMock:
    store = MagicMock(
        data=store_data if store_data is not None else {},
        async_load=AsyncMock(),
        async_save=AsyncMock(),
        get_all_transactions=MagicMock(return_value=[]),
    )
    return MagicMock(
        last_update_success=True,
        data=data or {},
        config_entry=MagicMock(options={"ai_notify_service": "notify.mobile"}),
        _get_hub_options=MagicMock(return_value={"ai_notify_service": "notify.mobile"}),
        history_store=store,
        async_update_listeners=MagicMock(),
        async_recompute=AsyncMock(),
    )


def _capture_services(hass: MagicMock) -> dict[str, Any]:
    handlers: dict[str, Any] = {}
    hass.services.async_register.side_effect = lambda domain, name, handler, **kw: (
        handlers.__setitem__(f"{domain}.{name}", handler)
    )
    register_extended_services(hass)
    return handlers


def test_extract_code_and_state() -> None:
    assert repairs._extract_code_and_state("  abc123  ") == ("abc123", None)
    assert repairs._extract_code_and_state(
        "https://cb.example/?code=xyz&state=st1"
    ) == ("xyz", "st1")
    assert repairs._extract_code_and_state("https://cb.example/?code=only") == (
        "only",
        None,
    )


@pytest.mark.asyncio
async def test_repair_flow_missing_entry_and_routing(mock_hass: MagicMock) -> None:
    mock_hass.config_entries.async_get_entry.return_value = None
    flow = repairs.FinTSRepairFlow("auth_renewal_required_e1", "e1")
    flow.hass = mock_hass
    with patch.object(repairs.ir, "async_delete_issue") as del_issue:
        assert (await flow.async_step_init())["reason"] == "entry_not_found"
        del_issue.assert_called_once_with(mock_hass, DOMAIN, "auth_renewal_required_e1")
    assert (await flow.async_step_renew_traderepublic())["reason"] == "entry_not_found"
    assert (await flow.async_step_renew_psd2())["reason"] == "entry_not_found"
    assert (await flow.async_step_renew_fints())["reason"] == "entry_not_found"

    tr_entry = _make_entry(
        {CONF_CONNECTION_TYPE: CONNECTION_TYPE_TR_NATIVE}, title="TR"
    )
    mock_hass.config_entries.async_get_entry.return_value = tr_entry
    tr_flow = repairs.FinTSRepairFlow("issue_tr", "e1")
    tr_flow.hass = mock_hass
    assert (await tr_flow.async_step_init())["step_id"] == "renew_traderepublic"
    with patch.object(repairs.ir, "async_delete_issue"):
        assert (await tr_flow.async_step_renew_traderepublic({}))[
            "type"
        ] == "create_entry"
    tr_entry.async_start_reauth.assert_called_once_with(mock_hass)


@pytest.mark.asyncio
async def test_repair_flow_psd2_paths(mock_hass: MagicMock) -> None:
    entry = _make_entry(
        {
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_ENABLE_BANKING,
            CONF_EB_APP_ID: "app1",
            CONF_EB_PRIVATE_KEY: "pem",
            CONF_EB_ASPSP_NAME: "ING",
            CONF_EB_COUNTRY: "DE",
            CONF_EB_REDIRECT_URL: "https://example.com/cb",
        }
    )
    mock_hass.config_entries.async_get_entry.return_value = entry
    mock_hass.config_entries.async_reload = AsyncMock()
    eb_client = MagicMock(
        async_start_auth=AsyncMock(side_effect=RuntimeError("boom")),
        async_create_session=AsyncMock(side_effect=RuntimeError("bad")),
    )
    flow = repairs.FinTSRepairFlow("psd2_consent_expiring_e1", "e1")
    flow.hass = mock_hass
    with patch.object(repairs, "EnableBankingClient", return_value=eb_client):
        res = await flow.async_step_init()
        assert res["step_id"] == "renew_psd2"
        assert res["errors"] is not None and res["errors"]["base"] == "cannot_connect"

        eb_client.async_start_auth = AsyncMock(return_value="https://bank/auth")
        res = await flow.async_step_renew_psd2({"eb_code": "   "})
        assert res["errors"] is not None and res["errors"]["eb_code"] == "missing_auth_code"
        assert flow._auth_url == "https://bank/auth"

        res = await flow.async_step_renew_psd2(
            {"eb_code": "https://cb/?code=ok&state=wrong"}
        )
        assert res["errors"] is not None and res["errors"]["base"] == "invalid_auth"

        res = await flow.async_step_renew_psd2(
            {"eb_code": f"https://cb/?code=ok&state={flow._oauth_state}"}
        )
        assert res["errors"] is not None and res["errors"]["base"] == "cannot_connect"

        eb_client.async_create_session = AsyncMock(
            return_value={"session_id": "s2", "access": {"valid_until": "2027-01-01"}}
        )
        with patch.object(repairs.ir, "async_delete_issue") as del_issue:
            res = await flow.async_step_renew_psd2({"eb_code": "direct_code"})
        assert res["type"] == "create_entry" and del_issue.call_count == 2
        updated = mock_hass.config_entries.async_update_entry.call_args.kwargs["data"]
        assert updated[CONF_EB_SESSION_ID] == "s2"
        assert updated[CONF_EB_VALID_UNTIL] == "2027-01-01"
        mock_hass.config_entries.async_reload.assert_awaited_once_with("e1")


@pytest.mark.asyncio
async def test_repair_flow_fints_and_legacy(mock_hass: MagicMock) -> None:
    entry = _make_entry(
        {
            CONF_BANK_CODE: "37050198",
            CONF_LOGIN: "u",
            CONF_PIN: "old",
            CONF_SERVER: "https://fints",
            CONF_TAN_MEDIUM: "Phone",
        }
    )
    mock_hass.config_entries.async_get_entry.return_value = entry
    mock_hass.config_entries.async_reload = AsyncMock()
    fints_client = MagicMock(
        async_fetch_all_data=AsyncMock(side_effect=RuntimeError("bad pin"))
    )
    flow = repairs.FinTSRepairFlow("auth_renewal_required_e1", "e1")
    flow.hass = mock_hass
    with patch.object(repairs, "FinTSClient", return_value=fints_client):
        assert (await flow.async_step_init())["step_id"] == "renew_fints"
        err_res = await flow.async_step_renew_fints({CONF_PIN: "new"})
        assert err_res["errors"] is not None and err_res["errors"]["base"] == "invalid_auth"
        fints_client.async_fetch_all_data = AsyncMock(return_value={})
        with patch.object(repairs.ir, "async_delete_issue"):
            res = await flow.async_step_renew_fints(
                {CONF_PIN: "new", CONF_TAN_MEDIUM: "App"}
            )
        assert res["type"] == "create_entry"
        data = mock_hass.config_entries.async_update_entry.call_args.kwargs["data"]
        assert data[CONF_PIN] == "new" and data[CONF_TAN_MEDIUM] == "App"

    old_entry = _make_entry({}, entry_id="old1", title="Old Bank")
    old_entry.disabled_by = "integration"
    mock_hass.config_entries.async_get_entry.return_value = old_entry
    mock_hass.config_entries.async_remove = AsyncMock()
    leg = await repairs.async_create_fix_flow(mock_hass, "migrated_fints_old1", None)
    assert isinstance(leg, repairs.LegacyMigratedRepairFlow)
    leg.hass = mock_hass
    assert (await leg.async_step_init())["step_id"] == "confirm"
    with patch.object(repairs.ir, "async_delete_issue"):
        assert (await leg.async_step_confirm({}))["type"] == "create_entry"
    mock_hass.config_entries.async_remove.assert_awaited_once_with("old1")

    fix = await repairs.async_create_fix_flow(
        mock_hass, "psd2_consent_expiring_ab", None
    )
    assert isinstance(fix, repairs.FinTSRepairFlow) and fix._entry_id == "ab"


def test_ai_insights_sensors() -> None:
    forecast, yoy, anomalies = build_ai_insight_sensors(_make_hub(store_data={}))
    assert forecast.native_value is None and yoy.native_value is None
    assert anomalies.native_value == 0

    hub_full = _make_hub(
        store_data={
            "ai_insights": {
                "forecast": {"projected_12m_savings": 1234.567, "note": "ok"},
                "yoy": {"savings_rate_pct": 21.36},
                "anomalies": {"count": 3, "items": ["x"]},
            }
        }
    )
    forecast, yoy, anomalies = build_ai_insight_sensors(hub_full)
    assert forecast.native_value == 1234.57
    assert forecast.extra_state_attributes is not None and forecast.extra_state_attributes["note"] == "ok"
    assert yoy.native_value == 21.4
    assert yoy.extra_state_attributes is not None and yoy.extra_state_attributes["savings_rate_pct"] == 21.36
    assert anomalies.native_value == 3 and anomalies.extra_state_attributes is not None and anomalies.extra_state_attributes[
        "items"
    ] == ["x"]


@pytest.mark.asyncio
async def test_services_extra_brokers_and_receipt(mock_hass: MagicMock) -> None:
    with patch(
        "custom_components.finance_hub.receipt_sync.async_ingest_grocery_receipt",
        new=AsyncMock(return_value={"ok": True}),
    ) as ingest:
        handlers = _capture_services(mock_hass)
        res = await handlers[f"{DOMAIN}.ingest_receipt"](
            SimpleNamespace(data={"receipt_id": "r1"})
        )
    assert res == {"ok": True}
    ingest.assert_awaited_once()

    coord = MagicMock(async_request_refresh=AsyncMock())
    coord.client = MagicMock(
        cancel_order=AsyncMock(),
        cancel_all_orders=AsyncMock(),
        place_order=AsyncMock(),
        close_position=AsyncMock(),
    )
    with patch(
        "custom_components.finance_hub.services_extra._resolve_provider_coord",
        return_value=coord,
    ):
        await handlers[f"{DOMAIN}.trading212_cancel_order"](
            SimpleNamespace(data={"order_id": "1", "confirm_live": True})
        )
        await handlers[f"{DOMAIN}.trading212_cancel_all_orders"](
            SimpleNamespace(data={"confirm_live": False})
        )
        await handlers[f"{DOMAIN}.alpaca_place_order"](
            SimpleNamespace(
                data={
                    "symbol": "AAPL",
                    "side": "buy",
                    "order_type": "limit",
                    "time_in_force": "day",
                    "qty": 2,
                    "limit_price": 150.0,
                    "confirm_live": True,
                }
            )
        )
        await handlers[f"{DOMAIN}.alpaca_cancel_order"](
            SimpleNamespace(data={"order_id": "99"})
        )
        await handlers[f"{DOMAIN}.alpaca_close_position"](
            SimpleNamespace(data={"symbol": "AAPL", "percentage": 50})
        )
    coord.client.cancel_order.assert_awaited()
    coord.client.cancel_all_orders.assert_awaited_once_with(confirm_live=False)
    coord.client.place_order.assert_awaited_once()
    coord.client.close_position.assert_awaited_once()


@pytest.mark.asyncio
async def test_services_extra_hub_services(mock_hass: MagicMock) -> None:
    handlers = _capture_services(mock_hass)
    for name in (
        SERVICE_SYNC_PAPERLESS,
        "generate_ai_insights",
        "set_exclusion",
        "review_quarantine",
        "recompute_auto_budgets",
    ):
        with pytest.raises(HomeAssistantError):
            await handlers[f"{DOMAIN}.{name}"](SimpleNamespace(data={}))

    txs: dict[str, Any] = {
        "p1": {"source": "paperless_pending"},
        "t1": {"paperless_doc_id": 5, "invoice_ref": "INV-1", "amount": -10},
    }
    hub = _make_hub(
        data={"transactions": [], "own_ibans": ["DE1"], "own_names": ["Me"]},
        store_data={
            "transactions": txs,
            "exclusions": [{"item_type": "tx", "item_id": "t1", "status": "excluded"}],
            "quarantine_queue": {
                "snapshot:2026-01-01": {
                    "item_type": "snapshot",
                    "original": {"net_worth": 100.0},
                },
                "tx:9": {"item_type": "tx"},
            },
            "snapshots": {},
            "budgets": {},
        },
    )
    mock_hass.data[DOMAIN] = {HUB_COORDINATOR_KEY: hub}

    with (
        patch(
            "custom_components.finance_hub.paperless_sync.async_fetch_paperless_documents",
            new=AsyncMock(return_value=[{"id": 1}]),
        ),
        patch(
            "custom_components.finance_hub.paperless_sync.async_fetch_lookup_maps",
            new=AsyncMock(return_value={"custom_fields": {}}),
        ),
        patch(
            "custom_components.finance_hub.paperless_sync.resolve_document_lookups",
            return_value={"id": 1},
        ),
        patch(
            "custom_components.finance_hub.paperless_sync.extract_invoice_metadata",
            return_value={"doc_id": 1},
        ),
        patch(
            "custom_components.finance_hub.paperless_sync.reconcile_invoices_with_history",
            return_value={"matched": 1, "needs_save": True},
        ),
    ):
        stats = await handlers[f"{DOMAIN}.{SERVICE_SYNC_PAPERLESS}"](
            SimpleNamespace(
                data={
                    "paperless_url": "https://p",
                    "api_token": "tok",
                    "reset_links": True,
                }
            )
        )
    assert (
        stats["reset_removed"] == 2
        and "p1" not in txs
        and "paperless_doc_id" not in txs["t1"]
    )

    with patch(
        "custom_components.finance_hub.ai_insights.async_generate_ai_insights",
        new=AsyncMock(return_value={"forecast": {}, "yoy": {}}),
    ) as gen:
        res = await handlers[f"{DOMAIN}.generate_ai_insights"](
            SimpleNamespace(data={"kind": "all", "notify": True})
        )
    assert res["ok"] is True and res["keys"] == ["forecast", "yoy"]
    assert gen.await_args.kwargs["notify_service"] == "notify.mobile"

    assert (
        await handlers[f"{DOMAIN}.set_exclusion"](
            SimpleNamespace(
                data={"item_type": "tx", "item_id": "t1", "action": "approve"}
            )
        )
    )["ok"] is True
    assert hub.history_store.data["exclusions"][0]["status"] == "approved"
    await handlers[f"{DOMAIN}.set_exclusion"](
        SimpleNamespace(data={"item_type": "tx", "item_id": "t1", "action": "revert"})
    )
    assert hub.history_store.data["exclusions"] == []

    with pytest.raises(HomeAssistantError):
        await handlers[f"{DOMAIN}.review_quarantine"](
            SimpleNamespace(data={"item_id": "missing", "decision": "keep_repaired"})
        )
    await handlers[f"{DOMAIN}.review_quarantine"](
        SimpleNamespace(
            data={"item_id": "snapshot:2026-01-01", "decision": "restore_original"}
        )
    )
    assert hub.history_store.data["snapshots"]["2026-01-01"] == {"net_worth": 100.0}
    await handlers[f"{DOMAIN}.review_quarantine"](
        SimpleNamespace(data={"item_id": "tx:9", "decision": "keep_repaired"})
    )
    assert hub.history_store.data["quarantine_queue"]["tx:9"]["status"] == "approved"

    with patch(
        "custom_components.finance_hub.analytics.compute_auto_budgets",
        return_value={"groceries": 400.0},
    ):
        res = await handlers[f"{DOMAIN}.recompute_auto_budgets"](
            SimpleNamespace(data={"months": 6})
        )
    assert res == {"ok": True, "budgets": {"groceries": 400.0}}
