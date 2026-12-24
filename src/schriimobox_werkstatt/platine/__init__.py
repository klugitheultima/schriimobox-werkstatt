"""Platine nachvollziehen: KiCad-Dateien lesen (nur lesen, nie schreiben).

    from schriimobox_werkstatt.platine import laden
    p = laden(Path(".../platine"))          # -> modell.Platine
    p.verbunden_mit("A1", "17")             # [("C13","1"), ("C14","1"), ("P1","8")]

Die Module hier kommen ohne Qt aus, außer `ansicht.py` (Platinenzeichnung).
"""
from .modell import Platine, Bauteil, Pad, laden  # noqa: F401
