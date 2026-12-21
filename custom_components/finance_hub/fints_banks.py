"""FinTS 3.0 / HBCI bank directory (live AqBanking DB + curated presets)."""

from __future__ import annotations

import io
import logging
import re
import tarfile
from urllib.parse import unquote

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .fints_bank_presets import (
    _BANK_FAMILY_URLS,
    FINTS_BANK_PRESETS,
    FINTS_PRESET_MAP,
    PSD2_ASPSP_NAMES,
    PSD2_BANK_PRESETS,
    FinTSBankPreset,
)

__all__ = [
    "AQBANKING_DE_URL",
    "FINTS_BANK_PRESETS",
    "FINTS_PRESET_MAP",
    "PSD2_ASPSP_NAMES",
    "PSD2_BANK_PRESETS",
    "FinTSBankPreset",
    "async_get_fints_bank_map",
    "extract_blz_from_iban",
    "get_bank_login_hint",
    "parse_aqbanking_de_archive",
    "resolve_bank_website_url",
]

_DE_IBAN_RE = re.compile(r"^DE\d{2}(\d{8})\d{10}$")
_BLZ_RE = re.compile(r"^\d{8}$")
_LOGGER = logging.getLogger(__name__)

AQBANKING_DE_URL = (
    "https://github.com/aqbanking/aqbanking/raw/master/"
    "src/libs/plugins/bankinfo/generic/de.tar.bz2"
)
_CACHED_LIVE_BANKS: dict[str, FinTSBankPreset] | None = None


def extract_blz_from_iban(raw: str) -> str | None:
    """Extract an 8-digit German BLZ from an IBAN or bare 8-digit BLZ string."""
    cleaned = re.sub(r"\s+", "", str(raw or "")).upper()
    if _BLZ_RE.match(cleaned):
        return cleaned
    m = _DE_IBAN_RE.match(cleaned)
    if m:
        return m.group(1)
    return None


def get_bank_login_hint(
    bank_code: str = "", bank_name: str = "", server: str = ""
) -> str:
    """Return a concise, beginner-friendly login hint for common German banks."""
    code = str(bank_code or "").strip()
    hay = f"{bank_name} {server}".lower()
    if code == "50010517" or "ing-diba" in hay or "ing." in hay:
        return "ING: Enter your 10-digit Zugangsnummer (account number without leading zeros) and your 5-digit PIN."
    if code == "12030000" or "dkb" in hay:
        return (
            "DKB: Enter your DKB Anmeldename (login name) and online banking password."
        )
    if "sparkasse" in hay or "s-fints-pt" in hay or code == "50050201":
        return "Sparkasse: Enter your Anmeldename or Legitimations-ID (16 digits) and your online banking PIN."
    if "atruvia" in hay or any(
        k in hay
        for k in (
            "volksbank",
            "raiffeisen",
            "vr-",
            "gls",
            "psd",
            "triodos",
            "meine bank",
        )
    ):
        return "Volksbank / Atruvia: Enter your VR-NetKey or Alias and your online banking PIN."
    if code in ("10070000", "10077777") or "deutsche-bank" in hay or "norisbank" in hay:
        return "Deutsche Bank / Norisbank: Use Filiale (3 digits) + Kontonummer (7 digits) + Unterkonto (2 digits) as login."
    if code == "10040000" or "commerzbank" in hay:
        return "Commerzbank: Enter your Teilnehmernummer / Benutzername and your online banking PIN."
    if code == "10010010" or "postbank" in hay:
        return (
            "Postbank: Enter your Postbank ID (not your account number) and password."
        )
    if code == "76030080" or "consorsbank" in hay:
        return (
            "Consorsbank: Enter your 9-digit Kontonummer and your online banking PIN."
        )
    return "Use your online banking Login / Username / Legitimations-ID / VR-NetKey (usually NOT your IBAN)."


def resolve_bank_website_url(
    bank_code: str = "",
    bank_name: str = "",
    server: str = "",
    aspsp_name: str = "",
) -> str | None:
    """Resolve a verified browsable HTTPS website URL for a FinTS or PSD2 bank."""
    clean_code = str(bank_code or "").strip()
    if clean_code:
        for preset in FINTS_BANK_PRESETS:
            if preset.bank_code == clean_code and preset.website_url:
                return preset.website_url

    candidates = [
        str(aspsp_name or "").strip().lower(),
        str(bank_name or "").strip().lower(),
    ]
    for cand in candidates:
        if not cand:
            continue
        for preset_key, canonical_name in PSD2_ASPSP_NAMES.items():
            if canonical_name and canonical_name.lower() == cand:
                for p in PSD2_BANK_PRESETS:
                    if p.key == preset_key and p.website_url:
                        return p.website_url
        for preset in FINTS_BANK_PRESETS:
            label_base = preset.label.split(" (", 1)[0].strip().lower()
            if preset.website_url and (cand == label_base or cand == preset.key):
                return preset.website_url
        for token, url in _BANK_FAMILY_URLS:
            if token in cand or cand == token.strip():
                return url

    return None


def parse_aqbanking_de_archive(raw_bytes: bytes) -> dict[str, FinTSBankPreset]:
    """Parse AqBanking `de.tar.bz2` into FinTSBankPreset entries keyed by BLZ."""
    tar = tarfile.open(fileobj=io.BytesIO(raw_bytes))
    member = tar.extractfile("de/banks.data")
    if member is None:
        return {}
    text = member.read(10 * 1024 * 1024).decode("utf-8", errors="replace")
    parsed: dict[str, FinTSBankPreset] = {}
    blz = ""
    name = ""
    in_hbci = False
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('bankId="'):
            blz = s.split('"')[1]
        elif s.startswith('bankName="'):
            name = unquote(s.split('"')[1]).strip()
        elif 'type="HBCI"' in s:
            in_hbci = True
        elif in_hbci and s.startswith('address="'):
            addr = unquote(s.split('"')[1]).strip()
            if addr.startswith("https://") and blz and name and blz not in parsed:
                parsed[blz] = FinTSBankPreset(
                    key=f"blz_{blz}",
                    label=f"{name} ({blz})",
                    bank_code=blz,
                    server=addr,
                )
            in_hbci = False
        elif s == "}":
            in_hbci = False
    return parsed


async def async_get_fints_bank_map(hass: HomeAssistant) -> dict[str, FinTSBankPreset]:
    """Return curated presets merged with the live AqBanking FinTS bank directory."""
    global _CACHED_LIVE_BANKS
    merged: dict[str, FinTSBankPreset] = dict(FINTS_PRESET_MAP)
    if _CACHED_LIVE_BANKS is None:
        try:
            session = async_get_clientsession(hass)
            async with session.get(
                AQBANKING_DE_URL, timeout=aiohttp.ClientTimeout(total=12)
            ) as resp:
                if resp.status == 200:
                    raw = await resp.read()
                    _CACHED_LIVE_BANKS = await hass.async_add_executor_job(
                        parse_aqbanking_de_archive, raw
                    )
        except Exception as err:
            _LOGGER.debug(
                "AqBanking live bank list fetch failed, using presets: %s", err
            )
            _CACHED_LIVE_BANKS = {}

    curated_blzs = {p.bank_code for p in FINTS_BANK_PRESETS if p.bank_code}
    for blz, preset in sorted(
        (_CACHED_LIVE_BANKS or {}).items(), key=lambda kv: kv[1].label.lower()
    ):
        if blz not in curated_blzs:
            merged[preset.key] = preset
    return merged
