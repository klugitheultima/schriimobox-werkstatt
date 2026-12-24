"""Seite „Karten & Aufkleber“: Karten verwalten, Aufkleber gestalten, drucken, Kartenliste."""
from __future__ import annotations
import copy
import json
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from html import escape as html_escape

from .. import config
from ..aufkleber import modell, zeichnen
from ..aufkleber.grafiken import BILDER, NAMEN
from ..aufkleber.modell import Karte, MODI, SPEZIAL
from ..stil import fehler, frage, titel

SHY = "­"
VOREINGESTELLTE_FARBEN = ["#c62828", "#c0392b", "#d6336c", "#c2562b", "#e07b39", "#d18b00",
                          "#2e8b57", "#1b7f5a", "#0c8599", "#1f6fb2", "#3d5a9e", "#2b3a67",
                          "#7048e8", "#7a5195", "#8a2b2b", "#444444"]
BILDTYPEN = "Bilder (*.jpg *.jpeg *.png *.webp *.bmp)"


def _titel_anzeigen(t: str) -> str:
    return t.replace(SHY, "~")


def _titel_speichern(t: str) -> str:
    return t.replace("~", SHY)


# ---------------------------------------------------------------- Cover-Galerie
class CoverWahl(QDialog):
    """Cover aus dem Cover-Ordner mit Vorschaubildern wählen."""

    def __init__(self, parent, ordner: Path, vorschlag: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Cover wählen")
        self.resize(900, 640)
        self.ordner = ordner
        self.gewaehlt = ""
        l = QVBoxLayout(self)
        oben = QHBoxLayout()
        self.suche = QLineEdit(vorschlag)
        self.suche.setPlaceholderText("Suchen, z. B. „11-“ für Ordner 11 oder ein Wort aus dem Titel")
        self.suche.textChanged.connect(self._filtern)
        oben.addWidget(QLabel("Suche:")); oben.addWidget(self.suche, 1)
        l.addLayout(oben)
        self.liste = QListWidget()
        self.liste.setViewMode(QListWidget.IconMode)
        self.liste.setIconSize(QSize(120, 120))
        self.liste.setGridSize(QSize(150, 175))
        self.liste.setResizeMode(QListWidget.Adjust)
        self.liste.setMovement(QListWidget.Static)
        self.liste.setWordWrap(True)
        self.liste.itemDoubleClicked.connect(lambda _i: self.accept())
        l.addWidget(self.liste, 1)
        knoepfe = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        knoepfe.accepted.connect(self.accept); knoepfe.rejected.connect(self.reject)
        l.addWidget(knoepfe)
        self._dateien = sorted(p for p in ordner.iterdir()
                               if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")) if ordner.is_dir() else []
        leer = QPixmap(120, 120); leer.fill(QColor("#eef6e2"))
        self._items = []
        for p in self._dateien:
            it = QListWidgetItem(QIcon(leer), p.stem)
            it.setData(Qt.UserRole, p.name); it.setToolTip(p.name)
            self.liste.addItem(it); self._items.append(it)
        self._naechstes = 0
        self._zeit = QTimer(self); self._zeit.timeout.connect(self._bilder_laden); self._zeit.start(0)
        self._filtern()

    def _bilder_laden(self):
        """Vorschaubilder nach und nach laden, damit das Fenster nicht hängt."""
        for _ in range(12):
            if self._naechstes >= len(self._items):
                self._zeit.stop(); return
            it = self._items[self._naechstes]; self._naechstes += 1
            r = QImageReader(str(self.ordner / it.data(Qt.UserRole)))
            g = r.size()
            if g.isValid():
                r.setScaledSize(g.scaled(120, 120, Qt.KeepAspectRatio))
            img = r.read()
            if not img.isNull():
                it.setIcon(QIcon(QPixmap.fromImage(img)))

    def _filtern(self):
        t = self.suche.text().strip().lower()
        erstes = None
        for it in self._items:
            ok = not t or t in it.data(Qt.UserRole).lower()
            it.setHidden(not ok)
            if ok and erstes is None:
                erstes = it
        if erstes is not None:
            self.liste.setCurrentItem(erstes)

    def accept(self):
        it = self.liste.currentItem()
        if it is not None and not it.isHidden():
            self.gewaehlt = it.data(Qt.UserRole)
        super().accept()


# ---------------------------------------------------------------- Seite
class Seite(QWidget):
    TITEL = "Karten & Aufkleber"
    SYMBOL = "karten"
    KURZ = "Karten verwalten, Aufkleber gestalten und drucken, Kartenliste zum Anlernen"

    SP_DRUCKEN, SP_ORDNER, SP_MODUS, SP_DATEI, SP_KARTE, SP_GEDRUCKT, SP_ANGELERNT = range(7)

    def __init__(self, fenster=None):
        super().__init__()
        self.fenster = fenster
        self.bestand = modell.Kartenbestand()
        self.datei: Path | None = None
        self.plan_pfad: Path | None = None
        self.cover_ordner: Path | None = None
        self.auswahl: set[str] = set()       # Karten-IDs, die gedruckt werden sollen
        self.aktuell: Karte | None = None
        self._laedt = False
        self._seite_nr = 0

        self._speicher_zeit = QTimer(self, singleShot=True, interval=400, timeout=self._speichern)
        self._vorschau_zeit = QTimer(self, singleShot=True, interval=120, timeout=self._vorschau_erneuern)

        haupt = QVBoxLayout(self)
        haupt.addWidget(titel("Karten & Aufkleber",
                              "Jede RFID-Karte bekommt einen Aufkleber. Hier legst du fest, was auf der Karte "
                              "steht und welcher Ordner/Modus angelernt wird, und druckst die Aufkleber auf "
                              "A4-Etikettenbögen."))
        self.hinweis = QLabel(); self.hinweis.setProperty("rolle", "hinweis"); self.hinweis.setWordWrap(True)
        hz = QHBoxLayout(); hz.addWidget(self.hinweis, 1)
        self.b_neu_anfangen = QPushButton("Neu anfangen (Kartendatei ersetzen) …")
        self.b_neu_anfangen.setProperty("rolle", "gefahr")
        self.b_neu_anfangen.clicked.connect(self._neu_anfangen); self.b_neu_anfangen.hide()
        hz.addWidget(self.b_neu_anfangen)
        haupt.addLayout(hz)

        self.gesperrt = False   # True: karten.json war unlesbar -> nichts überschreiben
        teiler = self.teiler = QSplitter(Qt.Horizontal)
        teiler.addWidget(self._baue_liste())
        self.reiter = QTabWidget()
        self.reiter.addTab(self._baue_bearbeiten(), "Karte bearbeiten")
        self.reiter.addTab(self._baue_bogen(), "Bogen && Drucken")
        self.reiter.currentChanged.connect(lambda _i: self._vorschau_zeit.start())
        teiler.addWidget(self.reiter)
        teiler.setStretchFactor(0, 5); teiler.setStretchFactor(1, 4)
        teiler.setSizes([560, 520])
        haupt.addWidget(teiler, 1)
        self.laden()

    # ------------------------------------------------------------ Aufbau
    def _baue_liste(self) -> QWidget:
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0)
        f = QHBoxLayout()
        self.filter_text = QLineEdit(); self.filter_text.setPlaceholderText("Suchen (Titel, Serie, Ordner) …")
        self.filter_text.textChanged.connect(self._tabelle_fuellen)
        self.filter_art = QComboBox()
        self.filter_art.addItems(["Alle Karten", "Noch nicht gedruckt", "Noch nicht angelernt", "Zum Drucken gewählt"])
        self.filter_art.currentIndexChanged.connect(self._tabelle_fuellen)
        f.addWidget(self.filter_text, 1); f.addWidget(self.filter_art)
        l.addLayout(f)

        self.tabelle = QTableWidget(0, 7)
        self.tabelle.setHorizontalHeaderLabels(["Drucken", "Ordner", "Modus", "Datei", "Karte", "Gedruckt", "Angelernt"])
        self.tabelle.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabelle.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tabelle.setContextMenuPolicy(Qt.ActionsContextMenu)
        self.tabelle.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabelle.verticalHeader().setVisible(False)
        kopf = self.tabelle.horizontalHeader()
        for s in range(7):
            kopf.setSectionResizeMode(s, QHeaderView.ResizeToContents)
        kopf.setSectionResizeMode(self.SP_KARTE, QHeaderView.Stretch)
        self.tabelle.itemSelectionChanged.connect(self._auswahl_geaendert)
        self.tabelle.itemChanged.connect(self._haken_geaendert)
        l.addWidget(self.tabelle, 1)

        km = QHBoxLayout()
        km.addWidget(QLabel("Ausgewählte Zeilen:"))
        for text, fn, tipp in [
            ("Als gedruckt markieren", lambda: self._markieren(gedruckt=True), "Aufkleber ist gedruckt"),
            ("Als angelernt markieren", lambda: self._markieren(angelernt=True), "Karte ist angelernt"),
            ("Markierung entfernen", lambda: self._markieren(gedruckt=False, angelernt=False),
             "Gedruckt und angelernt wieder wegnehmen"),
        ]:
            b = QPushButton(text); b.setToolTip(tipp + " (für alle markierten Zeilen; Strg/Umschalt = mehrere)")
            b.clicked.connect(fn); km.addWidget(b)
            a = QAction(text, self.tabelle); a.triggered.connect(fn); self.tabelle.addAction(a)
        km.addStretch()
        l.addLayout(km)

        k1 = QHBoxLayout()
        for text, fn, tipp in [
            ("Neue Karte", self._neu, "Eine leere Karte anlegen"),
            ("Kopieren", self._kopieren, "Die gewählte Karte doppeln, z. B. für die nächste Folge"),
            ("Löschen", self._loeschen, "Die gewählte Karte aus der Liste entfernen"),
            ("Aus plan.json ergänzen", self._ergaenzen,
             "Karten für neue Folgen/Alben aus dem Kartenplan hinzufügen (Vorhandenes bleibt)"),
        ]:
            b = QPushButton(text); b.setToolTip(tipp); b.clicked.connect(fn); k1.addWidget(b)
        k1.addStretch()
        l.addLayout(k1)
        k2 = QHBoxLayout()
        k2.addWidget(QLabel("Zum Drucken wählen:"))
        for text, fn in [("alle", lambda: self._waehlen(lambda k: True)),
                         ("keine", lambda: self._waehlen(lambda k: False)),
                         ("nur noch nicht gedruckte", lambda: self._waehlen(lambda k: not k.gedruckt))]:
            b = QPushButton(text); b.clicked.connect(fn); k2.addWidget(b)
        k2.addStretch()
        self.zaehler = QLabel(); k2.addWidget(self.zaehler)
        l.addLayout(k2)
        return w

    def _baue_bearbeiten(self) -> QWidget:
        innen = QWidget(); l = QVBoxLayout(innen)
        self.vorschau_karte = QLabel(); self.vorschau_karte.setAlignment(Qt.AlignCenter)
        self.vorschau_karte.setMinimumHeight(180)
        l.addWidget(self.vorschau_karte)

        form = QFormLayout()
        self.f_art = QComboBox(); self.f_art.addItems(["Musik/Hörspiel (Ordner)", "Spezialkarte (Admin-Menü)"])
        form.addRow("Art:", self.f_art)
        self.f_spezial = QComboBox()
        for k, (name, _w) in SPEZIAL.items():
            self.f_spezial.addItem(name, k)
        form.addRow("Spezialkarte:", self.f_spezial)

        self.f_ordner = QSpinBox(); self.f_ordner.setRange(1, 99)
        self.f_modus = QComboBox()
        for nr, name in MODI.items():
            self.f_modus.addItem(f"{nr} – {name}", nr)
        self.f_von = QSpinBox(); self.f_von.setRange(1, 255)
        self.f_bis = QSpinBox(); self.f_bis.setRange(1, 255)
        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Ordner")); zeile.addWidget(self.f_ordner)
        zeile.addWidget(QLabel("Datei von")); zeile.addWidget(self.f_von)
        self.l_bis = QLabel("bis"); zeile.addWidget(self.l_bis); zeile.addWidget(self.f_bis); zeile.addStretch()
        form.addRow("Modus:", self.f_modus)
        form.addRow("", zeile)

        self.f_oben = QLineEdit(); self.f_oben.setPlaceholderText("z. B. Serie: Die Mondbären")
        form.addRow("Oberzeile:", self.f_oben)
        self.f_titel = QLineEdit()
        self.f_titel.setToolTip("~ = mögliche Trennstelle für lange Wörter, z. B. Wetter~elefant")
        form.addRow("Titel:", self.f_titel)
        h = QLabel("Tipp: ~ im Titel = hier darf getrennt werden (z. B. Wetter~elefant). "
                   "Zu lange Titel werden sonst automatisch kleiner gedruckt.")
        h.setProperty("rolle", "hinweis"); h.setWordWrap(True)
        form.addRow("", h)
        self.f_zusatz = QLineEdit(); self.f_zusatz.setPlaceholderText("kleiner Text unter dem Titel (optional)")
        form.addRow("Zusatztext:", self.f_zusatz)

        # Farbe
        fw = QWidget(); fl = QGridLayout(fw); fl.setContentsMargins(0, 0, 0, 0); fl.setSpacing(3)
        self.f_farbe = QPushButton(); self.f_farbe.setFixedWidth(90)
        self.f_farbe.clicked.connect(self._farbe_waehlen)
        fl.addWidget(self.f_farbe, 0, 0, 2, 1)
        for i, c in enumerate(VOREINGESTELLTE_FARBEN):
            b = QPushButton(); b.setFixedSize(22, 22); b.setToolTip(c)
            b.setStyleSheet(f"background:{c}; border:1px solid #888; border-radius:3px;")
            b.clicked.connect(lambda _=False, c=c: self._farbe_setzen(c))
            fl.addWidget(b, i // 8, 1 + i % 8)
        form.addRow("Farbe:", fw)

        # Bild
        bw = QWidget(); bl = QHBoxLayout(bw); bl.setContentsMargins(0, 0, 0, 0)
        self.f_bild = QLabel(); self.f_bild.setFixedSize(64, 64); self.f_bild.setStyleSheet("border:1px solid #d7e3c6; border-radius:6px; background:#ffffff")
        self.f_bild.setAlignment(Qt.AlignCenter)
        bl.addWidget(self.f_bild)
        spalte = QVBoxLayout()
        self.f_bildname = QLabel(); self.f_bildname.setWordWrap(True); self.f_bildname.setProperty("rolle", "hinweis")
        spalte.addWidget(self.f_bildname)
        kn = QHBoxLayout()
        for text, fn in [("Cover wählen …", self._cover_galerie), ("Andere Datei …", self._cover_datei),
                         ("Kein Cover", self._cover_weg)]:
            b = QPushButton(text); b.clicked.connect(fn); kn.addWidget(b)
        kn.addStretch(); spalte.addLayout(kn)
        bl.addLayout(spalte, 1)
        form.addRow("Cover:", bw)
        self.f_symbol = QComboBox(); self.f_symbol.setIconSize(QSize(32, 32))
        self.f_symbol.addItem("(keine Grafik)", "")
        for k in BILDER:
            self.f_symbol.addItem(QIcon(QPixmap.fromImage(zeichnen.symbol_bild(k, 64))), NAMEN.get(k, k), k)
        form.addRow("Grafik ohne Cover:", self.f_symbol)

        self.f_hinweis = QLineEdit()
        form.addRow("Anlern-Hinweis:", self.f_hinweis)
        st = QHBoxLayout()
        self.f_gedruckt = QCheckBox("Aufkleber gedruckt"); self.f_angelernt = QCheckBox("Karte angelernt")
        st.addWidget(self.f_gedruckt); st.addWidget(self.f_angelernt); st.addStretch()
        form.addRow("Stand:", st)
        l.addLayout(form)
        l.addStretch()

        for w in (self.f_ordner, self.f_von, self.f_bis):
            w.valueChanged.connect(self._formular_geaendert)
        for w in (self.f_art, self.f_spezial, self.f_modus, self.f_symbol):
            w.currentIndexChanged.connect(self._formular_geaendert)
        for w in (self.f_oben, self.f_titel, self.f_zusatz, self.f_hinweis):
            w.textEdited.connect(self._formular_geaendert)
        for w in (self.f_gedruckt, self.f_angelernt):
            w.toggled.connect(self._formular_geaendert)

        self.formular = innen
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(innen)
        return sa

    def _baue_bogen(self) -> QWidget:
        innen = QWidget(); l = QVBoxLayout(innen)
        links = QVBoxLayout()

        links.addWidget(self._baue_widmung())

        g = QGroupBox("Etikettenbogen (Maße in mm)")
        form = QFormLayout(g)
        def zahl(lo, hi, schritt=0.5, dez=1):
            s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(schritt); s.setDecimals(dez)
            s.valueChanged.connect(self._layout_geaendert); return s
        def ganz(lo, hi):
            s = QSpinBox(); s.setRange(lo, hi); s.valueChanged.connect(self._layout_geaendert); return s
        self.l_breite, self.l_hoehe = zahl(20, 200), zahl(20, 280)
        self.l_spalten, self.l_zeilen = ganz(1, 6), ganz(1, 12)
        self.l_lx, self.l_ly = zahl(0, 30), zahl(0, 30)
        self.l_zentriert = QCheckBox("Raster mittig auf dem Blatt"); self.l_zentriert.toggled.connect(self._layout_geaendert)
        self.l_rl, self.l_ro = zahl(0, 100, 0.25, 2), zahl(0, 100, 0.25, 2)
        self.l_ecken = zahl(0, 10, 0.2)
        self.l_schnitt = QCheckBox("Schnittlinie (gestrichelt) um jeden Aufkleber")
        self.l_schnitt.toggled.connect(self._layout_geaendert)
        form.addRow("Aufkleber Breite × Höhe:", self._paar(self.l_breite, self.l_hoehe))
        form.addRow("Spalten × Zeilen:", self._paar(self.l_spalten, self.l_zeilen))
        form.addRow("Lücke waagerecht / senkrecht:", self._paar(self.l_lx, self.l_ly))
        form.addRow("", self.l_zentriert)
        form.addRow("Rand links / oben:", self._paar(self.l_rl, self.l_ro))
        form.addRow("Eckenradius:", self.l_ecken)
        form.addRow("", self.l_schnitt)
        b = QPushButton("Standard (A4, 2 × 5, 85 × 53,5 mm)"); b.clicked.connect(self._layout_standard)
        form.addRow("", b)
        links.addWidget(g)

        g2 = QGroupBox("Drucken")
        f2 = QFormLayout(g2)
        self.start = QSpinBox(); self.start.setRange(1, 10); self.start.valueChanged.connect(lambda _v: self._vorschau_zeit.start())
        self.start.setToolTip("Bei einem schon angebrochenen Bogen: Nummer des ersten freien Aufklebers "
                              "(von links nach rechts, von oben nach unten gezählt)")
        f2.addRow("Erster freier Platz auf dem Bogen:", self.start)
        self.druck_info = QLabel(); self.druck_info.setWordWrap(True)
        f2.addRow(self.druck_info)
        for text, fn, rolle in [("Aufkleber als PDF speichern …", self._pdf_speichern, "haupt"),
                                ("Aufkleber drucken …", self._drucken, ""),
                                ("Kartenliste als PDF …", self._liste_pdf, "")]:
            b = QPushButton(text); b.clicked.connect(fn)
            if rolle:
                b.setProperty("rolle", rolle)
            f2.addRow(b)
        h = QLabel("Wichtig beim Drucken: <b>„Tatsächliche Größe“ / 100 %</b> wählen, nicht „An Seite anpassen“ – "
                   "sonst passen die Aufkleber nicht auf den Bogen. Erst einen Probedruck auf normalem Papier "
                   "machen und gegen den Etikettenbogen halten.")
        h.setWordWrap(True); h.setProperty("rolle", "hinweis")
        f2.addRow(h)
        links.addWidget(g2)
        links.addStretch()

        rechts = QVBoxLayout()
        nav = QHBoxLayout()
        nav.addWidget(QLabel("<b>Vorschau</b> (gepunktet = freier Platz)"))
        self.b_zurueck = QPushButton("◀"); self.b_vor = QPushButton("▶")
        self.b_zurueck.clicked.connect(lambda: self._blaettern(-1)); self.b_vor.clicked.connect(lambda: self._blaettern(1))
        self.seiten_info = QLabel(); self.seiten_info.setAlignment(Qt.AlignCenter)
        nav.addWidget(self.b_zurueck); nav.addWidget(self.seiten_info, 1); nav.addWidget(self.b_vor)
        rechts.addLayout(nav)
        self.vorschau_seite = QLabel(); self.vorschau_seite.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.vorschau_seite.setStyleSheet("background:#dfe8d2; border-radius:10px; padding:8px;")
        rechts.addWidget(self.vorschau_seite)

        l.addLayout(rechts); l.addLayout(links)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(innen)
        return sa

    def _baue_widmung(self) -> QWidget:
        g = QGroupBox("Widmung unten auf jedem Aufkleber")
        f = QFormLayout(g)
        self.w_name = QLineEdit(); self.w_name.setPlaceholderText("Name des Kindes, z. B. Mia")
        self.w_box = QLineEdit(); self.w_box.setPlaceholderText("Schriimobox")
        self.w_box.setToolTip("Normalerweise „Schriimobox“ stehen lassen")
        self.w_vorlage = QComboBox()
        for schl, anzeige in config.WIDMUNG_VORLAGEN.items():
            self.w_vorlage.addItem(anzeige, schl)
        self.w_eigen = QLineEdit(); self.w_eigen.setPlaceholderText("eigener Text, z. B. Für unsere Schriimobox")
        self.w_ergebnis = QLabel(); self.w_ergebnis.setWordWrap(True)
        f.addRow("Für wen ist die Box?", self.w_name)
        f.addRow("Name der Box:", self.w_box)
        f.addRow("Form:", self.w_vorlage)
        self.w_eigen_zeile = QLabel("Eigener Text:")
        f.addRow(self.w_eigen_zeile, self.w_eigen)
        f.addRow("Ergibt:", self.w_ergebnis)
        self.w_name.textEdited.connect(self._widmung_name_getippt)
        self.w_box.textEdited.connect(self._widmung_geaendert)
        self.w_eigen.textEdited.connect(self._widmung_geaendert)
        self.w_vorlage.currentIndexChanged.connect(self._widmung_geaendert)
        self._widmung_zeit = QTimer(self, singleShot=True, interval=600, timeout=self._widmung_speichern)
        return g

    def _widmung_ins_formular(self):
        e = config.aktuell()
        self._laedt = True
        self.w_name.setText(e.widmung_name); self.w_box.setText(e.widmung_box)
        i = self.w_vorlage.findData(e.widmung_vorlage); self.w_vorlage.setCurrentIndex(max(0, i))
        self.w_eigen.setText(e.widmung_eigen)
        self._laedt = False
        self._widmung_anzeigen()

    def _widmung_anzeigen(self):
        eigen = self.w_vorlage.currentData() == "eigen"
        self.w_eigen.setVisible(eigen); self.w_eigen_zeile.setVisible(eigen)
        for w in (self.w_name, self.w_box):
            w.setEnabled(self.w_vorlage.currentData() not in ("eigen", "keine"))
        # Auswahl mit Beispiel statt Platzhaltern zeigen, z. B. „Für Mias Schriimobox“
        name = self.w_name.text().strip() or "Name"
        box = self.w_box.text().strip() or "Schriimobox"
        for i in range(self.w_vorlage.count()):
            schl = self.w_vorlage.itemData(i)
            if "{box}" in schl:
                text = schl.replace("{name}", name).replace("{box}", box)
                self.w_vorlage.setItemText(i, text + (" (ohne Namen)" if "{name}" not in schl else ""))
        t = config.aktuell().widmung
        self.w_ergebnis.setText(f"<b>„{html_escape(t)}“</b>" if t else "<i>(keine Widmung auf den Aufklebern)</i>")

    def _widmung_name_getippt(self, *_):
        # Name eingetippt, aber noch „Keine Widmung“/„Meine …“ gewählt -> gleich eine Namens-Form nehmen
        if self.w_name.text().strip() and self.w_vorlage.currentData() in ("keine", "Meine {box}"):
            self._laedt = True; self.w_vorlage.setCurrentIndex(0); self._laedt = False
        self._widmung_geaendert()

    def _widmung_geaendert(self, *_):
        if self._laedt:
            return
        config.widmung_setzen(config.aktuell(), self.w_name.text(), self.w_box.text() or "Schriimobox",
                              self.w_vorlage.currentData(), self.w_eigen.text())
        self._widmung_anzeigen()
        self._widmung_zeit.start()
        self._vorschau_zeit.start()

    def _widmung_speichern(self):
        try:
            config.speichern(config.aktuell())
        except OSError as ex:
            self._status(f"Einstellungen konnten nicht gespeichert werden: {ex}")

    @staticmethod
    def _paar(a, b) -> QWidget:
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(a); h.addWidget(QLabel("×" if isinstance(a, QSpinBox) else "/")); h.addWidget(b); h.addStretch()
        return w

    # ------------------------------------------------------------ Laden/Speichern
    def betreten(self):
        e = config.aktuell()
        if e.pfad_kartenplan != self.plan_pfad or e.pfad_cover != self.cover_ordner:
            self.laden()
        else:
            self._widmung_ins_formular()
            self._vorschau_zeit.start()

    def laden(self, vorhandene_fertig: bool | None = None):
        """Karten laden. Gibt es noch keine karten.json, werden Vorschläge aus plan.json erzeugt.
        vorhandene_fertig: Gibt es diese Karten schon (gedruckt + angelernt)? None = nachfragen
        (ohne Bildschirm, z. B. in Tests: ja, weil „auf_karte“ im Plan „Karte existiert“ bedeutet)."""
        self.speichern_jetzt()          # Ausstehendes noch in die bisherige Datei
        e = config.aktuell()
        self.plan_pfad, self.cover_ordner = e.pfad_kartenplan, e.pfad_cover
        self.datei = modell.kartendatei(self.plan_pfad)
        self._sperren(False)
        if not self.datei:
            self.bestand = modell.Kartenbestand()
            self.hinweis.setText("Noch kein Projektordner eingestellt. Bitte zuerst unter „Einstellungen“ "
                                 "den Projektordner wählen.")
        else:
            try:
                self.bestand, neu = modell.bestand_fuer_plan(self.plan_pfad, self.cover_ordner)
            except modell.KartendateiKaputt as ex:
                self.bestand = modell.Kartenbestand()
                self._sperren(True)
                sich = (f"Eine Kopie wurde gesichert als „{ex.sicherung.name}“." if ex.sicherung
                        else "Achtung: Es konnte keine Sicherungskopie angelegt werden.")
                self.hinweis.setText(
                    f"<b style='color:#c62828'>Die Kartendatei {ex.pfad} ist beschädigt und konnte nicht gelesen "
                    f"werden</b> ({ex.grund}). {sich} Die Datei wird NICHT verändert. Entweder die Datei reparieren "
                    "und die Seite neu öffnen, oder „Neu anfangen“ wählen (Karten werden dann neu aus dem "
                    "Kartenplan vorgeschlagen, Häkchen „gedruckt/angelernt“ sind weg).")
            except (OSError, ValueError) as ex:   # plan.json unlesbar
                self.bestand = modell.Kartenbestand()
                self.hinweis.setText(f"Kartenplan konnte nicht gelesen werden: {ex}")
            else:
                if neu and self.bestand.karten:
                    if vorhandene_fertig is None:
                        vorhandene_fertig = self._frage_vorhanden(len(self.bestand.karten))
                    for k in self.bestand.karten:
                        k.gedruckt = k.angelernt = bool(vorhandene_fertig)
                    self._speichern()
                    self.hinweis.setText(f"{len(self.bestand.karten)} Karten aus dem Kartenplan vorgeschlagen und "
                                         f"gespeichert in {self.datei}.")
                elif neu:
                    self.hinweis.setText(f"Kein Kartenplan gefunden ({self.plan_pfad}). Lege Karten mit "
                                         "„Neue Karte“ an.")
                else:
                    self.hinweis.setText(f"Karten: {self.datei}")
        self.auswahl = {k.id for k in self.bestand.karten if not k.gedruckt}
        self._layout_ins_formular()
        self._tabelle_fuellen()
        if self.tabelle.rowCount():
            self.tabelle.selectRow(0)
        else:
            self._karte_ins_formular(None)
        self._vorschau_zeit.start()

    def _frage_vorhanden(self, n: int) -> bool:
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.platformName() in ("offscreen", "minimal"):
            return True
        return frage(self, "Karten schon vorhanden?",
                     f"Aus dem Kartenplan wurden {n} Karten übernommen.\n\n"
                     "Gibt es diese Karten schon (Aufkleber gedruckt und Karte angelernt)?\n\n"
                     "Ja = alle als fertig markieren\nNein = alle als noch zu machen markieren")

    def _markierte_karten(self) -> list[Karte]:
        zeilen = sorted({i.row() for i in self.tabelle.selectionModel().selectedRows()})
        return [k for k in (self._karte_in_zeile(r) for r in zeilen) if k is not None]

    def _markieren(self, gedruckt: bool | None = None, angelernt: bool | None = None):
        karten = self._markierte_karten()
        if not karten:
            fehler(self, "Bitte zuerst eine oder mehrere Zeilen in der Tabelle anklicken "
                         "(mit Strg oder Umschalt mehrere)."); return
        for k in karten:
            if gedruckt is not None:
                k.gedruckt = gedruckt
            if angelernt is not None:
                k.angelernt = angelernt
            self._zeile_erneuern(k)
        if self.aktuell in karten:
            self._karte_ins_formular(self.aktuell)
        self._geaendert()
        self._status(f"{len(karten)} Karten geändert.")

    def _sperren(self, an: bool):
        self.gesperrt = an
        self.b_neu_anfangen.setVisible(an)
        self.teiler.setEnabled(not an)

    def _neu_anfangen(self):
        if not frage(self, "Neu anfangen", "Die beschädigte Kartendatei durch neue Vorschläge aus dem Kartenplan "
                                           "ersetzen?\n(Die Sicherungskopie bleibt erhalten.)"):
            return
        plan = []
        try:
            if self.plan_pfad and Path(self.plan_pfad).is_file():
                plan = json.loads(Path(self.plan_pfad).read_text(encoding="utf-8"))
        except (OSError, ValueError) as ex:
            fehler(self, f"Kartenplan konnte nicht gelesen werden:\n{ex}")
        karten = modell.vorschlaege(plan, self.cover_ordner)
        fertig = self._frage_vorhanden(len(karten))
        for k in karten:
            k.gedruckt = k.angelernt = fertig
        self.bestand = modell.Kartenbestand(karten)
        self._sperren(False)
        self._speichern()
        self.hinweis.setText(f"{len(self.bestand.karten)} Karten neu vorgeschlagen und gespeichert in {self.datei}.")
        self.auswahl = {k.id for k in self.bestand.karten}
        self._layout_ins_formular(); self._tabelle_fuellen()
        if self.tabelle.rowCount():
            self.tabelle.selectRow(0)

    def speichern_jetzt(self):
        """Ausstehende Änderungen sofort schreiben (beim Wegklicken und Programmende)."""
        if self._widmung_zeit.isActive():
            self._widmung_zeit.stop()
            self._widmung_speichern()
        if self._speicher_zeit.isActive():
            self._speicher_zeit.stop()
            self._speichern()

    def verlassen(self):
        self.speichern_jetzt()

    def _speichern(self):
        if not self.datei or self.gesperrt:
            return
        try:
            modell.speichern(self.datei, self.bestand)
        except OSError as ex:
            self._status(f"Speichern fehlgeschlagen: {ex}")

    def _geaendert(self):
        self._speicher_zeit.start()
        self._vorschau_zeit.start()

    def _status(self, text):
        if self.fenster is not None and hasattr(self.fenster, "status"):
            self.fenster.status(text)

    # ------------------------------------------------------------ Tabelle
    def _passt_filter(self, k: Karte) -> bool:
        a = self.filter_art.currentIndex()
        if (a == 1 and k.gedruckt) or (a == 2 and k.angelernt) or (a == 3 and k.id not in self.auswahl):
            return False
        t = self.filter_text.text().strip().lower()
        if not t:
            return True
        heu = f"{k.oberzeile} {k.titel} {k.zusatz} ordner {k.ordner} {k.ordner:02d}".lower().replace(SHY, "")
        return all(w in heu for w in t.split())

    def _tabelle_fuellen(self):
        gewaehlt = self.aktuell.id if self.aktuell else None
        self._laedt = True
        self.tabelle.setRowCount(0)
        for k in self.bestand.karten:
            if not self._passt_filter(k):
                continue
            r = self.tabelle.rowCount(); self.tabelle.insertRow(r)
            self._zeile_setzen(r, k)
        self._laedt = False
        self._zaehler()
        if gewaehlt:
            for r in range(self.tabelle.rowCount()):
                if self.tabelle.item(r, 0).data(Qt.UserRole) == gewaehlt:
                    self.tabelle.selectRow(r); break

    def _zeile_setzen(self, r: int, k: Karte):
        def haken(an):
            it = QTableWidgetItem(); it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            it.setCheckState(Qt.Checked if an else Qt.Unchecked); return it
        def text(t, rechts=False):
            it = QTableWidgetItem(t)
            if rechts:
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            return it
        alt = self._laedt; self._laedt = True
        d = haken(k.id in self.auswahl); d.setData(Qt.UserRole, k.id)
        self.tabelle.setItem(r, self.SP_DRUCKEN, d)
        self.tabelle.setItem(r, self.SP_ORDNER, text("" if k.spezial else f"{k.ordner:02d}", True))
        self.tabelle.setItem(r, self.SP_MODUS, text(k.modus_name if k.spezial else f"{k.modus} {k.modus_name}"))
        self.tabelle.setItem(r, self.SP_DATEI, text(k.dateien_text(), True))
        kt = text(k.anzeige()); kt.setForeground(QColor(k.farbe))
        self.tabelle.setItem(r, self.SP_KARTE, kt)
        self.tabelle.setItem(r, self.SP_GEDRUCKT, haken(k.gedruckt))
        self.tabelle.setItem(r, self.SP_ANGELERNT, haken(k.angelernt))
        self._laedt = alt

    def _karte_in_zeile(self, r: int) -> Karte | None:
        it = self.tabelle.item(r, 0)
        if it is None:
            return None
        kid = it.data(Qt.UserRole)
        return next((k for k in self.bestand.karten if k.id == kid), None)

    def _haken_geaendert(self, it: QTableWidgetItem):
        if self._laedt:
            return
        k = self._karte_in_zeile(it.row())
        if k is None:
            return
        an = it.checkState() == Qt.Checked
        if it.column() == self.SP_DRUCKEN:
            (self.auswahl.add if an else self.auswahl.discard)(k.id)
            self._zaehler(); self._vorschau_zeit.start(); return
        if it.column() == self.SP_GEDRUCKT:
            k.gedruckt = an
        elif it.column() == self.SP_ANGELERNT:
            k.angelernt = an
        else:
            return
        if k is self.aktuell:
            self._karte_ins_formular(k)
        self._geaendert()

    def _zaehler(self):
        n = len(self._druckliste())
        self.zaehler.setText(f"{n} von {len(self.bestand.karten)} zum Drucken gewählt")
        self._druck_info()

    def _waehlen(self, bedingung):
        self.auswahl = {k.id for k in self.bestand.karten if bedingung(k)}
        self._tabelle_fuellen(); self._vorschau_zeit.start()

    def _auswahl_geaendert(self):
        r = self.tabelle.currentRow()
        zeilen = self.tabelle.selectionModel().selectedRows()
        if zeilen and r not in {z.row() for z in zeilen}:
            r = zeilen[0].row()
        k = self._karte_in_zeile(r) if zeilen else None
        if k is not None:
            self._karte_ins_formular(k)

    def _zeile_erneuern(self, k: Karte):
        for r in range(self.tabelle.rowCount()):
            if self.tabelle.item(r, 0).data(Qt.UserRole) == k.id:
                self._zeile_setzen(r, k); return

    # ------------------------------------------------------------ Karten-Knöpfe
    def _hinzufuegen(self, k: Karte):
        if not self.datei:
            fehler(self, "Bitte zuerst unter „Einstellungen“ den Projektordner wählen."); return
        k.id = self.bestand.neue_id()
        i = self.bestand.karten.index(self.aktuell) + 1 if self.aktuell in self.bestand.karten else len(self.bestand.karten)
        self.bestand.karten.insert(i, k)
        self.auswahl.add(k.id)
        self.aktuell = k
        self.filter_text.clear(); self.filter_art.setCurrentIndex(0)
        self._tabelle_fuellen(); self._geaendert()
        self.reiter.setCurrentIndex(0); self.f_titel.setFocus()

    def _neu(self):
        a = self.aktuell
        self._hinzufuegen(Karte(ordner=a.ordner if a and a.ordner else 1, modus=4, oberzeile=a.oberzeile if a else "",
                                farbe=a.farbe if a else "#1f6fb2", titel="Neue Karte"))

    def _kopieren(self):
        if not self.aktuell:
            return
        k = copy.deepcopy(self.aktuell); k.gedruckt = k.angelernt = False
        self._hinzufuegen(k)

    def _loeschen(self):
        k = self.aktuell
        if not k or not frage(self, "Karte löschen", f"Karte „{k.anzeige()}“ wirklich aus der Liste löschen?"):
            return
        self.bestand.karten.remove(k); self.auswahl.discard(k.id); self.aktuell = None
        self._tabelle_fuellen(); self._geaendert()
        if self.tabelle.rowCount():
            self.tabelle.selectRow(0)
        else:
            self._karte_ins_formular(None)

    def _ergaenzen(self):
        if not self.plan_pfad or not Path(self.plan_pfad).is_file():
            fehler(self, f"Kein Kartenplan gefunden:\n{self.plan_pfad}"); return
        try:
            plan = json.loads(Path(self.plan_pfad).read_text(encoding="utf-8"))
        except (OSError, ValueError) as ex:
            fehler(self, f"Kartenplan konnte nicht gelesen werden:\n{ex}"); return
        neu = modell.fehlende_vorschlaege(self.bestand, plan, self.cover_ordner)
        self.auswahl |= {k.id for k in neu}
        self._tabelle_fuellen(); self._geaendert()
        self._status(f"{len(neu)} neue Karten aus dem Kartenplan ergänzt." if neu else "Keine neuen Karten im Kartenplan.")

    # ------------------------------------------------------------ Formular
    def _karte_ins_formular(self, k: Karte | None):
        self.aktuell = k
        self.formular.setEnabled(k is not None)
        if k is None:
            self.vorschau_karte.clear(); return
        self._laedt = True
        self.f_art.setCurrentIndex(1 if k.spezial else 0)
        i = self.f_spezial.findData(k.spezial); self.f_spezial.setCurrentIndex(max(0, i))
        self.f_ordner.setValue(max(1, k.ordner))
        i = self.f_modus.findData(k.modus)
        if i < 0 and k.modus:
            self.f_modus.addItem(f"{k.modus} – Modus {k.modus}", k.modus); i = self.f_modus.count() - 1
        self.f_modus.setCurrentIndex(max(0, i))
        self.f_von.setValue(k.von); self.f_bis.setValue(k.bis)
        self.f_oben.setText(k.oberzeile); self.f_titel.setText(_titel_anzeigen(k.titel))
        self.f_zusatz.setText(k.zusatz); self.f_hinweis.setText(k.hinweis)
        i = self.f_symbol.findData(k.symbol); self.f_symbol.setCurrentIndex(max(0, i))
        self.f_gedruckt.setChecked(k.gedruckt); self.f_angelernt.setChecked(k.angelernt)
        self._laedt = False
        self._formular_anpassen()
        self._vorschau_zeit.start()

    def _formular_anpassen(self):
        """Felder ein-/ausblenden je nach Art und Modus, Farbe/Bild anzeigen."""
        k = self.aktuell
        if k is None:
            return
        spezial = self.f_art.currentIndex() == 1
        self.f_spezial.setEnabled(spezial)
        for w in (self.f_ordner, self.f_modus):
            w.setEnabled(not spezial)
        m = self.f_modus.currentData()
        self.f_von.setEnabled(not spezial and m in modell.MODI_EINE_DATEI | modell.MODI_VON_BIS)
        vb = not spezial and m in modell.MODI_VON_BIS
        self.f_bis.setEnabled(vb); self.l_bis.setEnabled(vb)
        self.f_hinweis.setPlaceholderText("automatisch: " + Karte(**{**k.__dict__, "hinweis": ""}).anlern_hinweis())
        self.f_farbe.setText(k.farbe)
        hell = QColor(k.farbe).lightness() > 140
        self.f_farbe.setStyleSheet(f"background:{k.farbe}; color:{'#000' if hell else '#fff'}; padding:4px;")
        cp = zeichnen.cover_pfad(k, self.cover_ordner)
        if cp:
            img = zeichnen.bild(cp, 200)
            self.f_bild.setPixmap(QPixmap.fromImage(img).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.f_bildname.setText(Path(k.cover).name)
        elif k.cover:
            self.f_bild.setText("?"); self.f_bildname.setText(f"Bild nicht gefunden: {k.cover}")
        else:
            self.f_bild.clear(); self.f_bildname.setText("kein Cover – es wird die Grafik gezeigt")

    def _formular_geaendert(self, *_):
        if self._laedt or self.aktuell is None:
            return
        k = self.aktuell
        spezial = self.f_art.currentIndex() == 1
        k.spezial = self.f_spezial.currentData() if spezial else ""
        if spezial:
            k.ordner, k.modus = 0, 0
        else:
            k.ordner = self.f_ordner.value()
            k.modus = self.f_modus.currentData() or 4
        k.von = self.f_von.value()
        if self.f_bis.value() < k.von:
            self._laedt = True; self.f_bis.setValue(k.von); self._laedt = False
        k.bis = self.f_bis.value() if k.modus in modell.MODI_VON_BIS else k.von
        k.oberzeile = self.f_oben.text()
        k.titel = _titel_speichern(self.f_titel.text())
        k.zusatz = self.f_zusatz.text()
        k.hinweis = self.f_hinweis.text().strip()
        k.symbol = self.f_symbol.currentData() or ""
        k.gedruckt = self.f_gedruckt.isChecked(); k.angelernt = self.f_angelernt.isChecked()
        self._formular_anpassen()
        self._zeile_erneuern(k)
        self._geaendert()

    def _farbe_setzen(self, c: str):
        if self.aktuell is None:
            return
        self.aktuell.farbe = c
        self._formular_anpassen(); self._zeile_erneuern(self.aktuell); self._geaendert()

    def _farbe_waehlen(self):
        if self.aktuell is None:
            return
        c = QColorDialog.getColor(QColor(self.aktuell.farbe), self, "Farbe wählen")
        if c.isValid():
            self._farbe_setzen(c.name())

    def _cover_setzen(self, wert: str):
        if self.aktuell is None:
            return
        self.aktuell.cover = wert
        self._formular_anpassen(); self._geaendert()

    def _cover_galerie(self):
        if self.aktuell is None:
            return
        if not self.cover_ordner or not Path(self.cover_ordner).is_dir():
            fehler(self, f"Cover-Ordner nicht gefunden:\n{self.cover_ordner}\n\nNimm „Andere Datei …“.")
            return
        k = self.aktuell
        vorschlag = "" if k.spezial else f"{k.ordner:02d}-"
        d = CoverWahl(self, Path(self.cover_ordner), vorschlag)
        if d.exec() and d.gewaehlt:
            self._cover_setzen(d.gewaehlt)

    def _cover_datei(self):
        if self.aktuell is None:
            return
        start = str(self.cover_ordner) if self.cover_ordner else str(Path.home())
        pfad, _ = QFileDialog.getOpenFileName(self, "Bild wählen", start, BILDTYPEN)
        if pfad:
            p = Path(pfad)
            if self.cover_ordner and p.parent == Path(self.cover_ordner):
                self._cover_setzen(p.name)
            else:
                self._cover_setzen(str(p))

    def _cover_weg(self):
        self._cover_setzen("")

    # ------------------------------------------------------------ Layout
    def _layout_ins_formular(self):
        L = self.bestand.layout
        self._laedt = True
        self.l_breite.setValue(L.breite); self.l_hoehe.setValue(L.hoehe)
        self.l_spalten.setValue(L.spalten); self.l_zeilen.setValue(L.zeilen)
        self.l_lx.setValue(L.luecke_x); self.l_ly.setValue(L.luecke_y)
        self.l_zentriert.setChecked(L.zentriert)
        self.l_rl.setValue(L.rand_links); self.l_ro.setValue(L.rand_oben)
        self.l_ecken.setValue(L.ecken); self.l_schnitt.setChecked(L.schnittlinie)
        L.widmung_zeigen = True   # an/aus jetzt über „Keine Widmung“ in der Widmungs-Form
        self._laedt = False
        self.l_rl.setEnabled(not L.zentriert); self.l_ro.setEnabled(not L.zentriert)
        self.start.setMaximum(L.pro_seite)
        self._widmung_ins_formular()

    def _layout_geaendert(self, *_):
        if self._laedt:
            return
        L = self.bestand.layout
        L.breite, L.hoehe = self.l_breite.value(), self.l_hoehe.value()
        L.spalten, L.zeilen = self.l_spalten.value(), self.l_zeilen.value()
        L.luecke_x, L.luecke_y = self.l_lx.value(), self.l_ly.value()
        L.zentriert = self.l_zentriert.isChecked()
        if L.zentriert:   # aktuelle Mitte als Startwert für eigene Ränder anzeigen
            x0, y0 = L.ursprung()
            self._laedt = True; self.l_rl.setValue(x0); self.l_ro.setValue(y0); self._laedt = False
        L.rand_links, L.rand_oben = self.l_rl.value(), self.l_ro.value()
        L.ecken = self.l_ecken.value()
        L.schnittlinie = self.l_schnitt.isChecked()
        self.l_rl.setEnabled(not L.zentriert); self.l_ro.setEnabled(not L.zentriert)
        self.start.setMaximum(L.pro_seite)
        self._geaendert(); self._druck_info()

    def _layout_standard(self):
        self.bestand.layout = modell.Layout()
        self._layout_ins_formular(); self._geaendert()

    # ------------------------------------------------------------ Vorschau
    def _druckliste(self) -> list[Karte]:
        return [k for k in self.bestand.karten if k.id in self.auswahl]

    def _seiten(self):
        return zeichnen.verteilen(self._druckliste(), self.bestand.layout, self.start.value())

    def _druck_info(self):
        L = self.bestand.layout
        n = len(self._druckliste()); s = len(self._seiten())
        x0, y0 = L.ursprung()
        warn = ""
        gb = x0 + L.spalten * L.breite + (L.spalten - 1) * L.luecke_x
        gh = y0 + L.zeilen * L.hoehe + (L.zeilen - 1) * L.luecke_y
        if x0 < 0 or y0 < 0 or gb > zeichnen.A4_B + 0.01 or gh > zeichnen.A4_H + 0.01:
            warn = "<br><b style='color:#c62828'>Achtung: Die Aufkleber passen so nicht auf ein A4-Blatt.</b>"
        self.druck_info.setText(f"{n} Aufkleber auf {s} Blatt ({L.pro_seite} pro Blatt). "
                                f"Ränder: links {x0:.1f} mm, oben {y0:.1f} mm.{warn}")

    def _blaettern(self, d):
        self._seite_nr += d; self._vorschau_erneuern()

    def _vorschau_erneuern(self):
        widmung = config.aktuell().widmung
        L = self.bestand.layout
        if self.reiter.currentIndex() == 0:
            if self.aktuell is not None:
                # so groß wie möglich, aber nie breiter als der Platz (sonst verdrängt es das Formular)
                platz = self.reiter.width() - 60
                dpi = max(60.0, min(160.0, platz / (L.breite + 1) * 25.4))
                img = zeichnen.vorschau_aufkleber(self.aktuell, L, widmung, self.cover_ordner, dpi=dpi)
                self.vorschau_karte.setPixmap(QPixmap.fromImage(img))
            return
        seiten = self._seiten() or [[]]
        self._seite_nr = max(0, min(self._seite_nr, len(seiten) - 1))
        self.seiten_info.setText(f"Blatt {self._seite_nr + 1} von {len(seiten)}")
        self.b_zurueck.setEnabled(self._seite_nr > 0); self.b_vor.setEnabled(self._seite_nr < len(seiten) - 1)
        breite = max(240, min(620, self.reiter.width() - 70))
        dpi = breite / zeichnen.A4_B * 25.4
        img = zeichnen.vorschau_seite(seiten[self._seite_nr], L, widmung, self.cover_ordner, dpi=dpi)
        self.vorschau_seite.setPixmap(QPixmap.fromImage(img))
        self.vorschau_seite.setMinimumHeight(img.height() + 16)
        self._druck_info()

    # ------------------------------------------------------------ Ausgabe
    def _ziel_ordner(self) -> str:
        return str(self.plan_pfad.parent.parent) if self.plan_pfad else str(Path.home())

    def _als_gedruckt_markieren(self, karten):
        if karten and frage(self, "Gedruckt?", f"{len(karten)} Aufkleber als „gedruckt“ markieren?\n"
                                                "(Dann werden sie bei „nur noch nicht gedruckte“ nicht mehr gewählt.)"):
            for k in karten:
                k.gedruckt = True
            self._tabelle_fuellen(); self._geaendert()
            if self.aktuell:
                self._karte_ins_formular(self.aktuell)

    def _pdf_speichern(self):
        karten = self._druckliste()
        if not karten:
            fehler(self, "Es ist keine Karte zum Drucken gewählt (Häkchen in der Spalte „Drucken“)."); return
        pfad, _ = QFileDialog.getSaveFileName(self, "Aufkleber als PDF speichern",
                                              str(Path(self._ziel_ordner()) / "Kartenaufkleber.pdf"), "PDF (*.pdf)")
        if not pfad:
            return
        if not pfad.lower().endswith(".pdf"):
            pfad += ".pdf"
        n = zeichnen.pdf_aufkleber(Path(pfad), karten, self.bestand.layout, config.aktuell().widmung,
                                   self.cover_ordner, self.start.value())
        self._status(f"PDF gespeichert: {pfad} ({n} Seiten)")
        self._als_gedruckt_markieren(karten)

    def _drucken(self):
        karten = self._druckliste()
        if not karten:
            fehler(self, "Es ist keine Karte zum Drucken gewählt (Häkchen in der Spalte „Drucken“)."); return
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtCore import QMarginsF
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        dr = QPrinter(QPrinter.HighResolution)
        dr.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
        dr.setFullPage(True)
        dr.setDocName("Kartenaufkleber")
        dlg = QPrintDialog(dr, self)
        dlg.setWindowTitle("Aufkleber drucken – bitte 100 % / Tatsächliche Größe")
        if dlg.exec() != QDialog.Accepted:
            return
        n = zeichnen.drucken(dr, karten, self.bestand.layout, config.aktuell().widmung,
                             self.cover_ordner, self.start.value())
        self._status(f"{n} Blatt an den Drucker geschickt.")
        self._als_gedruckt_markieren(karten)

    def _liste_pdf(self):
        if not self.bestand.karten:
            fehler(self, "Noch keine Karten vorhanden."); return
        pfad, _ = QFileDialog.getSaveFileName(self, "Kartenliste als PDF speichern",
                                              str(Path(self._ziel_ordner()) / "Kartenliste-Anlernen.pdf"), "PDF (*.pdf)")
        if not pfad:
            return
        if not pfad.lower().endswith(".pdf"):
            pfad += ".pdf"
        zeichnen.pdf_kartenliste(Path(pfad), self.bestand.karten)
        self._status(f"Kartenliste gespeichert: {pfad}")

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._vorschau_zeit.start()
