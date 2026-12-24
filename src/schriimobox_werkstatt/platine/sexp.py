"""Kleiner Leser für KiCad-S-Ausdrücke (.kicad_pcb, .kicad_sch).

Ergebnis: verschachtelte Listen aus str. Zeichenketten in Anführungszeichen
werden als `Text` (Unterklasse von str) geliefert, damit man sie von Atomen
unterscheiden kann – meist egal.
"""
from __future__ import annotations
import re

_TOKEN = re.compile(r'\(|\)|"((?:[^"\\]|\\.)*)"|([^\s()"]+)', re.S)
_ESC = re.compile(r'\\(.)')


class Text(str):
    """Zeichenkette, die in der Datei in Anführungszeichen stand."""


def _unescape(s: str) -> str:
    if "\\" not in s:
        return s
    return _ESC.sub(lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def parse(text: str) -> list:
    """Liest den ersten (äußersten) Ausdruck."""
    stapel: list[list] = []
    aktuell: list | None = None
    ergebnis = None
    for m in _TOKEN.finditer(text):
        t = m.group(0)
        if t == "(":
            neu: list = []
            if aktuell is not None:
                aktuell.append(neu)
                stapel.append(aktuell)
            aktuell = neu
            if ergebnis is None:
                ergebnis = neu
        elif t == ")":
            if not stapel:
                return ergebnis
            aktuell = stapel.pop()
        elif m.group(1) is not None:
            if aktuell is not None:
                aktuell.append(Text(_unescape(m.group(1))))
        else:
            if aktuell is not None:
                aktuell.append(m.group(2))
    if ergebnis is None:
        raise ValueError("Kein S-Ausdruck gefunden")
    return ergebnis


def kinder(knoten: list, name: str):
    """Alle direkten Unterlisten mit diesem Kopf."""
    for k in knoten[1:]:
        if isinstance(k, list) and k and k[0] == name:
            yield k


def kind(knoten: list, name: str):
    for k in kinder(knoten, name):
        return k
    return None


def wert(knoten: list, name: str, standard=None, index: int = 1):
    k = kind(knoten, name)
    if k is None or len(k) <= index:
        return standard
    return k[index]


def zahl(x, standard: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return standard


def xy(knoten: list | None, name: str = "at") -> tuple[float, float, float]:
    """(at x y [winkel]) -> (x, y, winkel)."""
    k = kind(knoten, name) if knoten is not None else None
    if k is None:
        return 0.0, 0.0, 0.0
    return zahl(k[1] if len(k) > 1 else 0), zahl(k[2] if len(k) > 2 else 0), zahl(k[3] if len(k) > 3 else 0)
