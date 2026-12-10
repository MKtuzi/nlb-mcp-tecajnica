"""Shared data types, validation and exceptions for the tecajnica MCP server."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

VALUTA_RE = re.compile(r"^[A-Z]{3}$")
MAX_DNI_ZGODOVINE = 366

ZNESEK_DECIMALKE = Decimal("0.01")
TECAJ_DECIMALKE = Decimal("0.0001")


class TecajnicaError(Exception):
    """Base class for all errors the MCP tools raise; never propagate raw exceptions."""


class NeznanaValuta(TecajnicaError):
    def __init__(self, valuta: str):
        super().__init__(f"Neznana ali neveljavna valuta: '{valuta}'.")
        self.valuta = valuta


class NeveljavnoObdobje(TecajnicaError):
    pass


class EcbNedosegljiv(TecajnicaError):
    def __init__(self, podrobnosti: str):
        super().__init__(f"ECB Data Portal ni dosegljiv: {podrobnosti}")


class NiPodatkov(TecajnicaError):
    def __init__(self, valuta: str, podrobnosti: str = ""):
        sporocilo = f"Za valuto '{valuta}' ni podatkov."
        if podrobnosti:
            sporocilo += f" {podrobnosti}"
        super().__init__(sporocilo)
        self.valuta = valuta


@dataclass(frozen=True)
class Tecaj:
    """En objavljen ECB referenčni tečaj: 1 EUR = tecaj * valuta."""

    valuta: str
    tecaj: Decimal
    datum: date


@dataclass(frozen=True)
class PretvorbaRezultat:
    znesek: Decimal
    iz_valute: str
    v_valuto: str
    rezultat: Decimal
    uporabljen_tecaj: Decimal
    datum: date


def preveri_valuto(valuta: str) -> str:
    """Preveri in normalizira obliko valute (3 velike črke, npr. 'USD').

    Preverja samo obliko kode (ISO 4217 videz) – ali valuta dejansko
    obstaja pri ECB, se izkaže šele iz odziva strežnika (404 -> NeznanaValuta).
    """
    valuta = valuta.strip().upper()
    if not VALUTA_RE.match(valuta):
        raise NeznanaValuta(valuta)
    return valuta


def preveri_obdobje(od: date, do: date) -> None:
    """Preveri, da je obdobje smiselno (od <= do) in ne daljše od MAX_DNI_ZGODOVINE."""
    if od > do:
        raise NeveljavnoObdobje(f"Začetni datum ({od}) je za končnim datumom ({do}).")
    if (do - od).days > MAX_DNI_ZGODOVINE:
        raise NeveljavnoObdobje(
            f"Obdobje ({(do - od).days} dni) je daljše od dovoljenih {MAX_DNI_ZGODOVINE} dni."
        )


def zaokrozi_znesek(znesek: Decimal) -> Decimal:
    """Zaokroži denarni znesek na 2 decimalki (navadno zaokroževanje)."""
    return znesek.quantize(ZNESEK_DECIMALKE, rounding=ROUND_HALF_UP)


def zaokrozi_tecaj(tecaj: Decimal) -> Decimal:
    """Zaokroži tečaj na 4 decimalke – ECB sama objavlja do 4-5 decimalk."""
    return tecaj.quantize(TECAJ_DECIMALKE, rounding=ROUND_HALF_UP)
