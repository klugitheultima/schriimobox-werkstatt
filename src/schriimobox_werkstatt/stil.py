"""Gemeinsames Aussehen + Symbole + kleine Bausteine für alle Seiten."""
from __future__ import annotations
from importlib import resources
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QLabel, QMessageBox, QWidget

GRUEN = "#8fc13a"
DUNKEL = "#1d1f24"

STIL = f"""
QListWidget#seitenleiste {{ background: {DUNKEL}; color: #e8e8e8; border: none; font-size: 15px; padding-top: 8px; }}
QListWidget#seitenleiste::item {{ padding: 10px 12px; }}
QListWidget#seitenleiste::item:selected {{ background: {GRUEN}; color: #10200a; }}
QLabel[rolle="titel"] {{ font-size: 22px; font-weight: 600; }}
QLabel[rolle="hinweis"] {{ color: #666; }}
QFrame[rolle="karte"] {{ border: 1px solid #ccc; border-radius: 8px; background: palette(base); }}
QPushButton[rolle="haupt"] {{ background: {GRUEN}; color: #10200a; font-weight: 600; padding: 6px 14px; border-radius: 4px; }}
QPushButton[rolle="gefahr"] {{ background: #c0392b; color: white; font-weight: 600; padding: 6px 14px; border-radius: 4px; }}
"""

_SYMBOLE = {  # Seiten-Symbolname -> Freedesktop-Themenname
    "app": "audio-speakers", "uebersicht": "go-home", "sd": "media-flash", "karten": "contact-new",
    "firmware": "applications-electronics", "platine": "applications-engineering",
    "anleitung": "help-contents", "einstellungen": "preferences-system",
}


def symbol(name: str) -> QIcon:
    if name == "app":
        try:
            p = resources.files(__package__) / "daten" / "icon.svg"
            if p.is_file():
                return QIcon(str(p))
        except Exception:
            pass
    return QIcon.fromTheme(_SYMBOLE.get(name, name or "folder"))


def titel(text: str, hinweis: str = "") -> QWidget:
    w = QWidget()
    from PySide6.QtWidgets import QVBoxLayout
    l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 6)
    t = QLabel(text); t.setProperty("rolle", "titel"); l.addWidget(t)
    if hinweis:
        h = QLabel(hinweis); h.setProperty("rolle", "hinweis"); h.setWordWrap(True); l.addWidget(h)
    return w


def frage(parent, titel_: str, text: str, gefaehrlich: bool = False) -> bool:
    """Ja/Nein-Frage. gefaehrlich=True: „Nein“ ist vorausgewählt."""
    std = QMessageBox.No if gefaehrlich else QMessageBox.Yes
    return QMessageBox.question(parent, titel_, text, QMessageBox.Yes | QMessageBox.No, std) == QMessageBox.Yes


def fehler(parent, text: str):
    QMessageBox.warning(parent, "Hinweis", text)
