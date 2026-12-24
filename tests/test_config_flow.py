"""Test config flow and options flow in ha-fints."""

from unittest.mock import AsyncMock, patch

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.finance_hub.config_flow import (
    FinTSConfigFlow,
    FinTSOptionsFlowHandler,
)
from custom_components.finance_hub.const import (
    CONF_BANK_CODE,
    CONF_LOGIN,
    CONF_PIN,
    CONF_PRODUCT_ID,
    CONF_SCAN_INTERVAL,
    CONF_SERVER,
    CONF_TRANSACTION_DAYS,
)


async def test_config_flow_user_form(mock_hass):
    """Test user step shows schema form initially."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    result = await flow.async_step_user(None)
    assert result["type"] == "form"
    assert result["step_id"] == "user"


async def test_config_flow_user_success(mock_hass):
    """Test user step creates entry on valid credentials."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    user_input = {
        CONF_BANK_CODE: "37050198",
        CONF_LOGIN: "testuser",
        CONF_PIN: "secret123",
        CONF_SERVER: "https://fints.bank.de/fints",
    }

    with patch(
        "custom_components.finance_hub.config_flow.FinTSClient.async_connect_and_test",
        AsyncMock(return_value=[]),
    ):
        result = await flow.async_step_fints_setup(user_input)
        assert result["type"] == "form"
        assert result["step_id"] == "privacy"
        result = await flow.async_step_privacy({"privacy_accepted": True})
        assert result["type"] == "create_entry"
        assert result["title"] == "FinTS 37050198 (te****er)"
        assert result["data"][CONF_BANK_CODE] == "37050198"


async def test_config_flow_user_invalid_auth(mock_hass):
    """Test user step returns invalid_auth on bad credentials."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    user_input = {
        CONF_BANK_CODE: "37050198",
        CONF_LOGIN: "testuser",
        CONF_PIN: "wrong_pin",
        CONF_SERVER: "https://fints.bank.de/fints",
    }

    with patch(
        "custom_components.finance_hub.config_flow.FinTSClient.async_connect_and_test",
        AsyncMock(side_effect=ConfigEntryAuthFailed("Invalid PIN")),
    ):
        result = await flow.async_step_fints_setup(user_input)
        assert result["type"] == "form"
        assert result["errors"]["base"] == "invalid_auth"


async def test_config_flow_user_cannot_connect(mock_hass):
    """Test user step returns cannot_connect on server error."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    user_input = {
        CONF_BANK_CODE: "37050198",
        CONF_LOGIN: "testuser",
        CONF_PIN: "secret123",
        CONF_SERVER: "https://offline.bank.de/fints",
    }

    with patch(
        "custom_components.finance_hub.config_flow.FinTSClient.async_connect_and_test",
        AsyncMock(side_effect=UpdateFailed("Timeout")),
    ):
        result = await flow.async_step_fints_setup(user_input)
        assert result["type"] == "form"
        assert result["errors"]["base"] == "cannot_connect"


async def test_config_flow_reauth(mock_hass, mock_config_entry):
    """Test reauth flow."""
    mock_hass.config_entries.async_get_entry.return_value = mock_config_entry

    flow = FinTSConfigFlow()
    flow.hass = mock_hass
    flow.context = {"entry_id": mock_config_entry.entry_id}

    result = await flow.async_step_reauth(mock_config_entry.data)
    assert result["type"] == "form"
    assert result["step_id"] == "reauth_confirm"

    with patch(
        "custom_components.finance_hub.config_flow.FinTSClient.async_connect_and_test",
        AsyncMock(return_value=[]),
    ):
        confirm_result = await flow.async_step_reauth_confirm({CONF_PIN: "new_secret"})
        assert confirm_result["type"] == "abort"
        assert confirm_result["reason"] == "reauth_successful"


async def test_options_flow(mock_hass, mock_config_entry):
    """Test options flow form and submission."""
    mock_hass.config_entries.async_entries.return_value = []
    flow = FinTSOptionsFlowHandler(mock_config_entry)
    flow.hass = mock_hass

    form_result = await flow.async_step_init(None)
    assert form_result["type"] == "form"
    assert form_result["step_id"] == "init"

    user_input = {
        CONF_SCAN_INTERVAL: 7200,
        CONF_TRANSACTION_DAYS: 60,
        CONF_PRODUCT_ID: "CUSTOM_PRODUCT_ID",
    }
    submit_result = await flow.async_step_init(user_input)
    assert submit_result["type"] == "create_entry"
    assert submit_result["data"][CONF_SCAN_INTERVAL] == 7200
    assert submit_result["data"][CONF_TRANSACTION_DAYS] == 60


async def test_config_flow_import_success(mock_hass):
    """Test importing official HA FinTS YAML format."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    yaml_input = {
        "bank_identification_number": 50010517,
        "username": "ing_user_123",
        "pin": "secret_pin",
        "url": "https://fints.ing.de/fints/",
        "accounts": [
            {
                "account": "DE51500105175448220781",
                "name": "ING Girokonto",
            }
        ],
    }

    with patch(
        "custom_components.finance_hub.config_flow.FinTSClient.async_connect_and_test",
        AsyncMock(return_value=[]),
    ):
        result = await flow.async_step_import(yaml_input)
        assert result["type"] == "form"
        assert result["step_id"] == "privacy"
        result = await flow.async_step_privacy({"privacy_accepted": True})
        assert result["type"] == "create_entry"
        assert result["title"] == "FinTS 50010517 (in********23)"
        assert result["data"][CONF_BANK_CODE] == "50010517"
        assert result["data"][CONF_LOGIN] == "ing_user_123"
        assert result["data"][CONF_SERVER] == "https://fints.ing.de/fints/"
        assert (
            result["data"]["account_names"]["DE51500105175448220781"] == "ING Girokonto"
        )


async def test_config_flow_import_missing_params(mock_hass):
    """Test import aborts on missing parameters."""
    flow = FinTSConfigFlow()
    flow.hass = mock_hass

    result = await flow.async_step_import({"username": "user"})
    assert result["type"] == "abort"
    assert result["reason"] == "missing_parameters"


def test_options_flow_disables_automatic_reload() -> None:
    """FinTSOptionsFlowHandler must disable automatic_reload because __init__.py registers an update listener."""
    assert getattr(FinTSOptionsFlowHandler, "automatic_reload", False) is False


def test_hub_options_schema_filters_stale_included_ids_and_empty_ai_entity() -> None:
    """build_hub_options_schema must drop stale/self entry IDs and skip empty EntitySelector default."""
    from types import SimpleNamespace

    from custom_components.finance_hub import options_flow_schemas as ofs
    from custom_components.finance_hub.const import CONF_AI_ENTITY_ID
    from custom_components.finance_hub.hub_coordinator import (
        CONF_INCLUDED_FINTS_ENTRIES,
    )

    recorded_defaults: dict[str, object] = {}

    def _capture_optional(key: str, *args: object, **kwargs: object) -> str:
        if "default" in kwargs:
            recorded_defaults[key] = kwargs["default"]
        return key

    fints_entries = [SimpleNamespace(entry_id="bank_1", title="ING")]
    with patch.object(ofs.vol, "Optional", side_effect=_capture_optional):
        ofs.build_hub_options_schema(
            {
                CONF_INCLUDED_FINTS_ENTRIES: ["bank_1", "hub_self_id"],
                CONF_AI_ENTITY_ID: "",
            },
            fints_entries=fints_entries,
            tr_entries=[],
            t212_entries=[],
            include_paper=False,
            hub_coord=None,
        )
    assert recorded_defaults[CONF_INCLUDED_FINTS_ENTRIES] == ["bank_1"]
    assert CONF_AI_ENTITY_ID not in recorded_defaults
