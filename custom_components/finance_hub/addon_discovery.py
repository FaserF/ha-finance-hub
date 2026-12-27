"""Universal Home Assistant add-on auto-discovery (hassio/Supervisor + host probe).

Single source of truth for discovering companion add-ons across ``local``,
``edge``, and ``stable`` channels without relying on deprecated Core
``SUPERVISOR_TOKEN`` HTTP calls by default.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

FASERF_STABLE_REPO_HASH = "605cee21"
FASERF_EDGE_REPO_HASH = "edfe50eb"
_CHANNEL_PRIORITY: dict[str, int] = {"local": 0, "edge": 1, "stable": 2, "probe": 3}
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True, slots=True)
class DiscoveredAddon:
    """Metadata describing a discovered Home Assistant add-on instance."""

    slug: str
    name: str
    host: str
    port: int
    channel: str  # "local" | "edge" | "stable" | "probe"
    state: str = "started"
    version: str = ""
    source: str = "supervisor"

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"


@dataclass(frozen=True, slots=True)
class AddonLifecycleState:
    """Normalized lifecycle state of a paired Home Assistant add-on."""

    slug: str
    state: str  # "started" | "starting" | "stopped" | "error" | "missing" | "unknown"
    name: str = ""
    version: str = ""
    source: str = "supervisor"

    @property
    def is_running(self) -> bool:
        return self.state == "started"

    @property
    def is_stopped(self) -> bool:
        return self.state in {"stopped", "error", "missing"}


def _normalize_slug_base(slug_base: str) -> str:
    return slug_base.strip().lower().replace("_", "-")


def classify_addon_channel(
    slug: str,
    slug_base: str,
    *,
    edge_repo_hash: str = FASERF_EDGE_REPO_HASH,
) -> str | None:
    """Match an add-on slug or container hostname against ``local``, ``edge``, or ``stable``."""
    norm = slug.strip().lower()
    base = slug_base.strip().lower()
    if not norm or not base:
        return None
    base_alt = base.replace("_", "-")
    edge_prefix = edge_repo_hash.strip().lower()
    local_names = {
        f"local_{base}",
        f"local-{base}",
        f"local_{base_alt}",
        f"local-{base_alt}",
        base,
        base_alt,
    }
    if norm in local_names:
        return "local"
    edge_exact = {
        f"{edge_prefix}_{base}",
        f"{edge_prefix}-{base}",
        f"{edge_prefix}_{base_alt}",
        f"{edge_prefix}-{base_alt}",
        f"{base}-edge",
        f"{base_alt}-edge",
    }
    edge_suffixes = (
        f"_{base}-edge",
        f"_{base}_edge",
        f"-{base}-edge",
        f"_{base_alt}-edge",
        f"_{base_alt}_edge",
        f"-{base_alt}-edge",
    )
    if norm in edge_exact or norm.endswith(edge_suffixes):
        return "edge"
    stable_suffixes = (f"_{base}", f"-{base}", f"_{base_alt}", f"-{base_alt}")
    if norm.endswith(stable_suffixes):
        return "stable"
    return None


def build_addon_slugs(
    slug_base: str,
    *,
    stable_repo_hash: str = FASERF_STABLE_REPO_HASH,
    edge_repo_hash: str = FASERF_EDGE_REPO_HASH,
) -> tuple[str, ...]:
    """Return canonical add-on slugs in priority order: local, edge, stable."""
    base = slug_base.strip().lower()
    return (
        f"local_{base}",
        f"{edge_repo_hash.strip().lower()}_{base}",
        f"{stable_repo_hash.strip().lower()}_{base}",
    )


def build_addon_candidate_hosts(
    slug_base: str,
    *,
    extra_hosts: Sequence[str] | None = None,
    include_loopback: bool = True,
    stable_repo_hash: str = FASERF_STABLE_REPO_HASH,
    edge_repo_hash: str = FASERF_EDGE_REPO_HASH,
) -> list[str]:
    """Return ordered, deduplicated add-on hostnames across local, edge, stable & loopback."""
    base = _normalize_slug_base(slug_base)
    edge = edge_repo_hash.strip().lower()
    stable = stable_repo_hash.strip().lower()
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(host: str) -> None:
        clean = (host or "").strip()
        key = clean.lower()
        if not clean or key in seen:
            return
        seen.add(key)
        ordered.append(clean)

    for raw in extra_hosts or ():
        _add(raw)
    if base:
        for host in (
            f"local-{base}",
            f"local_{base}",
            f"{edge}-{base}",
            f"{edge}_{base}",
            f"{base}-edge",
            f"{stable}-{base}",
            f"{stable}_{base}",
            base,
        ):
            _add(host)
    if include_loopback:
        _add("localhost")
        _add("127.0.0.1")
    return ordered


def _slug_to_hostname(slug: str) -> str:
    try:
        from homeassistant.components.hassio import hostname_from_addon_slug

        resolved = str(hostname_from_addon_slug(slug) or "").strip()
        if resolved:
            return resolved
    except Exception as exc:  # noqa: BLE001
        _LOGGER.debug("hassio.hostname_from_addon_slug(%s) failed: %s", slug, exc)
    return slug.replace("_", "-")


async def _fetch_hassio_addons(hass: Any) -> list[dict[str, Any]]:
    """Query installed add-ons via Home Assistant's official hassio helper API."""
    if hass is None:
        return []
    try:
        from homeassistant.components import hassio as ha_hassio
    except Exception:  # noqa: BLE001
        return []
    for fn_name in ("get_apps_list", "get_addons_list"):
        fn = getattr(ha_hassio, fn_name, None)
        if not callable(fn):
            continue
        try:
            raw = fn(hass)
            if asyncio.iscoroutine(raw):
                raw = await raw
            if isinstance(raw, list):
                return [item for item in raw if isinstance(item, dict)]
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("hassio.%s failed: %s", fn_name, exc)
    return []


async def _fetch_supervisor_addons(
    session: aiohttp.ClientSession,
    supervisor_url: str,
    token: str,
) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with session.get(
            f"{supervisor_url.rstrip('/')}/addons",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status != 200:
                return []
            payload = await resp.json()
            addons = (
                (payload.get("data") or {}).get("addons")
                if isinstance(payload, dict)
                else []
            )
            return addons if isinstance(addons, list) else []
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        _LOGGER.debug("Supervisor /addons query failed: %s", exc)
        return []


async def _fetch_supervisor_addon_host(
    session: aiohttp.ClientSession,
    supervisor_url: str,
    token: str,
    slug: str,
) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with session.get(
            f"{supervisor_url.rstrip('/')}/addons/{slug}/info",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status == 200:
                payload = await resp.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, dict):
                    hostname = str(data.get("hostname") or "").strip()
                    if hostname:
                        return hostname
                    ip_addr = str(data.get("ip_address") or "").strip()
                    if ip_addr:
                        return ip_addr
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        _LOGGER.debug("Supervisor /addons/%s/info failed: %s", slug, exc)
    return _slug_to_hostname(slug)


async def async_find_supervisor_addons(
    hass: Any | None,
    slug_base: str,
    default_port: int = 80,
    *,
    session: aiohttp.ClientSession | None = None,
    supervisor_url: str = "http://supervisor",
    supervisor_token: str | None = None,
    allow_supervisor_api: bool = False,
    edge_repo_hash: str = FASERF_EDGE_REPO_HASH,
) -> list[DiscoveredAddon]:
    """Return all installed add-ons matching ``slug_base`` across local/edge/stable.

    Prefers Home Assistant's official ``homeassistant.components.hassio`` API
    when ``hass`` is provided so Core never relies on deprecated HTTP calls with
    ``SUPERVISOR_TOKEN``. Falls back to direct Supervisor HTTP only when
    ``allow_supervisor_api=True``.
    """
    source = "hassio"
    raw_addons = await _fetch_hassio_addons(hass) if hass is not None else []
    token = ""
    if not raw_addons and allow_supervisor_api:
        token = (
            supervisor_token
            if supervisor_token is not None
            else os.environ.get("SUPERVISOR_TOKEN", "")
        ).strip()
        if token and session is not None:
            source = "supervisor"
            raw_addons = await _fetch_supervisor_addons(session, supervisor_url, token)

    matches: list[tuple[int, int, DiscoveredAddon]] = []
    for addon in raw_addons:
        if not isinstance(addon, dict):
            continue
        slug = str(addon.get("slug") or "").strip()
        channel = classify_addon_channel(
            slug, slug_base, edge_repo_hash=edge_repo_hash
        )
        if channel is None:
            continue
        state = str(addon.get("state") or "unknown").strip().lower()
        host = str(addon.get("hostname") or addon.get("ip_address") or "").strip()
        if not host:
            if source == "supervisor" and session is not None and token:
                host = await _fetch_supervisor_addon_host(
                    session, supervisor_url, token, slug
                )
            else:
                host = _slug_to_hostname(slug)
        item = DiscoveredAddon(
            slug=slug,
            name=str(addon.get("name") or slug),
            host=host,
            port=default_port,
            channel=channel,
            state=state,
            version=str(addon.get("version") or ""),
            source=source,
        )
        state_rank = 0 if state == "started" else (1 if state == "starting" else 2)
        matches.append((state_rank, _CHANNEL_PRIORITY.get(channel, 9), item))

    matches.sort(key=lambda entry: (entry[0], entry[1]))
    return [entry[2] for entry in matches]


async def _probe_http_health(
    session: aiohttp.ClientSession,
    host: str,
    port: int,
    health_paths: tuple[str, ...],
    timeout_seconds: float,
    headers: dict[str, str] | None = None,
) -> bool:
    for path in health_paths:
        url = f"http://{host}:{port}{path}"
        try:
            async with session.get(
                url,
                headers=headers or None,
                timeout=aiohttp.ClientTimeout(total=timeout_seconds),
            ) as resp:
                if resp.status == 200:
                    return True
        except (aiohttp.ClientError, TimeoutError) as exc:
            _LOGGER.debug("Health probe failed for %s: %s", url, exc)
    return False


async def async_discover_ha_addon(
    session: aiohttp.ClientSession,
    slug_base: str,
    default_port: int,
    *,
    hass: Any | None = None,
    health_path: str = "/api/status",
    health_paths: tuple[str, ...] | None = None,
    headers: dict[str, str] | None = None,
    extra_hosts: Sequence[str] | None = None,
    include_loopback: bool = True,
    parallel: bool = True,
    supervisor_url: str = "http://supervisor",
    supervisor_token: str | None = None,
    allow_supervisor_api: bool = False,
    probe_timeout: float = 2.0,
    edge_repo_hash: str = FASERF_EDGE_REPO_HASH,
) -> DiscoveredAddon | None:
    """Discover a Home Assistant add-on across local, edge, and stable channels.

    Queries ``homeassistant.components.hassio`` when ``hass`` is passed (or
    Supervisor HTTP when ``allow_supervisor_api=True``), then probes candidate
    hostnames in priority order (in parallel by default, returning the highest
    priority reachable host).
    """
    paths = health_paths if health_paths else (health_path,)
    discovered = await async_find_supervisor_addons(
        hass,
        slug_base,
        default_port,
        session=session,
        supervisor_url=supervisor_url,
        supervisor_token=supervisor_token,
        allow_supervisor_api=allow_supervisor_api,
        edge_repo_hash=edge_repo_hash,
    )
    for addon in discovered:
        if addon.state != "started":
            continue
        if await _probe_http_health(
            session, addon.host, default_port, paths, probe_timeout, headers
        ):
            return addon

    candidates = build_addon_candidate_hosts(
        slug_base,
        extra_hosts=extra_hosts,
        include_loopback=include_loopback,
        edge_repo_hash=edge_repo_hash,
    )
    if parallel and len(candidates) > 1:
        results = await asyncio.gather(
            *(
                _probe_http_health(
                    session, host, default_port, paths, probe_timeout, headers
                )
                for host in candidates
            ),
            return_exceptions=False,
        )
        matched = [host for host, ok in zip(candidates, results, strict=False) if ok]
    else:
        matched = []
        for host in candidates:
            if await _probe_http_health(
                session, host, default_port, paths, probe_timeout, headers
            ):
                matched.append(host)
                break

    if not matched:
        return None
    best = matched[0]
    channel = (
        "probe"
        if best.lower() in _LOOPBACK_HOSTS
        else (
            classify_addon_channel(best, slug_base, edge_repo_hash=edge_repo_hash)
            or "probe"
        )
    )
    return DiscoveredAddon(
        slug=f"probe_{slug_base}" if channel == "probe" else best.replace("-", "_"),
        name=slug_base,
        host=best,
        port=default_port,
        channel=channel,
        source="probe",
    )


async def async_get_addon_lifecycle(
    session: aiohttp.ClientSession,
    slug: str,
    *,
    supervisor_url: str = "http://supervisor",
    supervisor_token: str | None = None,
    allow_supervisor_api: bool = False,
) -> AddonLifecycleState:
    """Query a paired add-on's lifecycle state without raising on stopped add-ons."""
    clean_slug = slug.strip()
    if not clean_slug:
        return AddonLifecycleState(slug="", state="unknown", source="none")

    token = (
        (
            supervisor_token
            if supervisor_token is not None
            else os.environ.get("SUPERVISOR_TOKEN", "")
        ).strip()
        if allow_supervisor_api
        else ""
    )
    if not token:
        return AddonLifecycleState(slug=clean_slug, state="unknown", source="disabled")

    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with session.get(
            f"{supervisor_url.rstrip('/')}/addons/{clean_slug}/info",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status == 404:
                return AddonLifecycleState(slug=clean_slug, state="missing")
            if resp.status != 200:
                return AddonLifecycleState(slug=clean_slug, state="unknown")
            payload = await resp.json()
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                return AddonLifecycleState(slug=clean_slug, state="unknown")
            raw_state = str(data.get("state") or "unknown").strip().lower()
            if raw_state not in {"started", "starting", "stopped", "error", "unknown"}:
                raw_state = "unknown"
            return AddonLifecycleState(
                slug=clean_slug,
                state=raw_state,
                name=str(data.get("name") or clean_slug),
                version=str(data.get("version") or ""),
                source="supervisor",
            )
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        _LOGGER.debug("Addon lifecycle check failed for %s: %s", clean_slug, exc)
        return AddonLifecycleState(slug=clean_slug, state="unknown")
