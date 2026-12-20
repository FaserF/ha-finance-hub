"""Tests for Finance Hub standalone PWA auth mode & live options sync."""

from __future__ import annotations

from types import SimpleNamespace

from custom_components.finance_hub.const import (
    CONF_CONNECTION_TYPE,
    CONF_PWA_ALLOWED_GROUPS,
    CONF_PWA_AUTH_MODE,
    CONNECTION_TYPE_HUB,
    DEFAULT_PWA_ALLOWED_GROUPS,
    DEFAULT_PWA_AUTH_MODE,
    PWA_AUTH_INGRESS_ONLY,
    PWA_AUTH_NONE,
    PWA_AUTH_OIDC,
)
from custom_components.finance_hub.frontend import FinanceHubManifestView
from custom_components.finance_hub.frontend.standalone_pwa import (
    get_pwa_allowed_groups,
    get_pwa_auth_mode,
)


def _fake_hass(entries: list[SimpleNamespace]) -> SimpleNamespace:
    return SimpleNamespace(
        config_entries=SimpleNamespace(async_entries=lambda _domain: entries)
    )


def test_default_pwa_auth_mode_is_ingress_only() -> None:
    hass = _fake_hass([])
    assert DEFAULT_PWA_AUTH_MODE == PWA_AUTH_INGRESS_ONLY
    assert get_pwa_auth_mode(hass) == PWA_AUTH_INGRESS_ONLY
    assert get_pwa_allowed_groups(hass) == tuple(
        g.strip() for g in DEFAULT_PWA_ALLOWED_GROUPS.split(",")
    )


def test_reads_hub_entry_pwa_auth_options() -> None:
    bank_entry = SimpleNamespace(
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: "fints"},
        options={CONF_PWA_AUTH_MODE: PWA_AUTH_NONE},
    )
    hub_entry = SimpleNamespace(
        disabled_by=None,
        data={CONF_CONNECTION_TYPE: CONNECTION_TYPE_HUB},
        options={
            CONF_PWA_AUTH_MODE: PWA_AUTH_OIDC,
            CONF_PWA_ALLOWED_GROUPS: "owner, admin , family",
        },
    )
    hass = _fake_hass([bank_entry, hub_entry])
    assert get_pwa_auth_mode(hass) == PWA_AUTH_OIDC
    assert get_pwa_allowed_groups(hass) == ("owner", "admin", "family")


async def test_manifest_view_uses_valid_static_icon_paths() -> None:
    view = FinanceHubManifestView()
    resp = await view.get(SimpleNamespace())
    assert resp.status == 200
    assert resp.content_type == "application/manifest+json"
    body = resp.body.decode("utf-8")
    assert "/api/finance_hub/static/brand/icon.png" in body
    assert "/finance_hub_static/" not in body
