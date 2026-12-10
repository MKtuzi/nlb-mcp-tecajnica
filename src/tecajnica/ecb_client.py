"""Client for the ECB Data Portal exchange-rate (EXR) dataset.

Documented and verified live on 10. 12. 2026 (see PREDAJA_CC.md § 2):
- GET https://data-api.ecb.europa.eu/service/data/EXR/D.{VALUTA}.EUR.SP00.A
- format=csvdata gives flat columns (TIME_PERIOD, OBS_VALUE, CURRENCY, ...) --
  we use this instead of format=jsondata (SDMX-JSON) because the nested
  dataSets/structure/observations shape is much harder to parse correctly
  for no real benefit here.
- Unknown currency code -> HTTP 404.
- Valid currency but no observation in the requested window (e.g. a
  weekend-only startPeriod/endPeriod range) -> HTTP 200 with an empty body.
- No API key is required and no rate limit is documented, so we are polite:
  a short retry-with-backoff on network/5xx errors, and a 1h in-memory cache.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import sys
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import httpx

from tecajnica.models import EcbNedosegljiv, NeznanaValuta, NiPodatkov, Tecaj

BASE_URL = "https://data-api.ecb.europa.eu/service/data/EXR"

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_POSKUSI = 3
ZACETNI_ZAMIK_S = 1.0  # exponential backoff: 1s, 2s (samo na 5xx/omrežne napake)
CACHE_TTL_S = 3600.0  # 1 ura

# MCP stdio transport uses stdout for the protocol itself, so all logging
# (incl. retries below) must go to stderr, never stdout.
logger = logging.getLogger("tecajnica.ecb_client")
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)

_cache: dict[tuple, tuple[float, list[Tecaj]]] = {}


def _cache_get(kljuc: tuple) -> list[Tecaj] | None:
    vnos = _cache.get(kljuc)
    if vnos is None:
        return None
    shranjeno_ob, podatki = vnos
    if time.monotonic() - shranjeno_ob > CACHE_TTL_S:
        del _cache[kljuc]
        return None
    return podatki


def _cache_set(kljuc: tuple, podatki: list[Tecaj]) -> None:
    _cache[kljuc] = (time.monotonic(), podatki)


def _parse_csv(besedilo: str) -> list[Tecaj]:
    """Parse ECB's flat CSV response into a list of Tecaj, newest last.

    Weekend/holiday-only ranges come back as an empty body -> empty list,
    which is not an error by itself (the caller decides).
    """
    if not besedilo.strip():
        return []
    rezultati: list[Tecaj] = []
    for vrstica in csv.DictReader(io.StringIO(besedilo)):
        try:
            rezultati.append(
                Tecaj(
                    valuta=vrstica["CURRENCY"],
                    tecaj=Decimal(vrstica["OBS_VALUE"]),
                    datum=date.fromisoformat(vrstica["TIME_PERIOD"]),
                )
            )
        except (KeyError, ValueError, InvalidOperation) as napaka:
            logger.warning("Preskočena neberljiva vrstica v ECB CSV odzivu: %s", napaka)
    rezultati.sort(key=lambda t: t.datum)
    return rezultati


async def _poizvedi_z_retry(url: str, params: dict) -> httpx.Response:
    """GET z do MAX_POSKUSI poskusi; ponovi samo na 5xx in omrežne napake."""
    zadnja_napaka: Exception | None = None
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        for poskus in range(1, MAX_POSKUSI + 1):
            try:
                odziv = await client.get(url, params=params)
            except httpx.TransportError as napaka:
                zadnja_napaka = napaka
            else:
                if odziv.status_code == 404:
                    return odziv  # neznana valuta - obravnava klicatelj, ni smisla ponavljati
                if odziv.status_code < 500:
                    odziv.raise_for_status()
                    return odziv
                zadnja_napaka = httpx.HTTPStatusError(
                    f"ECB je vrnil HTTP {odziv.status_code}",
                    request=odziv.request,
                    response=odziv,
                )
            if poskus < MAX_POSKUSI:
                zamik = ZACETNI_ZAMIK_S * (2 ** (poskus - 1))
                logger.warning(
                    "Poskus %d/%d ni uspel (%s), nov poskus čez %.1fs",
                    poskus,
                    MAX_POSKUSI,
                    zadnja_napaka,
                    zamik,
                )
                await asyncio.sleep(zamik)
    raise EcbNedosegljiv(str(zadnja_napaka))


async def _pridobi(valuta: str, params: dict) -> list[Tecaj]:
    # Brez enega od teh parametrov bi ECB vrnil celotno zgodovino valute -
    # to ni vljudno (glej PREDAJA_CC.md § 2) in bi bilo počasno.
    if "lastNObservations" not in params and not {"startPeriod", "endPeriod"} <= params.keys():
        raise ValueError(
            "Poizvedba brez 'lastNObservations' ali 'startPeriod'+'endPeriod' ni dovoljena."
        )

    kljuc = (valuta, tuple(sorted(params.items())))
    iz_predpomnilnika = _cache_get(kljuc)
    if iz_predpomnilnika is not None:
        return iz_predpomnilnika

    url = f"{BASE_URL}/D.{valuta}.EUR.SP00.A"
    odziv = await _poizvedi_z_retry(url, params)
    if odziv.status_code == 404:
        raise NeznanaValuta(valuta)

    podatki = _parse_csv(odziv.text)
    _cache_set(kljuc, podatki)
    return podatki


async def pridobi_zadnji_tecaj(valuta: str) -> Tecaj:
    """Zadnji objavljeni tečaj za eno valuto (ECB "lastNObservations=1").

    Ker ECB objavlja tečaje samo ob delovnih dnevih, to na vikendih/praznikih
    samodejno vrne petkov (ali zadnji predhodni delovni dan) tečaj.
    """
    if valuta == "EUR":
        return Tecaj(valuta="EUR", tecaj=Decimal("1"), datum=date.today())

    podatki = await _pridobi(valuta, {"lastNObservations": "1", "format": "csvdata"})
    if not podatki:
        raise NiPodatkov(valuta)
    return podatki[-1]


async def pridobi_zgodovino(valuta: str, od: date, do: date) -> list[Tecaj]:
    """Vsi objavljeni tečaji za eno valuto v obdobju [od, do] (meje vključno)."""
    if valuta == "EUR":
        return [
            Tecaj(valuta="EUR", tecaj=Decimal("1"), datum=od + timedelta(days=i))
            for i in range((do - od).days + 1)
        ]

    podatki = await _pridobi(
        valuta,
        {"startPeriod": od.isoformat(), "endPeriod": do.isoformat(), "format": "csvdata"},
    )
    if not podatki:
        raise NiPodatkov(
            valuta,
            "V izbranem obdobju ni delovnega dne z objavljenim tečajem "
            "(verjetno gre izključno za vikend ali praznik).",
        )
    return podatki
