"""Testi za tri MCP orodja v server.py.

Orodja so klicana neposredno (so navadne async funkcije, @mcp.tool() jih
samo registrira in vrne nespremenjene), ne prek celotnega MCP protokola -
to je dovolj za preverjanje poslovne logike, protokol pa preveri
MCPServer.call_tool v ročnem smoke testu (glej dnevnik.md).
"""

from datetime import date

from tecajnica import ecb_client
from tecajnica.server import pretvori_znesek, tecaj_danes, zgodovina

CSV_GLAVA = "CURRENCY,TIME_PERIOD,OBS_VALUE"


def _csv(*vrstice: tuple[str, str, str]) -> str:
    telo = "\n".join(f"{v},{d},{t}" for v, d, t in vrstice)
    return f"{CSV_GLAVA}\n{telo}\n"


# --- tecaj_danes --------------------------------------------------------------


async def test_tecaj_danes_normalen(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    rezultat = await tecaj_danes("usd")  # male črke morajo delovati
    assert rezultat == {
        "valuta": "USD",
        "tecaj": "1.0880",
        "datum": "2026-12-09",
        "vir": "ECB",
    }


async def test_tecaj_danes_neznana_valuta(httpx_mock, caplog):
    httpx_mock.add_response(status_code=404)
    with caplog.at_level("WARNING", logger="tecajnica.server"):
        rezultat = await tecaj_danes("ZZZ")
    assert "napaka" in rezultat
    assert any(zapis.levelname == "WARNING" for zapis in caplog.records)


async def test_tecaj_danes_neveljavna_oblika_brez_klica_omrezja(httpx_mock):
    rezultat = await tecaj_danes("US")  # samo 2 znaka
    assert "napaka" in rezultat
    assert httpx_mock.get_requests() == []


async def test_tecaj_danes_nepricakovana_napaka_ne_podre_streznika(monkeypatch, caplog):
    async def pocenjen(_valuta):
        raise RuntimeError("nepričakovan hrošč")

    monkeypatch.setattr(ecb_client, "pridobi_zadnji_tecaj", pocenjen)
    with caplog.at_level("ERROR", logger="tecajnica.server"):
        rezultat = await tecaj_danes("USD")

    assert "napaka" in rezultat
    # notranjih podrobnosti (ime izjeme) ne razkrivamo klicatelju, samo v logu
    assert "RuntimeError" not in rezultat["napaka"]
    assert any(zapis.levelname == "ERROR" for zapis in caplog.records)


# --- pretvori_znesek -----------------------------------------------------------


async def test_pretvori_znesek_direktno_eur_usd(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    rezultat = await pretvori_znesek(50, "EUR", "USD")
    assert rezultat == {
        "znesek": "50.00",
        "iz_valute": "EUR",
        "v_valuto": "USD",
        "rezultat": "54.40",
        "uporabljen_tecaj": "1.0880",
        "datum": "2026-12-09",
    }


async def test_pretvori_znesek_krizno_prek_eur(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.0880")))  # iz_valute najprej
    httpx_mock.add_response(text=_csv(("GBP", "2026-12-09", "0.8339")))  # nato v_valuto
    rezultat = await pretvori_znesek(100, "USD", "GBP")
    assert rezultat["iz_valute"] == "USD"
    assert rezultat["v_valuto"] == "GBP"
    assert rezultat["rezultat"] == "76.65"
    assert rezultat["datum"] == "2026-12-09"


async def test_pretvori_znesek_enaka_valuta_ne_klice_dvakrat(httpx_mock):
    httpx_mock.add_response(text=_csv(("USD", "2026-12-09", "1.088")))
    rezultat = await pretvori_znesek(10, "USD", "usd")
    assert rezultat["rezultat"] == "10.00"
    assert rezultat["uporabljen_tecaj"] == "1.0000"
    assert len(httpx_mock.get_requests()) == 1  # ni smisla vleči tečaja dvakrat


async def test_pretvori_znesek_neznana_valuta(httpx_mock):
    httpx_mock.add_response(status_code=404)
    rezultat = await pretvori_znesek(10, "ZZZ", "EUR")
    assert "napaka" in rezultat


async def test_pretvori_znesek_neveljaven_znesek_brez_klica_omrezja(httpx_mock):
    # Klic mimo tipskih oznak (npr. iz testa ali manj strogega klienta) ne sme podreti strežnika.
    rezultat = await pretvori_znesek("ni-stevilka", "EUR", "USD")
    assert "napaka" in rezultat
    assert httpx_mock.get_requests() == []


async def test_pretvori_znesek_nepricakovana_napaka_ne_podre_streznika(monkeypatch):
    async def pocenjen(_valuta):
        raise RuntimeError("nepričakovan hrošč")

    monkeypatch.setattr(ecb_client, "pridobi_zadnji_tecaj", pocenjen)
    rezultat = await pretvori_znesek(10, "EUR", "USD")
    assert "napaka" in rezultat


# --- zgodovina -----------------------------------------------------------------


async def test_zgodovina_normalen(httpx_mock):
    httpx_mock.add_response(
        text=_csv(("USD", "2026-12-07", "1.0865"), ("USD", "2026-12-08", "1.0846"))
    )
    rezultat = await zgodovina("USD", date(2026, 12, 7), date(2026, 12, 8))
    assert rezultat == {
        "valuta": "USD",
        "zgodovina": [
            {"datum": "2026-12-07", "tecaj": "1.0865"},
            {"datum": "2026-12-08", "tecaj": "1.0846"},
        ],
    }


async def test_zgodovina_vikend_vrne_jasno_napako(httpx_mock):
    httpx_mock.add_response(text="")
    rezultat = await zgodovina("USD", date(2026, 12, 5), date(2026, 12, 6))
    assert "napaka" in rezultat


async def test_zgodovina_od_vecji_kot_do_brez_klica_omrezja(httpx_mock):
    rezultat = await zgodovina("USD", date(2026, 12, 9), date(2026, 12, 1))
    assert "napaka" in rezultat
    assert httpx_mock.get_requests() == []


async def test_zgodovina_nepricakovana_napaka_ne_podre_streznika(monkeypatch):
    async def pocenjen(_valuta, _od, _do):
        raise RuntimeError("nepričakovan hrošč")

    monkeypatch.setattr(ecb_client, "pridobi_zgodovino", pocenjen)
    rezultat = await zgodovina("USD", date(2026, 12, 1), date(2026, 12, 9))
    assert "napaka" in rezultat


async def test_zgodovina_predolgo_obdobje_brez_klica_omrezja(httpx_mock):
    rezultat = await zgodovina("USD", date(2020, 1, 1), date(2025, 1, 1))
    assert "napaka" in rezultat
    assert httpx_mock.get_requests() == []
