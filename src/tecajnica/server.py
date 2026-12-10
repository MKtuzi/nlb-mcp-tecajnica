"""MCP server "Tečajnica" - tri orodja za ECB referenčne tečaje.

Transport se izbere prek okoljske spremenljivke MCP_TRANSPORT:
- "stdio" (privzeto) - za Claude Desktop / lokalni razvoj.
- "http"  - Streamable HTTP, za zagon v Dockerju.

Opozorilo (velja za stdio!): nikoli ne uporabljaj print() ali logiraj na
stdout - ta kanal je rezerviran za MCP protokol. ecb_client že loguje na
stderr, zato se tega pravila ni treba zavedati pri vsakem klicu.
"""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal, InvalidOperation

from mcp.server.mcpserver import MCPServer

from tecajnica import ecb_client
from tecajnica.logging_setup import pridobi_logger
from tecajnica.models import (
    TecajnicaError,
    preveri_obdobje,
    preveri_valuto,
    zaokrozi_tecaj,
    zaokrozi_znesek,
)

logger = pridobi_logger("tecajnica.server")
SPLOSNA_NAPAKA = "Prišlo je do nepričakovane napake. Poskusi znova čez nekaj časa."

mcp = MCPServer("tecajnica")


@mcp.tool()
async def tecaj_danes(valuta: str) -> dict:
    """Vrne zadnji objavljeni ECB referenčni tečaj za eno valuto (1 EUR = tečaj * valuta).

    Ob vikendih/praznikih vrne zadnji predhodni delovni dan (ECB ne objavlja
    tečajev ob vikendih), zato odziv vedno vključuje tudi dejanski datum tečaja.
    """
    try:
        v = preveri_valuto(valuta)
        t = await ecb_client.pridobi_zadnji_tecaj(v)
    except TecajnicaError as napaka:
        logger.warning("tecaj_danes(%r): %s", valuta, napaka)
        return {"napaka": str(napaka)}
    except Exception:
        logger.exception("tecaj_danes(%r): nepričakovana napaka", valuta)
        return {"napaka": SPLOSNA_NAPAKA}

    return {
        "valuta": t.valuta,
        "tecaj": str(zaokrozi_tecaj(t.tecaj)),
        "datum": t.datum.isoformat(),
        "vir": "ECB",
    }


@mcp.tool()
async def pretvori_znesek(znesek: float, iz_valute: str, v_valuto: str) -> dict:
    """Pretvori znesek med dvema valutama po zadnjem ECB tečaju.

    EUR<->X gre neposredno prek objavljenega tečaja. X<->Y (ne-EUR valuti)
    gre prek EUR kot vmesne valute (križni tečaj) - to je enak postopek,
    kot ga uporablja sama ECB, saj objavlja tečaje samo relativno na EUR.
    """
    try:
        iz_v = preveri_valuto(iz_valute)
        v_v = preveri_valuto(v_valuto)
        try:
            znesek_d = Decimal(str(znesek))
        except InvalidOperation as napaka:
            raise TecajnicaError(f"Neveljaven znesek: {znesek!r}") from napaka

        tecaj_iz = await ecb_client.pridobi_zadnji_tecaj(iz_v)  # 1 EUR = tecaj_iz.tecaj * iz_v
        if iz_v == v_v:
            rezultat = znesek_d
            uporabljen_tecaj = Decimal("1")
            datum = tecaj_iz.datum
        else:
            tecaj_v = await ecb_client.pridobi_zadnji_tecaj(v_v)  # 1 EUR = tecaj_v.tecaj * v_v
            v_eur = znesek_d / tecaj_iz.tecaj
            rezultat = v_eur * tecaj_v.tecaj
            uporabljen_tecaj = tecaj_v.tecaj / tecaj_iz.tecaj
            datum = min(tecaj_iz.datum, tecaj_v.datum)
    except TecajnicaError as napaka:
        logger.warning("pretvori_znesek(%r, %r, %r): %s", znesek, iz_valute, v_valuto, napaka)
        return {"napaka": str(napaka)}
    except Exception:
        logger.exception(
            "pretvori_znesek(%r, %r, %r): nepričakovana napaka", znesek, iz_valute, v_valuto
        )
        return {"napaka": SPLOSNA_NAPAKA}

    return {
        "znesek": str(zaokrozi_znesek(znesek_d)),
        "iz_valute": iz_v,
        "v_valuto": v_v,
        "rezultat": str(zaokrozi_znesek(rezultat)),
        "uporabljen_tecaj": str(zaokrozi_tecaj(uporabljen_tecaj)),
        "datum": datum.isoformat(),
    }


@mcp.tool()
async def zgodovina(valuta: str, od: date, do: date) -> dict:
    """Seznam objavljenih ECB tečajev za eno valuto v obdobju [od, do] (največ 366 dni)."""
    try:
        v = preveri_valuto(valuta)
        preveri_obdobje(od, do)
        podatki = await ecb_client.pridobi_zgodovino(v, od, do)
    except TecajnicaError as napaka:
        logger.warning("zgodovina(%r, %s, %s): %s", valuta, od, do, napaka)
        return {"napaka": str(napaka)}
    except Exception:
        logger.exception("zgodovina(%r, %s, %s): nepričakovana napaka", valuta, od, do)
        return {"napaka": SPLOSNA_NAPAKA}

    return {
        "valuta": v,
        "zgodovina": [
            {"datum": t.datum.isoformat(), "tecaj": str(zaokrozi_tecaj(t.tecaj))} for t in podatki
        ],
    }


def main() -> None:
    transport = os.environ.get("MCP_TRANSPORT", "stdio").lower()
    if transport not in ("stdio", "http"):
        raise SystemExit(f"Neznan MCP_TRANSPORT: {transport!r} (pričakovano 'stdio' ali 'http')")

    if transport == "stdio":
        mcp.run(transport="stdio")
        return

    # Privzeto (127.0.0.1) ni dosegljivo od zunaj Docker containerja - za HTTP
    # transport moramo poslušati na vseh vmesnikih znotraj containerja.
    host = os.environ.get("MCP_HOST", "0.0.0.0")  # noqa: S104 - namenoma znotraj containerja
    port = int(os.environ.get("MCP_PORT", "8000"))
    mcp.run(transport="streamable-http", host=host, port=port)


if __name__ == "__main__":
    main()
