"""Country intelligence (spec §15).

Full African country registry with ISO codes, TLDs, phone prefixes and the
official research languages used for multilingual web research (spec §14).
Country detection uses multiple signals instead of naive substring matching:
domain/TLD, official address text, phone country code, source metadata and
explicit country mentions.

All storage uses human-readable country names (e.g. "Rwanda") for
backward compatibility with the existing CRM, but detection is ISO-aware
internally.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# name -> metadata. languages: ordered list of research languages for queries
# (first = primary). Official language families follow standard references.
@dataclass(frozen=True)
class CountryInfo:
    iso2: str
    iso3: str
    tlds: tuple[str, ...] = ()
    phone_prefixes: tuple[str, ...] = ()
    languages: tuple[str, ...] = ("en",)


# fmt: off
AFRICAN_COUNTRIES: dict[str, CountryInfo] = {
    "Rwanda":        CountryInfo("RW", "RWA", ("rw",), ("+250",), ("en", "fr", "rw")),
    "Kenya":         CountryInfo("KE", "KEN", ("ke",), ("+254",), ("en", "sw")),
    "Uganda":        CountryInfo("UG", "UGA", ("ug",), ("+256",), ("en", "sw")),
    "Tanzania":      CountryInfo("TZ", "TZA", ("tz",), ("+255",), ("sw", "en")),
    "Burundi":       CountryInfo("BI", "BDI", ("bi",), ("+257",), ("fr", "rn", "en")),
    "Ethiopia":      CountryInfo("ET", "ETH", ("et",), ("+251",), ("am", "en")),
    "DRC":           CountryInfo("CD", "COD", ("cd",), ("+243",), ("fr", "en", "sw")),
    "Congo":         CountryInfo("CG", "COG", ("cg",), ("+242",), ("fr",)),
    "South Africa":  CountryInfo("ZA", "ZAF", ("za",), ("+27",), ("en",)),
    "Nigeria":       CountryInfo("NG", "NGA", ("ng",), ("+234",), ("en",)),
    "Ghana":         CountryInfo("GH", "GHA", ("gh",), ("+233",), ("en",)),
    "Egypt":         CountryInfo("EG", "EGY", ("eg",), ("+20",), ("ar", "en")),
    "Morocco":       CountryInfo("MA", "MAR", ("ma",), ("+212",), ("ar", "fr")),
    "Senegal":       CountryInfo("SN", "SEN", ("sn",), ("+221",), ("fr",)),
    "Zambia":        CountryInfo("ZM", "ZMB", ("zm",), ("+260",), ("en",)),
    "Malawi":        CountryInfo("MW", "MWI", ("mw",), ("+265",), ("en",)),
    "Mozambique":    CountryInfo("MZ", "MOZ", ("mz",), ("+258",), ("pt", "en")),
    "Somalia":       CountryInfo("SO", "SOM", ("so",), ("+252",), ("so", "ar")),
    "South Sudan":   CountryInfo("SS", "SSD", ("ss",), ("+211",), ("en",)),
    "Sudan":         CountryInfo("SD", "SDN", ("sd",), ("+249",), ("ar", "en")),
    "Djibouti":      CountryInfo("DJ", "DJI", ("dj",), ("+253",), ("fr", "ar")),
    "Eritrea":       CountryInfo("ER", "ERI", ("er",), ("+291",), ("ti", "ar", "en")),
    "Angola":        CountryInfo("AO", "AGO", ("ao",), ("+244",), ("pt",)),
    "Cameroon":      CountryInfo("CM", "CMR", ("cm",), ("+237",), ("fr", "en")),
    "Côte d'Ivoire": CountryInfo("CI", "CIV", ("ci",), ("+225",), ("fr",)),
    "Ivory Coast":   CountryInfo("CI", "CIV", ("ci",), ("+225",), ("fr",)),
    "Madagascar":    CountryInfo("MG", "MDG", ("mg",), ("+261",), ("mg", "fr")),
    "Benin":         CountryInfo("BJ", "BEN", ("bj",), ("+229",), ("fr",)),
    "Burkina Faso":  CountryInfo("BF", "BFA", ("bf",), ("+226",), ("fr",)),
    "Chad":          CountryInfo("TD", "TCD", ("td",), ("+235",), ("fr", "ar")),
    "Gabon":         CountryInfo("GA", "GAB", ("ga",), ("+241",), ("fr",)),
    "Guinea":        CountryInfo("GN", "GIN", ("gn",), ("+224",), ("fr",)),
    "Mali":          CountryInfo("ML", "MLI", ("ml",), ("+223",), ("fr",)),
    "Niger":         CountryInfo("NE", "NER", ("ne",), ("+227",), ("fr",)),
    "Togo":          CountryInfo("TG", "TGO", ("tg",), ("+228",), ("fr",)),
    "Liberia":       CountryInfo("LR", "LBR", ("lr",), ("+231",), ("en",)),
    "Sierra Leone":  CountryInfo("SL", "SLE", ("sl",), ("+232",), ("en",)),
    "Mauritania":    CountryInfo("MR", "MRT", ("mr",), ("+222",), ("ar", "fr")),
    "Lesotho":       CountryInfo("LS", "LSO", ("ls",), ("+266",), ("en", "st")),
    "Eswatini":      CountryInfo("SZ", "SWZ", ("sz",), ("+268",), ("en", "ss")),
    "Botswana":      CountryInfo("BW", "BWA", ("bw",), ("+267",), ("en", "tn")),
    "Namibia":       CountryInfo("NA", "NAM", ("na",), ("+264",), ("en",)),
    "Zimbabwe":      CountryInfo("ZW", "ZWE", ("zw",), ("+263",), ("en",)),
    "Cabo Verde":    CountryInfo("CV", "CPV", ("cv",), ("+238",), ("pt",)),
    "Seychelles":    CountryInfo("SC", "SYC", ("sc",), ("+248",), ("en", "fr")),
    "Mauritius":     CountryInfo("MU", "MUS", ("mu",), ("+230",), ("en", "fr")),
    "Comoros":       CountryInfo("KM", "COM", ("km",), ("+269",), ("ar", "fr")),
    "Algeria":       CountryInfo("DZ", "DZA", ("dz",), ("+213",), ("ar", "fr")),
    "Tunisia":       CountryInfo("TN", "TUN", ("tn",), ("+216",), ("ar", "fr")),
    "Libya":         CountryInfo("LY", "LBY", ("ly",), ("+218",), ("ar",)),
    "Gambia":        CountryInfo("GM", "GMB", ("gm",), ("+220",), ("en",)),
    "Guinea-Bissau": CountryInfo("GW", "GNB", ("gw",), ("+245",), ("pt",)),
    "Central African Republic": CountryInfo("CF", "CAF", ("cf",), ("+236",), ("fr",)),
    "Equatorial Guinea": CountryInfo("GQ", "GNQ", ("gq",), ("+240",), ("es", "fr", "pt")),
    "Sao Tome and Principe": CountryInfo("ST", "STP", ("st",), ("+239",), ("pt",)),
    "Réunion":       CountryInfo("RE", "REU", ("re",), ("+262",), ("fr",)),
    "Western Sahara": CountryInfo("EH", "ESH", ("eh",), ("+212",), ("ar", "es")),
}
# fmt: on

# Case-normalized lookup
_NAME_INDEX: dict[str, str] = {}
for _name, _info in AFRICAN_COUNTRIES.items():
    _NAME_INDEX[_name.lower()] = _name
    _NAME_INDEX[_info.iso2.lower()] = _name
    _NAME_INDEX[_info.iso3.lower()] = _name
    for _tld in _info.tlds:
        _NAME_INDEX[f".{_tld}".lower()] = _name


def country_name(value: str | None) -> str | None:
    """Normalize any name/ISO/alias to the canonical country name."""
    if not value:
        return None
    return _NAME_INDEX.get(value.strip().lower())


def iso2(name: str | None) -> str | None:
    info = AFRICAN_COUNTRIES.get(country_name(name) or "", None)
    return info.iso2 if info else None


def country_info(name: str | None) -> CountryInfo | None:
    canonical = country_name(name)
    return AFRICAN_COUNTRIES.get(canonical or "") if canonical else None


def research_languages(name: str | None) -> list[str]:
    """Ordered research languages for an African country (spec §14).

    English is always first (broadest coverage); the country's official
    languages follow, deduplicated. Unknown countries -> English only.
    """
    info = country_info(name)
    if not info:
        return ["en"]
    langs: list[str] = []
    for lang in ("en", *info.languages):
        if lang not in langs:
            langs.append(lang)
    return langs


def primary_languages(name: str | None) -> list[str]:
    """Country's own official languages (no forced English first) — used for
    tests and for explicit 'research in the local language' requests."""
    info = country_info(name)
    return list(info.languages) if info else ["en"]


def _detect_by_tld(url: str | None) -> str | None:
    if not url:
        return None
    m = re.search(r"\.([a-z]{2,3})(?:[/:#?]|$)", url.lower())
    if not m:
        return None
    return country_name(f".{m.group(1)}")


def _detect_by_phone(text: str | None) -> str | None:
    if not text:
        return None
    for name, info in AFRICAN_COUNTRIES.items():
        for prefix in info.phone_prefixes:
            digits = prefix.lstrip("+")
            if re.search(rf"(?<!\d)\+?{digits}[\d\s()-]{{6,}}", text):
                return name
    return None


def _detect_by_mention(text: str | None) -> str | None:
    """Explicit country mention, word-boundary aware (fixes substring bugs:
    'Tanzania' must not match inside 'Tanzanian', 'Sudan' not inside 'Sudanese')."""
    if not text:
        return None
    low = text.lower()
    # Longest names first to avoid prefix collisions (e.g. "Congo" vs "DRC").
    for name in sorted(AFRICAN_COUNTRIES, key=len, reverse=True):
        pattern = re.compile(rf"\b{re.escape(name.lower())}\b")
        if pattern.search(low):
            return name
    return None


def detect_country(*, text: str | None = None, url: str | None = None,
                   phone: str | None = None) -> str | None:
    """Multi-signal country detection with a confidence-weighted preference
    order: explicit mention (in source text) > domain TLD > phone prefix.

    TLD signals are only trusted for country-code TLDs of the registry;
    generic TLDs (.org/.com/.net) return nothing.
    """
    mention = _detect_by_mention(text)
    if mention:
        return mention
    tld_hit = _detect_by_tld(url)
    if tld_hit:
        return tld_hit
    phone_hit = _detect_by_phone(phone)
    if phone_hit:
        return phone_hit
    return None


def normalize_country_field(value: str | None) -> str | None:
    """Normalize a country string from any source into the canonical name."""
    if not value:
        return None
    name = country_name(value)
    if name:
        return name
    # Fuzzy: strip common suffixes ("Republic of X", "X (the)")
    cleaned = re.sub(r"^(the republic of|republic of|federal republic of)\s+", "", value, flags=re.I).strip()
    return country_name(cleaned)
