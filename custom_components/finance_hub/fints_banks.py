"""FinTS 3.0 / HBCI bank directory (live AqBanking DB + curated presets)."""

from __future__ import annotations

import io
import logging
import re
import tarfile
from dataclasses import dataclass
from urllib.parse import unquote

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_DE_IBAN_RE = re.compile(r"^DE\d{2}(\d{8})\d{10}$")
_BLZ_RE = re.compile(r"^\d{8}$")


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


_LOGGER = logging.getLogger(__name__)

AQBANKING_DE_URL = (
    "https://github.com/aqbanking/aqbanking/raw/master/"
    "src/libs/plugins/bankinfo/generic/de.tar.bz2"
)


@dataclass(frozen=True)
class FinTSBankPreset:
    """Preset metadata for a FinTS 3.0 banking institution."""

    key: str
    label: str
    bank_code: str
    server: str
    protocol: str = "fints"
    country: str = "DE"
    website_url: str = ""


PSD2_BANK_PRESETS: tuple[FinTSBankPreset, ...] = (
    FinTSBankPreset(
        "psd2_paypal",
        "PayPal (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "LU",
        "https://www.paypal.com",
    ),
    FinTSBankPreset(
        "psd2_klarna",
        "Klarna (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "SE",
        "https://www.klarna.com",
    ),
    FinTSBankPreset(
        "psd2_revolut",
        "Revolut (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "LT",
        "https://www.revolut.com",
    ),
    FinTSBankPreset(
        "psd2_n26",
        "N26 (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://n26.com",
    ),
    FinTSBankPreset(
        "psd2_c24",
        "C24 Bank (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://www.c24.de",
    ),
    FinTSBankPreset(
        "psd2_traderepublic",
        "Trade Republic (Native API Recommended / PSD2)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://traderepublic.com",
    ),
    FinTSBankPreset(
        "native_trading212",
        "Trading 212 (Native API)",
        "",
        "",
        "native_trading212",
        "EU",
        "https://www.trading212.com",
    ),
    FinTSBankPreset(
        "native_alpaca",
        "Alpaca Markets (Paper / Live API)",
        "",
        "",
        "native_alpaca",
        "US",
        "https://alpaca.markets",
    ),
    FinTSBankPreset(
        "native_finanzfluss",
        "Finanzfluss Copilot (Aggregator)",
        "",
        "",
        "native_finanzfluss",
        "DE",
        "https://www.finanzfluss.de/copilot",
    ),
    FinTSBankPreset(
        "psd2_wise",
        "Wise (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "BE",
        "https://wise.com",
    ),
    FinTSBankPreset(
        "psd2_bunq",
        "bunq (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "NL",
        "https://www.bunq.com",
    ),
    FinTSBankPreset(
        "psd2_openbank",
        "Openbank (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://www.openbank.de",
    ),
    FinTSBankPreset(
        "psd2_vivid",
        "Vivid Money (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://vivid.money",
    ),
    FinTSBankPreset(
        "psd2_tomorrow",
        "Tomorrow Bank (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://www.tomorrow.one",
    ),
    FinTSBankPreset(
        "psd2_qonto",
        "Qonto (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "FR",
        "https://qonto.com",
    ),
    FinTSBankPreset(
        "psd2_sumup",
        "SumUp (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "IE",
        "https://www.sumup.com",
    ),
    FinTSBankPreset(
        "psd2_holvi",
        "Holvi (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "FI",
        "https://www.holvi.com",
    ),
    FinTSBankPreset(
        "psd2_monese",
        "Monese (PSD2 / Open Banking)",
        "",
        "",
        "enable_banking",
        "GB",
        "https://monese.com",
    ),
    FinTSBankPreset(
        "psd2_ing",
        "ING (PSD2 / Open Banking Fallback)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://www.ing.de",
    ),
    FinTSBankPreset(
        "psd2_dkb",
        "DKB (PSD2 / Open Banking Fallback)",
        "",
        "",
        "enable_banking",
        "DE",
        "https://www.dkb.de",
    ),
    FinTSBankPreset(
        "psd2_other",
        "Other European Bank / Payment Provider (PSD2 / Enable Banking — 2,500+ banks)",
        "",
        "",
        "enable_banking",
        "DE",
        "",
    ),
)

PSD2_ASPSP_NAMES: dict[str, str] = {
    "psd2_paypal": "PayPal",
    "psd2_klarna": "Klarna",
    "psd2_revolut": "Revolut",
    "psd2_n26": "N26",
    "psd2_c24": "C24 Bank",
    "psd2_traderepublic": "Trade Republic",
    "psd2_wise": "Wise",
    "psd2_bunq": "bunq",
    "psd2_openbank": "Openbank",
    "psd2_vivid": "Vivid Money",
    "psd2_tomorrow": "Tomorrow",
    "psd2_qonto": "Qonto",
    "psd2_sumup": "SumUp",
    "psd2_holvi": "Holvi",
    "psd2_monese": "Monese",
    "psd2_ing": "ING",
    "psd2_dkb": "DKB",
    "psd2_other": "",
}


FINTS_BANK_PRESETS: tuple[FinTSBankPreset, ...] = (
    FinTSBankPreset(
        "ing",
        "ING-DiBa (50010517)",
        "50010517",
        "https://fints.ing-diba.de/fints/",
        website_url="https://www.ing.de",
    ),
    FinTSBankPreset(
        "dkb",
        "DKB - Deutsche Kreditbank (12030000)",
        "12030000",
        "https://banking-dkb.s-fints-pt-dkb.de/fints30",
        website_url="https://www.dkb.de",
    ),
    FinTSBankPreset(
        "deutsche_bank",
        "Deutsche Bank (10070000)",
        "10070000",
        "https://fints.deutsche-bank.de/fints",
        website_url="https://www.deutsche-bank.de",
    ),
    FinTSBankPreset(
        "norisbank",
        "Norisbank (10077777)",
        "10077777",
        "https://fints.norisbank.de/fints",
        website_url="https://www.norisbank.de",
    ),
    FinTSBankPreset(
        "postbank",
        "Postbank (10010010)",
        "10010010",
        "https://fints.postbank.de/fints/",
        website_url="https://www.postbank.de",
    ),
    FinTSBankPreset(
        "commerzbank",
        "Commerzbank (10040000)",
        "10040000",
        "https://fints1.commerzbank.de/fints",
        website_url="https://www.commerzbank.de",
    ),
    FinTSBankPreset(
        "gls",
        "GLS Bank (43060967)",
        "43060967",
        "https://fints1.atruvia.de/cgi-bin/hbciservlet",
        website_url="https://www.gls.de",
    ),
    FinTSBankPreset(
        "1822direkt",
        "1822direkt (50050201)",
        "50050201",
        "https://banking-hes.s-fints-pt-hes.de/fints30",
        website_url="https://www.1822direkt.de",
    ),
    FinTSBankPreset(
        "consorsbank",
        "Consorsbank (76030080)",
        "76030080",
        "https://brokerage-hbci.consorsbank.de/hbci",
        website_url="https://www.consorsbank.de",
    ),
    FinTSBankPreset(
        "targobank",
        "Targobank (30020900)",
        "30020900",
        "https://fints.targobank.de/fints",
        website_url="https://www.targobank.de",
    ),
    FinTSBankPreset(
        "triodos",
        "Triodos Bank (50031000)",
        "50031000",
        "https://fints1.atruvia.de/cgi-bin/hbciservlet",
        website_url="https://www.triodos.de",
    ),
    FinTSBankPreset(
        "meine_bank",
        "Meine Bank / RB Hochtaunus (50061741)",
        "50061741",
        "https://fints1.atruvia.de/cgi-bin/hbciservlet",
        website_url="https://www.meinebank.de",
    ),
    FinTSBankPreset(
        "volksbank",
        "Volksbank / Raiffeisenbank (Atruvia — enter BLZ)",
        "",
        "https://fints1.atruvia.de/cgi-bin/hbciservlet",
        website_url="https://www.vr.de",
    ),
    FinTSBankPreset(
        "psd",
        "PSD Bank (Atruvia — enter BLZ)",
        "",
        "https://fints1.atruvia.de/cgi-bin/hbciservlet",
        website_url="https://www.psd-bank.de",
    ),
    FinTSBankPreset(
        "sparda",
        "Sparda-Bank (enter BLZ)",
        "",
        "https://fints.sparda.de/cgi-bin/hbciservlet",
        website_url="https://www.sparda.de",
    ),
    FinTSBankPreset(
        "sparkasse",
        "Sparkasse (enter BLZ & regional URL)",
        "",
        "",
        website_url="https://www.sparkasse.de",
    ),
    FinTSBankPreset("manual", "Manual / Other Bank (enter BLZ & URL)", "", ""),
)

FINTS_PRESET_MAP: dict[str, FinTSBankPreset] = {p.key: p for p in FINTS_BANK_PRESETS}
_CACHED_LIVE_BANKS: dict[str, FinTSBankPreset] | None = None

_BANK_FAMILY_URLS: tuple[tuple[str, str], ...] = (
    ("ing-diba", "https://www.ing.de"),
    ("ing deutschland", "https://www.ing.de"),
    ("ing ", "https://www.ing.de"),
    ("dkb", "https://www.dkb.de"),
    ("deutsche kreditbank", "https://www.dkb.de"),
    ("deutsche bank", "https://www.deutsche-bank.de"),
    ("norisbank", "https://www.norisbank.de"),
    ("postbank", "https://www.postbank.de"),
    ("commerzbank", "https://www.commerzbank.de"),
    ("gls", "https://www.gls.de"),
    ("1822direkt", "https://www.1822direkt.de"),
    ("consorsbank", "https://www.consorsbank.de"),
    ("targobank", "https://www.targobank.de"),
    ("triodos", "https://www.triodos.de"),
    ("meine bank", "https://www.meinebank.de"),
    ("rb hochtaunus", "https://www.meinebank.de"),
    ("volksbank", "https://www.vr.de"),
    ("raiffeisenbank", "https://www.vr.de"),
    ("vr-bank", "https://www.vr.de"),
    ("vr bank", "https://www.vr.de"),
    ("sparda", "https://www.sparda.de"),
    ("psd bank", "https://www.psd-bank.de"),
    ("sparkasse", "https://www.sparkasse.de"),
    ("revolut", "https://www.revolut.com"),
    ("n26", "https://n26.com"),
    ("c24", "https://www.c24.de"),
    ("trade republic", "https://traderepublic.com"),
    ("traderepublic", "https://traderepublic.com"),
    ("wise", "https://wise.com"),
    ("bunq", "https://www.bunq.com"),
    ("openbank", "https://www.openbank.de"),
    ("vivid", "https://vivid.money"),
)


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
