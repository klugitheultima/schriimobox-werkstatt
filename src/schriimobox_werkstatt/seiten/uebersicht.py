"""Startseite: Willkommen, geführter Ablauf und ein Blick auf das eigene Projekt."""
from __future__ import annotations
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import config, werkzeuge
from ..stil import AMPEL, FARBEN as F, logo, symbol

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
SYMBOL_FUER = {"sdkarte": "sd", "karten": "karten", "firmware": "firmware", "platine": "platine",
               "anleitung": "anleitung"}


def _bild(name: str) -> QPixmap:
    from importlib import resources
    try:
        p = resources.files("schriimobox_werkstatt").joinpath("daten", "bilder", name)
        return QPixmap(str(p)) if p.is_file() else QPixmap()
    except Exception:
        return QPixmap()


def _gefuellt(pm: QPixmap, w: int, h: int, radius: float = 12, fokus_y: float = 0.5) -> QPixmap:
    """Bild so zuschneiden, dass es w×h ganz füllt, mit runden Ecken."""
    dpr = 2.0
    aus = QPixmap(int(w * dpr), int(h * dpr)); aus.fill(Qt.transparent)
    if pm.isNull():
        return aus
    s = pm.scaled(aus.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = (s.width() - aus.width()) // 2
    y = int((s.height() - aus.height()) * fokus_y)
    p = QPainter(aus); p.setRenderHint(QPainter.Antialiasing)
    weg = QPainterPath(); weg.addRoundedRect(QRectF(0, 0, aus.width(), aus.height()), radius * dpr, radius * dpr)
    p.setClipPath(weg); p.drawPixmap(0, 0, s, x, y, aus.width(), aus.height()); p.end()
    aus.setDevicePixelRatio(dpr)
    return aus


class Kopfbild(QFrame):
    """Großer Kopf: dunkelgrüne Fläche mit Logo links, Foto der Box rechts, weich ineinander verlaufend."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(232)
        self.foto = _bild("cover.jpg")
        self._cache: tuple[QSize, QPixmap] | None = None
        v = QVBoxLayout(self); v.setContentsMargins(40, 34, 40, 30); v.setSpacing(0)
        lg = QLabel(); lg.setPixmap(logo(54, F["bambus_hell"])); lg.setStyleSheet("background: transparent;")
        v.addWidget(lg, 0, Qt.AlignLeft)
        v.addSpacing(14)
        t = QLabel("Willkommen in der Werkstatt")
        t.setStyleSheet("color: #ffffff; font-size: 24px; font-weight: 700; background: transparent;")
        v.addWidget(t)
        u = QLabel("Musik, Karten, Firmware und Platine für deine Schriimobox – am besten der Reihe nach.")
        u.setStyleSheet("color: #cfe3b6; font-size: 14px; background: transparent;"); u.setWordWrap(True)
        u.setMaximumWidth(680)
        v.addSpacing(4); v.addWidget(u)
        v.addStretch()
        self.projekt = QLabel(); self.projekt.setTextFormat(Qt.RichText)
        self.projekt.setStyleSheet("color: #e6f2d6; background: rgba(255,255,255,0.10); border-radius: 11px;"
                                   " padding: 4px 12px; font-size: 12px;")
        v.addWidget(self.projekt, 0, Qt.AlignLeft)

    def paintEvent(self, ereignis):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        weg = QPainterPath(); weg.addRoundedRect(r, 18, 18); p.setClipPath(weg)
        p.fillRect(r, QColor(F["dunkel"]))
        if not self.foto.isNull():
            bw = r.width() * 0.52
            if self._cache is None or self._cache[0] != QSize(int(bw), int(r.height())):
                self._cache = (QSize(int(bw), int(r.height())), _gefuellt(self.foto, int(bw), int(r.height()), 0, 0.35))
            p.drawPixmap(int(r.width() - bw), 0, self._cache[1])
            g = QLinearGradient(r.width() - bw, 0, r.width() - bw * 0.45, 0)
            g.setColorAt(0, QColor(F["dunkel"])); c = QColor(F["dunkel"]); c.setAlpha(0); g.setColorAt(1, c)
            p.fillRect(QRectF(r.width() - bw - 1, 0, bw * 0.56, r.height()), g)
        p.end()


class Kachel(QFrame):
    """Ein Schritt: Nummer + Symbol, Überschrift, Beschreibung, Ampel, Öffnen-Knopf. Ganz anklickbar."""

    def __init__(self, nr, seite, kopf, text, fenster):
        super().__init__()
        self.seite, self.fenster = seite, fenster
        self.setProperty("rolle", "kachel"); self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        v = QVBoxLayout(self); v.setContentsMargins(18, 18, 18, 16); v.setSpacing(8)
        oben = QHBoxLayout(); oben.setSpacing(10)
        n = QLabel(str(nr)); n.setFixedSize(34, 34); n.setAlignment(Qt.AlignCenter)
        n.setStyleSheet(f"background: {F['bambus']}; color: {F['auf_bambus']}; border-radius: 17px;"
                        " font-size: 17px; font-weight: 800;")
        oben.addWidget(n)
        oben.addStretch()
        s = QLabel(); s.setPixmap(symbol(SYMBOL_FUER.get(seite, seite), F["moos"]).pixmap(QSize(26, 26)))
        oben.addWidget(s)
        v.addLayout(oben); v.addSpacing(4)
        u = QLabel(kopf); u.setWordWrap(True)
        u.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {F['dunkel']};")
        v.addWidget(u)
        b = QLabel(text); b.setWordWrap(True); b.setStyleSheet(f"color: {F['text_leise']};")
        b.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        v.addWidget(b, 1)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setTextFormat(Qt.RichText)
        v.addWidget(self.status)
        knopf = QPushButton("Öffnen")
        knopf.clicked.connect(self._oeffnen)
        v.addWidget(knopf)

    def _oeffnen(self):
        self.fenster.gehe_zu(self.seite)

    def mouseReleaseEvent(self, ereignis):
        if ereignis.button() == Qt.LeftButton and self.rect().contains(ereignis.position().toPoint()):
            self._oeffnen()
        super().mouseReleaseEvent(ereignis)

    def ampel(self, farbe: str, text: str, tipp: str = ""):
        self.status.setText(f"<span style='color:{AMPEL[farbe]}; font-size:14px'>●</span>&nbsp; "
                            f"<span style='color:{F['text']}'>{text}</span>")
        self.status.setToolTip(tipp)


class Bildkarte(QFrame):
    """Karte mit Bild oben und kurzer Beschriftung; Klick öffnet eine Seite."""

    def __init__(self, ueberschrift, fenster, seite):
        super().__init__()
        self.fenster, self.seite = fenster, seite
        self.setProperty("rolle", "kachel"); self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        v = QVBoxLayout(self); v.setContentsMargins(12, 12, 12, 14); v.setSpacing(8)
        self.bild = QLabel(); self.bild.setMinimumHeight(190); self.bild.setAlignment(Qt.AlignCenter)
        self.bild.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed); self.bild.setFixedHeight(190)
        v.addWidget(self.bild)
        self.kopf = QLabel(ueberschrift)
        self.kopf.setStyleSheet(f"font-size: 15px; font-weight: 700; color: {F['dunkel']}; padding: 0 4px;")
        v.addWidget(self.kopf)
        self.unter = QLabel(); self.unter.setProperty("rolle", "hinweis"); self.unter.setWordWrap(True)
        self.unter.setStyleSheet("padding: 0 4px;")
        v.addWidget(self.unter)
        v.addStretch()
        self._quelle = QPixmap(); self._fokus = 0.5; self._einpassen = False

    def setze(self, pm: QPixmap, unter: str, fokus_y: float = 0.5, einpassen: bool = False):
        self._quelle, self._fokus, self._einpassen = pm, fokus_y, einpassen
        self.unter.setText(unter)
        self._malen()

    def _malen(self):
        w = max(100, self.bild.width())
        if self._einpassen and not self._quelle.isNull():
            pm = self._quelle.scaled(w * 2, 190 * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(2.0)
            self.bild.setPixmap(pm)
            return
        self.bild.setPixmap(_gefuellt(self._quelle, w, 190, 10, self._fokus))

    def resizeEvent(self, ereignis):
        super().resizeEvent(ereignis)
        self._malen()

    def mouseReleaseEvent(self, ereignis):
        if self.seite and ereignis.button() == Qt.LeftButton:
            self.fenster.gehe_zu(self.seite)
        super().mouseReleaseEvent(ereignis)


def _mosaik(dateien: list[Path], spalten: int = 8, zeilen: int = 3, kante: int = 120) -> QPixmap:
    """Kleine Coverbilder zu einem Raster zusammensetzen."""
    luecke = 6
    pm = QPixmap(spalten * kante + (spalten - 1) * luecke, zeilen * kante + (zeilen - 1) * luecke)
    pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    for i, d in enumerate(dateien[:spalten * zeilen]):
        b = QPixmap(str(d))
        if b.isNull():
            continue
        b = b.scaled(kante, kante, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        x = (i % spalten) * (kante + luecke); y = (i // spalten) * (kante + luecke)
        weg = QPainterPath(); weg.addRoundedRect(QRectF(x, y, kante, kante), 10, 10)
        p.save(); p.setClipPath(weg)
        p.drawPixmap(x, y, b, (b.width() - kante) // 2, (b.height() - kante) // 2, kante, kante); p.restore()
    p.end()
    return pm


class Seite(QWidget):
    TITEL = "Start"
    SYMBOL = "uebersicht"
    KURZ = "Willkommen und geführter Ablauf"

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        aussen = QVBoxLayout(self); aussen.setSpacing(0)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QScrollArea.NoFrame)
        inhalt = QWidget(); sa.setWidget(inhalt)
        v = QVBoxLayout(inhalt); v.setContentsMargins(0, 0, 6, 0); v.setSpacing(0)
        aussen.addWidget(sa, 1)

        self.kopfbild = Kopfbild()
        v.addWidget(self.kopfbild)
        v.addSpacing(18)

        self.hinweis = QFrame(); self.hinweis.setProperty("rolle", "karte_hinweis")
        hl = QHBoxLayout(self.hinweis); hl.setContentsMargins(18, 12, 14, 12)
        t = QLabel("<b>Es ist noch kein Projektordner gesetzt.</b><br>"
                   "Die Werkstatt braucht einen Ordner, in dem deine Musik, Kartenliste, Platine und Firmware liegen.")
        t.setWordWrap(True)
        b = QPushButton("Zu den Einstellungen"); b.setProperty("rolle", "haupt")
        b.clicked.connect(lambda: fenster.gehe_zu("einstellungen"))
        hl.addWidget(t, 1); hl.addWidget(b)
        v.addWidget(self.hinweis)
        self._hinweis_abstand = v.count(); v.addSpacing(18)

        ab = QLabel("In fünf Schritten zur fertigen Box")
        ab.setProperty("rolle", "untertitel")
        v.addWidget(ab); v.addSpacing(10)
        raster = QGridLayout(); raster.setSpacing(14)
        self.kacheln: list[tuple[Kachel, list, bool]] = []
        for i, (seite, kopf, text, tools, proj) in enumerate(SCHRITTE, 1):
            k = Kachel(i, seite, kopf, text, fenster)
            raster.addWidget(k, 0, i - 1)
            raster.setColumnStretch(i - 1, 1)
            self.kacheln.append((k, tools, proj))
        v.addLayout(raster)
        self.karten = self.kacheln  # alter Name

        v.addSpacing(26)
        self.projekt_titel = QLabel("Aus deinem Projekt"); self.projekt_titel.setProperty("rolle", "untertitel")
        v.addWidget(self.projekt_titel); v.addSpacing(10)
        reihe = QHBoxLayout(); reihe.setSpacing(14)
        self.k_platine = Bildkarte("Deine Platine", fenster, "platine")
        self.k_cover = Bildkarte("Deine Hörspiele und Lieder", fenster, "karten")
        self.k_box = Bildkarte("Deine Schriimobox", fenster, "anleitung")
        reihe.addWidget(self.k_platine, 2); reihe.addWidget(self.k_cover, 3); reihe.addWidget(self.k_box, 2)
        v.addLayout(reihe)
        v.addStretch()
        self._mosaik_fuer: str | None = None
        self.betreten()

    def betreten(self):
        e = config.aktuell()
        self.hinweis.setVisible(not e.projekt)
        if e.projekt:
            self.kopfbild.projekt.setText(f"<span style='color:{F['bambus_hell']}'>●</span>&nbsp; "
                                          f"Projektordner: {Path(e.projekt).name}")
        else:
            self.kopfbild.projekt.setText("<span style='color:#f0c15a'>●</span>&nbsp; Noch kein Projektordner gewählt")
        st = werkzeuge.status()
        for kachel, tools, proj in self.kacheln:
            fehlt = [t for t in tools if not st.get(t)]
            if proj and not e.projekt:
                kachel.ampel("gelb", "Projektordner fehlt",
                             "Unter „Einstellungen“ den Projektordner wählen.")
            elif fehlt:
                kachel.ampel("rot", ", ".join(fehlt) + " fehlt",
                             "\n".join(f"{t}: {werkzeuge.HINWEISE[t]}" for t in fehlt))
            else:
                kachel.ampel("gruen", "Bereit" if (tools or proj) else "Immer verfügbar")
        self._projektbilder(e)

    def _projektbilder(self, e):
        """Platinenbild und Cover aus dem Projektordner zeigen, sonst Fotos der Box."""
        render = None; cover: list[Path] = []
        if e.projekt:
            try:
                r = Path(e.pfad_platine) / "render" / "3d" / "bestueckt_schraeg.png"
                render = r if r.is_file() else None
                c = Path(e.pfad_cover)
                if c.is_dir():
                    cover = sorted(p for p in c.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))
            except Exception:
                pass
        if render:
            self.k_platine.setze(QPixmap(str(render)), "3D-Ansicht der bestückten Platine. Hier geht's zu Bauteilen und Anschlüssen.")
        else:
            self.k_platine.setze(_bild("hell.jpg"), "Die Box auf der Werkbank. Bauteile und Anschlüsse findest du unter „Platine“.", 0.4)
        if cover:
            schluessel = f"{len(cover)}:{cover[0]}"
            if schluessel != self._mosaik_fuer:
                schritt = max(1, len(cover) // 21)
                self.k_cover.setze(_mosaik(cover[::schritt], 7, 3), f"{len(cover)} Coverbilder für Karten und Aufkleber.",
                                   einpassen=True)
                self._mosaik_fuer = schluessel
        else:
            self.k_cover.setze(_bild("hell2.jpg"), "Sobald Cover im Projekt liegen, erscheinen sie hier.", 0.45)
            self._mosaik_fuer = None
        self.projekt_titel.setText("Aus deinem Projekt" if (render or cover) else "Deine Schriimobox")
        self.k_box.setze(_bild("nacht.jpg"), "Bedienung, Sonderkarten und Hilfe stehen in der Anleitung.", 0.35)
