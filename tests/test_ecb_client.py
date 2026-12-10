"""Testi za ecb_client.py - HTTP klici na ECB, CSV parsing, retry, predpomnilnik.

Noben test ne kliče resničnega omrežja: pytest-httpx (fixture `httpx_mock`)
prestreže vse klice httpx.AsyncClient.
"""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from tecajnica import ecb_client
from tecajnica.models import EcbNedosegljiv, NeznanaValuta, NiPodatkov, Tecaj

CSV_GLAVA = "CURRENCY,TIME_PERIOD,OBS_VALUE"


def _csv(*vrstice: tuple[str, str, str]) -> str:
    """Zgradi minimalen ECB-podoben CSV iz (valuta, datum, tečaj) trojic."""
    telo = "\n".join(f"{v},{d},{t}" for v, d, t in vrstice)
    return f"{CSV_GLAVA}\n{telo}\n"


# --- _parse_csv -------------------------------------------------------------


def test_parse_csv_prazen_niz_vrne_prazen_seznam():
    assert ecb_client._parse_csv("") == []
    assert ecb_client._parse_csv("   \n  ") == []


def test_parse_csv_preskoci_neberljivo_vrstico(caplog):
    besedilo = CSV_GLAVA + "\nUSD,2026-12-09,1.088\nGBP,ni-datum,xxx\n"
    rezultat = ecb_client._parse_csv(besedilo)
    assert rezultat == [Tecaj(valuta="USD", tecaj=Decimal("1.088"), datum=date(2026, 12, 9))]


# --- pridobi_zadnji_tecaj -----------------------------------------------------


async def test_pridobi_zadnji_tecaj_normalen(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    tecaj = await ecb_client.pridobi_zadnji_tecaj("USD")
    assert tecaj == Tecaj(valuta="USD", tecaj=Decimal("1.088"), datum=date(2026, 12, 9))


async def test_pridobi_zadnji_tecaj_eur_ne_klice_omrezja(httpx_mock):
    tecaj = await ecb_client.pridobi_zadnji_tecaj("EUR")
    assert tecaj.valuta == "EUR"
    assert tecaj.tecaj == Decimal("1")
    assert tecaj.datum == date.today()
    assert httpx_mock.get_requests() == []


async def test_pridobi_zadnji_tecaj_neznana_valuta(httpx_mock):
    httpx_mock.add_response(status_code=404)
    with pytest.raises(NeznanaValuta):
        await ecb_client.pridobi_zadnji_tecaj("ZZZ")


async def test_pridobi_zadnji_tecaj_prazen_odziv_sprozi_ni_podatkov(httpx_mock):
    httpx_mock.add_response(text="")
    with pytest.raises(NiPodatkov):
        await ecb_client.pridobi_zadnji_tecaj("USD")


# --- pridobi_zgodovino --------------------------------------------------------


async def test_pridobi_zgodovino_normalen(httpx_mock):
    httpx_mock.add_response(
        text=_csv(
            ("USD", "2026-12-07", "1.0865"),
            ("USD", "2026-12-08", "1.0846"),
            ("USD", "2026-12-09", "1.0880"),
        )
    )
    podatki = await ecb_client.pridobi_zgodovino("USD", date(2026, 12, 7), date(2026, 12, 9))
    assert [t.datum for t in podatki] == [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)]


async def test_pridobi_zgodovino_eur_vrne_ves_razpon_brez_klica(httpx_mock):
    podatki = await ecb_client.pridobi_zgodovino("EUR", date(2026, 12, 7), date(2026, 12, 9))
    assert [t.datum for t in podatki] == [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)]
    assert all(t.tecaj == Decimal("1") for t in podatki)
    assert httpx_mock.get_requests() == []


async def test_pridobi_zgodovino_vikend_sprozi_ni_podatkov(httpx_mock):
    httpx_mock.add_response(text="")  # ECB vrne prazno telo za obdobje brez delovnih dni
    with pytest.raises(NiPodatkov):
        await ecb_client.pridobi_zgodovino("USD", date(2026, 12, 5), date(2026, 12, 6))


# --- retry na omrežne/5xx napake ---------------------------------------------


async def test_omrezna_napaka_izcrpa_poskuse_in_sprozi_ecb_nedosegljiv(httpx_mock):
    for _ in range(ecb_client.MAX_POSKUSI):
        httpx_mock.add_exception(httpx.ConnectError("ni povezave"))
    with pytest.raises(EcbNedosegljiv):
        await ecb_client.pridobi_zadnji_tecaj("USD")


async def test_5xx_nato_uspeh_na_drugem_poskusu(httpx_mock):
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    tecaj = await ecb_client.pridobi_zadnji_tecaj("USD")
    assert tecaj.tecaj == Decimal("1.088")


async def test_404_se_ne_ponovi(httpx_mock):
    """404 pomeni neznano valuto in ni razlog za retry - samo en klic na omrežje."""
    httpx_mock.add_response(status_code=404)
    with pytest.raises(NeznanaValuta):
        await ecb_client.pridobi_zadnji_tecaj("ZZZ")
    assert len(httpx_mock.get_requests()) == 1


async def test_timeout_se_obravnava_enako_kot_omrezna_napaka(httpx_mock):
    """Timeout je httpx.TransportError tako kot ConnectError - tudi on sproži retry."""
    httpx_mock.add_exception(httpx.ReadTimeout("prepočasen odziv"))
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    tecaj = await ecb_client.pridobi_zadnji_tecaj("USD")
    assert tecaj.tecaj == Decimal("1.088")


async def test_uspesen_klic_se_zabeleži_na_info_nivoju(httpx_mock, caplog):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    with caplog.at_level("INFO", logger="tecajnica.ecb_client"):
        await ecb_client.pridobi_zadnji_tecaj("USD")
    assert any("USD" in zapis.message for zapis in caplog.records)


# --- predpomnilnik -------------------------------------------------------------


async def test_predpomnilnik_prepreci_drugi_klic(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    prvi = await ecb_client.pridobi_zadnji_tecaj("USD")
    drugi = await ecb_client.pridobi_zadnji_tecaj("USD")
    assert prvi == drugi
    assert len(httpx_mock.get_requests()) == 1


# --- vsaka poizvedba mora biti omejena ----------------------------------------


async def test_zadnji_tecaj_vedno_poslje_last_n_observations(httpx_mock):
    """Brez tega parametra bi ECB vrnil celotno zgodovino valute - ni vljudno."""
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    await ecb_client.pridobi_zadnji_tecaj("USD")
    (zahteva,) = httpx_mock.get_requests()
    assert "lastNObservations" in zahteva.url.params
    assert "startPeriod" not in zahteva.url.params
    assert "endPeriod" not in zahteva.url.params


async def test_predpomnilnik_po_poteku_ttl_gre_znova_na_splet(httpx_mock, monkeypatch):
    casovnik = {"t": 0.0}
    monkeypatch.setattr(ecb_client.time, "monotonic", lambda: casovnik["t"])

    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    await ecb_client.pridobi_zadnji_tecaj("USD")

    casovnik["t"] += ecb_client.CACHE_TTL_S + 1
    httpx_mock.add_response(text=_csv(("USD", "2026-12-10", "1.090")))
    drugi = await ecb_client.pridobi_zadnji_tecaj("USD")

    assert drugi.datum == date(2026, 12, 10)
    assert len(httpx_mock.get_requests()) == 2


async def test_pridobi_brez_omejitve_sprozi_value_error():
    with pytest.raises(ValueError):
        await ecb_client._pridobi("USD", {"format": "csvdata"})


async def test_zgodovina_vedno_poslje_start_in_end_period(httpx_mock):
    """Brez teh dveh parametrov bi ECB vrnil celotno zgodovino valute - ni vljudno."""
    httpx_mock.add_response(
        text=_csv(("USD", "2026-12-07", "1.0865"), ("USD", "2026-12-08", "1.0846"))
    )
    await ecb_client.pridobi_zgodovino("USD", date(2026, 12, 7), date(2026, 12, 8))
    (zahteva,) = httpx_mock.get_requests()
    assert zahteva.url.params["startPeriod"] == "2026-12-07"
    assert zahteva.url.params["endPeriod"] == "2026-12-08"
    assert "lastNObservations" not in zahteva.url.params
