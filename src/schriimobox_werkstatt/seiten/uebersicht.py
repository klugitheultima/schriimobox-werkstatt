"""Startseite: Willkommen und geführter Ablauf."""
from __future__ import annotations
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from .. import config, werkzeuge
from ..stil import titel

LINUX = sys.platform.startswith("linux")

# (Seite, Überschrift, Beschreibung, nötige Werkzeuge, braucht Projektordner)
SCHRITTE = [
    ("sdkarte", "Musik auf die SD-Karte",
     "Hörspiele und Lieder aufbereiten (gleiche Lautstärke, passendes Format) und auf die Karte schreiben.",
     ["ffmpeg", "ffprobe"] + (["udisksctl", "mkfs.vfat"] if LINUX else []), True),
    ("karten", "Karten und Aufkleber drucken",
     "Kartenliste ansehen, Aufkleber mit Cover gestalten und drucken.", [], True),
    ("firmware", "Firmware auf den Nano",
     "Programm der Box einstellen, bauen und per USB auf den Arduino Nano spielen.",
     ["git", "pio", "avrdude"], False),
    ("platine", "Platine nachvollziehen",
     "Bauteile, Netze und Anschlüsse der Platine ansehen; Bestückungsliste zum Löten.", [], True),
    ("anleitung", "Anleitung",
     "Bedienung der Box und der Werkstatt, mit Suche und Fehlerhilfe.", [], False),
]


class Seite(QWidget):
    TITEL = "Start"
    SYMBOL = "uebersicht"
    KURZ = "Willkommen und geführter Ablauf"

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        aussen = QVBoxLayout(self)
        aussen.addWidget(titel("Willkommen in der Schriimobox-Werkstatt",
            "Alles rund um die selbstgebaute Musikbox: Musik, Karten, Firmware, Platine. "
            "Am besten der Reihe nach von 1 bis 5."))
        self.hinweis = QFrame(); self.hinweis.setProperty("rolle", "karte")
        self.hinweis.setStyleSheet("QFrame { background: #fff3cd; border: 1px solid #e0b84a; border-radius: 8px; }"
                                   "QLabel { border: none; background: transparent; }")
        hl = QHBoxLayout(self.hinweis)
        t = QLabel("<b>Es ist noch kein Projektordner gesetzt.</b><br>"
                   "Die Werkstatt braucht einen Ordner, in dem deine Musik, Kartenliste, Platine und Firmware liegen.")
        t.setWordWrap(True)
        b = QPushButton("Zu den Einstellungen"); b.setProperty("rolle", "haupt")
        b.clicked.connect(lambda: fenster.gehe_zu("einstellungen"))
        hl.addWidget(t, 1); hl.addWidget(b)
        aussen.addWidget(self.hinweis)

        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QScrollArea.NoFrame)
        inhalt = QWidget(); sa.setWidget(inhalt)
        self.liste = QVBoxLayout(inhalt)
        self.liste.setSpacing(10)
        aussen.addWidget(sa, 1)
        self.karten = []
        for i, (seite, kopf, text, tools, proj) in enumerate(SCHRITTE, 1):
            self.karten.append(self._karte(i, seite, kopf, text, tools, proj))
        self.liste.addStretch()
        self.betreten()

    def _karte(self, nr, seite, kopf, text, tools, proj):
        k = QFrame(); k.setProperty("rolle", "karte")
        h = QHBoxLayout(k); h.setContentsMargins(14, 10, 14, 10)
        n = QLabel(str(nr)); n.setFixedSize(40, 40); n.setAlignment(Qt.AlignCenter)
        n.setStyleSheet("background: #8fc13a; color: #10200a; border-radius: 20px; font-size: 20px; font-weight: 700;")
        h.addWidget(n, 0, Qt.AlignTop)
        mitte = QVBoxLayout()
        ueb = QLabel(f"<b style='font-size:16px'>{kopf}</b>")
        beschr = QLabel(text); beschr.setWordWrap(True)
        status = QLabel(); status.setWordWrap(True); status.setTextFormat(Qt.RichText)
        mitte.addWidget(ueb); mitte.addWidget(beschr); mitte.addWidget(status)
        h.addLayout(mitte, 1)
        knopf = QPushButton("Öffnen"); knopf.setProperty("rolle", "haupt")
        knopf.clicked.connect(lambda: self.fenster.gehe_zu(seite))
        h.addWidget(knopf, 0, Qt.AlignVCenter)
        self.liste.addWidget(k)
        return (status, tools, proj)

    def betreten(self):
        e = config.aktuell()
        self.hinweis.setVisible(not e.projekt)
        st = werkzeuge.status()
        for status, tools, proj in self.karten:
            zeilen = []
            if proj and not e.projekt:
                zeilen.append("<span style='color:#b26a00'>Projektordner fehlt (Einstellungen).</span>")
            fehlt = [t for t in tools if not st.get(t)]
            for t in fehlt:
                zeilen.append(f"<span style='color:#b3261e'>{t} fehlt:</span> "
                              f"<span style='color:#666'>{werkzeuge.HINWEISE[t]}</span>")
            if not zeilen:
                zeilen.append("<span style='color:#2e7d32'>Bereit.</span>" if (tools or proj) else
                              "<span style='color:#2e7d32'>Immer verfügbar.</span>")
            status.setText("<br>".join(zeilen))
