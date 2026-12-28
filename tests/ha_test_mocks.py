"""Reusable Home Assistant stub classes and module setup for unit tests."""

from __future__ import annotations

import importlib.machinery
import sys
import types
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock


def install_platform_stubs() -> None:
    """Install lightweight Windows/optional-dependency stubs into sys.modules."""
    if sys.platform == "win32":
        if "fcntl" not in sys.modules:
            fcntl_mock = types.ModuleType("fcntl")
            fcntl_mock.LOCK_EX = 2  # type: ignore[attr-defined]
            fcntl_mock.LOCK_NB = 4  # type: ignore[attr-defined]
            fcntl_mock.LOCK_SH = 1  # type: ignore[attr-defined]
            fcntl_mock.LOCK_UN = 8  # type: ignore[attr-defined]
            fcntl_mock.flock = MagicMock()  # type: ignore[attr-defined]
            sys.modules["fcntl"] = fcntl_mock

        if "resource" not in sys.modules:
            resource_mock = types.ModuleType("resource")
            resource_mock.RLIMIT_NOFILE = 7  # type: ignore[attr-defined]
            resource_mock.getrlimit = MagicMock(return_value=(1024, 2048))  # type: ignore[attr-defined]
            resource_mock.setrlimit = MagicMock()  # type: ignore[attr-defined]
            sys.modules["resource"] = resource_mock

    if "voluptuous" not in sys.modules:
        vol_mock = MagicMock()
        vol_mock.__name__ = "voluptuous"
        vol_mock.__spec__ = None
        vol_mock.Schema = lambda schema, *args, **kwargs: schema
        vol_mock.Required = lambda key, *args, **kwargs: key
        vol_mock.Optional = lambda key, *args, **kwargs: key
        vol_mock.Coerce = lambda typ: typ
        vol_mock.In = lambda items: items
        vol_mock.All = lambda *validators: validators[0]
        vol_mock.Range = lambda **kwargs: kwargs
        sys.modules["voluptuous"] = vol_mock

    try:
        import fints  # noqa: F401
    except ImportError:
        fints_mod = types.ModuleType("fints")
        fints_client_mod = types.ModuleType("fints.client")
        fints_client_mod.FinTS3PinTanClient = MagicMock  # type: ignore[attr-defined]
        fints_exc_mod = types.ModuleType("fints.exceptions")

        class _MockFinTSError(Exception):
            pass

        class _MockFinTSClientPINError(_MockFinTSError):
            pass

        class _MockFinTSClientTemporaryAuthError(_MockFinTSError):
            pass

        class _MockFinTSConnectionError(_MockFinTSError):
            pass

        class _MockFinTSSCARequiredError(_MockFinTSError):
            pass

        class _MockFinTSUnsupportedOperation(_MockFinTSError):
            pass

        fints_exc_mod.FinTSError = _MockFinTSError  # type: ignore[attr-defined]
        fints_exc_mod.FinTSClientPINError = _MockFinTSClientPINError  # type: ignore[attr-defined]
        fints_exc_mod.FinTSClientTemporaryAuthError = _MockFinTSClientTemporaryAuthError  # type: ignore[attr-defined]
        fints_exc_mod.FinTSConnectionError = _MockFinTSConnectionError  # type: ignore[attr-defined]
        fints_exc_mod.FinTSSCARequiredError = _MockFinTSSCARequiredError  # type: ignore[attr-defined]
        fints_exc_mod.FinTSUnsupportedOperation = _MockFinTSUnsupportedOperation  # type: ignore[attr-defined]
        fints_mod.client = fints_client_mod  # type: ignore[attr-defined]
        fints_mod.exceptions = fints_exc_mod  # type: ignore[attr-defined]
        sys.modules["fints"] = fints_mod
        sys.modules["fints.client"] = fints_client_mod
        sys.modules["fints.exceptions"] = fints_exc_mod


def mock_submodule(name: str) -> None:
    """Recursively mock submodules to ensure they are available in sys.modules."""
    parts = name.split(".")
    for i in range(1, len(parts) + 1):
        full_name = ".".join(parts[:i])
        if full_name not in sys.modules:
            mock = MagicMock()
            mock.__name__ = full_name
            mock.__path__ = []
            mock.__spec__ = importlib.machinery.ModuleSpec(
                full_name, None, is_package=True
            )
            sys.modules[full_name] = mock
            if i > 1:
                parent_name = ".".join(parts[: i - 1])
                setattr(sys.modules[parent_name], parts[i - 1], mock)
        else:
            if not hasattr(sys.modules[full_name], "__path__"):
                sys.modules[full_name].__path__ = []
            if not hasattr(sys.modules[full_name], "__spec__"):
                sys.modules[full_name].__spec__ = None


@dataclass(frozen=True, kw_only=True)
class MockEntityDescription:
    """Base class for mocked entity descriptions."""

    key: str
    name: str | None = None
    icon: str | None = None
    entity_registry_enabled_default: bool = True
    entity_category: Any = None
    translation_key: str | None = None
    has_entity_name: bool = False
    device_class: Any = None
    native_unit_of_measurement: str | None = None
    state_class: Any = None


class MockEntity:
    """Base class for mocked Home Assistant entities."""

    _attr_has_entity_name: bool = False
    _attr_name: str | None = None
    _attr_unique_id: str | None = None
    _attr_device_info: dict[str, Any] | None = None
    _attr_extra_state_attributes: dict[str, Any] | None = None
    _attr_icon: str | None = None
    entity_description: Any = None
    hass: Any = None

    @property
    def name(self) -> str | None:
        if self._attr_name is not None:
            return self._attr_name
        if hasattr(self, "entity_description") and self.entity_description:
            return getattr(self.entity_description, "name", None)
        return None

    @property
    def unique_id(self) -> str | None:
        return self._attr_unique_id

    @property
    def device_info(self) -> dict[str, Any] | None:
        return self._attr_device_info

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._attr_extra_state_attributes

    def async_write_ha_state(self) -> None:
        pass


class MockCoordinatorEntity(MockEntity):
    """Base class for coordinator entities."""

    @classmethod
    def __class_getitem__(cls, _: Any) -> type:
        return cls

    def __init__(self, coordinator: Any) -> None:
        self.coordinator = coordinator
        self.hass = getattr(coordinator, "hass", None)

    @property
    def available(self) -> bool:
        if self.coordinator and hasattr(self.coordinator, "last_update_success"):
            return self.coordinator.last_update_success
        return True


class MockDataUpdateCoordinator:
    """Mock DataUpdateCoordinator."""

    @classmethod
    def __class_getitem__(cls, _: Any) -> type:
        return cls

    def __init__(
        self,
        hass: Any,
        logger: Any,
        *,
        name: str,
        update_interval: Any = None,
        update_method: Any = None,
    ) -> None:
        self.hass = hass
        self.logger = logger
        self.name = name
        self.update_interval = update_interval
        self.update_method = update_method
        self.data: Any = None
        self.last_update_success = True
        self._listeners: list[Any] = []

    def async_add_listener(self, update_callback: Any, context: Any = None) -> Any:
        self._listeners.append(update_callback)
        return lambda: self._listeners.remove(update_callback)

    async def async_refresh(self) -> None:
        if hasattr(self, "_async_update_data"):
            self.data = await self._async_update_data()

    async def async_request_refresh(self) -> None:
        await self.async_refresh()

    async def async_config_entry_first_refresh(self) -> None:
        await self.async_refresh()


class MockConfigFlow:
    """Mock ConfigFlow."""

    _domain: str | None = None

    def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls._domain = domain

    def __init__(self) -> None:
        self.hass: Any = None
        self._unique_id: str | None = None
        self.context: dict[str, Any] = {}

    async def async_set_unique_id(self, unique_id: str) -> None:
        self._unique_id = unique_id

    def _abort_if_unique_id_configured(self) -> None:
        pass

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
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders or {},
        }

    def async_create_entry(
        self,
        *,
        title: str,
        data: dict[str, Any],
        options: dict[str, Any] | None = None,
        description: str | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "type": "create_entry",
            "title": title,
            "data": data,
            "description": description,
            "description_placeholders": description_placeholders,
        }
        if options is not None:
            result["options"] = options
        return result

    def async_abort(self, *, reason: str) -> dict[str, Any]:
        return {"type": "abort", "reason": reason}


class MockOptionsFlow:
    """Mock OptionsFlow."""

    def __init__(self, config_entry: Any = None) -> None:
        self.config_entry = config_entry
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
            "data_schema": data_schema,
            "errors": errors or {},
            "description_placeholders": description_placeholders or {},
        }

    def async_create_entry(
        self, *, title: str = "", data: dict[str, Any]
    ) -> dict[str, Any]:
        return {"type": "create_entry", "title": title, "data": data}


class MockHomeAssistantError(Exception):
    pass


class MockConfigEntryAuthFailed(MockHomeAssistantError):
    pass


class MockUpdateFailed(MockHomeAssistantError):
    pass


class MockSensorEntity(MockEntity):
    _attr_native_value: Any = None
    _attr_native_unit_of_measurement: str | None = None
    _attr_state_class: Any = None
    _attr_device_class: Any = None

    @property
    def native_value(self) -> Any:
        return self._attr_native_value

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._attr_native_unit_of_measurement


class MockBinarySensorEntity(MockEntity):
    _attr_is_on: bool = False

    @property
    def is_on(self) -> bool:
        return self._attr_is_on


class MockButtonEntity(MockEntity):
    async def async_press(self) -> None:
        pass


def install_homeassistant_mocks() -> None:
    """Populate mocked homeassistant.* modules in sys.modules."""
    for mod in (
        "homeassistant.const",
        "homeassistant.core",
        "homeassistant.exceptions",
        "homeassistant.config_entries",
        "homeassistant.helpers.update_coordinator",
        "homeassistant.helpers.entity",
        "homeassistant.helpers.entity_platform",
        "homeassistant.helpers.config_validation",
        "homeassistant.helpers.device_registry",
        "homeassistant.helpers.entity_registry",
        "homeassistant.helpers.issue_registry",
        "homeassistant.helpers.event",
        "homeassistant.helpers.network",
        "homeassistant.helpers.aiohttp_client",
        "homeassistant.helpers.storage",
        "homeassistant.helpers.selector",
        "homeassistant.helpers.typing",
        "homeassistant.components.sensor",
        "homeassistant.components.binary_sensor",
        "homeassistant.components.button",
        "homeassistant.components.repairs",
        "homeassistant.components.file_upload",
        "homeassistant.components.http",
        "homeassistant.components.diagnostics",
    ):
        mock_submodule(mod)

    ha_typing: Any = sys.modules["homeassistant.helpers.typing"]
    ha_typing.ConfigType = dict[str, Any]
    ha_typing.DiscoveryInfoType = dict[str, Any]

    ha_const: Any = sys.modules["homeassistant.const"]
    ha_const.Platform = types.SimpleNamespace(
        SENSOR="sensor",
        BINARY_SENSOR="binary_sensor",
        BUTTON="button",
        UPDATE="update",
    )

    ha_core: Any = sys.modules["homeassistant.core"]
    ha_core.HomeAssistant = MagicMock
    ha_core.ServiceCall = MagicMock
    ha_core.SupportsResponse = types.SimpleNamespace(
        NONE="none", OPTIONAL="optional", ONLY="only"
    )
    ha_core.callback = lambda fn: fn

    ha_exc: Any = sys.modules["homeassistant.exceptions"]
    ha_exc.HomeAssistantError = MockHomeAssistantError
    ha_exc.ConfigEntryAuthFailed = MockConfigEntryAuthFailed

    coord_module: Any = sys.modules["homeassistant.helpers.update_coordinator"]
    coord_module.DataUpdateCoordinator = MockDataUpdateCoordinator
    coord_module.CoordinatorEntity = MockCoordinatorEntity
    coord_module.UpdateFailed = MockUpdateFailed
    coord_module.UpdateFailedUnreachable = MockUpdateFailed

    entity_mod: Any = sys.modules["homeassistant.helpers.entity"]
    entity_mod.Entity = MockEntity

    dr_module: Any = sys.modules["homeassistant.helpers.device_registry"]
    dr_module.DeviceInfo = dict
    dr_module.ChildDeviceInfo = dict

    storage_mod: Any = sys.modules["homeassistant.helpers.storage"]
    storage_mod.Store = lambda *a, **kw: MagicMock(
        async_load=AsyncMock(return_value=None),
        async_save=AsyncMock(return_value=None),
    )
    er_mod: Any = sys.modules["homeassistant.helpers.entity_registry"]
    er_mod.async_get = MagicMock(
        return_value=MagicMock(
            async_get_entity_id=MagicMock(return_value=None),
            async_get=MagicMock(return_value=None),
        )
    )

    config_val: Any = sys.modules["homeassistant.helpers.config_validation"]
    config_val.string = str
    config_val.date = lambda val: val
    config_val.positive_int = int
    config_val.PLATFORM_SCHEMA = MagicMock()
    config_val.PLATFORM_SCHEMA.extend = lambda schema, *args, **kwargs: schema
    config_val.config_entry_only_config_schema = lambda domain: (lambda cfg: cfg)
    config_val.ensure_list = lambda x: [x] if not isinstance(x, list) else x

    sensor_module: Any = sys.modules["homeassistant.components.sensor"]
    sensor_module.SensorEntity = MockSensorEntity
    sensor_module.SensorEntityDescription = MockEntityDescription
    sensor_module.SensorStateClass = types.SimpleNamespace(
        TOTAL="total", MEASUREMENT="measurement"
    )
    sensor_module.SensorDeviceClass = types.SimpleNamespace(MONETARY="monetary")

    bs_module: Any = sys.modules["homeassistant.components.binary_sensor"]
    bs_module.BinarySensorEntity = MockBinarySensorEntity
    bs_module.BinarySensorEntityDescription = MockEntityDescription
    bs_module.BinarySensorDeviceClass = types.SimpleNamespace(
        CONNECTIVITY="connectivity", PROBLEM="problem"
    )

    btn_module: Any = sys.modules["homeassistant.components.button"]
    btn_module.ButtonEntity = MockButtonEntity
    btn_module.ButtonEntityDescription = MockEntityDescription
    btn_module.ButtonDeviceClass = types.SimpleNamespace(UPDATE="update")

    class _MockHomeAssistantView:
        requires_auth = True
        url = ""
        name = ""

    http_module: Any = sys.modules["homeassistant.components.http"]
    http_module.HomeAssistantView = _MockHomeAssistantView

    def _async_redact_data(data: Any, to_redact: Any) -> Any:
        keys = {str(k).lower() for k in (to_redact or ())}
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if str(k).lower() in keys else _async_redact_data(v, keys))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [_async_redact_data(item, keys) for item in data]
        return data

    diag_module: Any = sys.modules["homeassistant.components.diagnostics"]
    diag_module.async_redact_data = _async_redact_data

    cfg_module: Any = sys.modules["homeassistant.config_entries"]
    cfg_module.ConfigFlow = MockConfigFlow
    cfg_module.OptionsFlow = MockOptionsFlow
    cfg_module.OptionsFlowWithReload = MockOptionsFlow
    cfg_module.ConfigEntry = MagicMock
    cfg_module.ConfigFlowResult = dict
    cfg_module.SOURCE_IMPORT = "import"

    selector_mod: Any = sys.modules["homeassistant.helpers.selector"]
    selector_mod.TextSelector = lambda *args, **kwargs: MagicMock()
    selector_mod.TextSelectorConfig = lambda *args, **kwargs: MagicMock()
    selector_mod.TextSelectorType = MagicMock()
    selector_mod.TextSelectorType.PASSWORD = "password"
