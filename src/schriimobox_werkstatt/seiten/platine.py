"""Seite „Platine“: Bauteile, Verbindungen, Platinenansicht, Schaltplan, Bestückungsliste, Erklärung.

Die KiCad-Dateien werden nur gelesen, nie verändert. KiCad muss nicht geöffnet werden.
"""
from __future__ import annotations
import traceback
from pathlib import Path

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QPageSize, QPdfWriter, QStandardItem, QStandardItemModel, \
    QTextDocument, QColor, QBrush
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QCompleter, QFileDialog,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton,
                               QSplitter, QStackedWidget, QTableView, QTableWidget, QTableWidgetItem,
                               QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from .. import config
from ..platine import bericht, bestueckung, doku, modell
from ..stil import fehler, titel
from ..werkzeuge import finden

SORT = Qt.UserRole + 1


def _sortschluessel(text: str) -> str:
    """Natürliche Sortierung als Text (R2 vor R10)."""
    import re
    return "".join(t.zfill(6) if t.isdigit() else t.lower() for t in re.findall(r"\d+|\D+", text))


# --------------------------------------------------------------------------- Hintergrund-Laden
class Lader(QThread):
    fertig = Signal(object)
    fehlgeschlagen = Signal(str)

    def __init__(self, ordner: Path, parent=None):
        super().__init__(parent)
        self.ordner = ordner

    def run(self):
        try:
            self.fertig.emit(modell.laden(self.ordner))
        except Exception as e:  # noqa: BLE001
            self.fehlgeschlagen.emit(f"{e}\n\n{traceback.format_exc(limit=3)}")


# --------------------------------------------------------------------------- Bausteine
class Liste(QWidget):
    """Suchfeld + Tabelle (sortier- und filterbar)."""
    gewaehlt = Signal(str)          # Schlüssel (erste Spalte, UserRole)

    def __init__(self, spalten: list[str], platzhalter: str):
        super().__init__()
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0)
        self.suche = QLineEdit(); self.suche.setPlaceholderText(platzhalter); self.suche.setClearButtonEnabled(True)
        self.kopf = QHBoxLayout(); self.kopf.addWidget(self.suche, 1)
        l.addLayout(self.kopf)
        self.modell = QStandardItemModel(0, len(spalten)); self.modell.setHorizontalHeaderLabels(spalten)
        self.proxy = QSortFilterProxyModel(); self.proxy.setSourceModel(self.modell)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive); self.proxy.setFilterKeyColumn(-1)
        self.proxy.setSortRole(SORT)
        self.tabelle = QTableView(); self.tabelle.setModel(self.proxy)
        self.tabelle.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tabelle.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tabelle.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabelle.setSortingEnabled(True); self.tabelle.sortByColumn(0, Qt.AscendingOrder)
        self.tabelle.verticalHeader().hide()
        self.tabelle.horizontalHeader().setStretchLastSection(True)
        self.tabelle.setAlternatingRowColors(True)
        l.addWidget(self.tabelle, 1)
        self.anzahl = QLabel(); self.anzahl.setProperty("rolle", "hinweis"); l.addWidget(self.anzahl)
        self.suche.textChanged.connect(self._filter)
        self.tabelle.selectionModel().currentRowChanged.connect(self._zeile)
        self._still = False

    def fuellen(self, zeilen: list[list[str]]):
        self.modell.setRowCount(0)
        for z in zeilen:
            items = []
            for t in z:
                it = QStandardItem(t); it.setData(_sortschluessel(t), SORT); items.append(it)
            items[0].setData(z[0], Qt.UserRole)
            self.modell.appendRow(items)
        self.tabelle.resizeColumnsToContents()
        self._filter(self.suche.text())

    def _filter(self, text):
        self.proxy.setFilterFixedString(text.strip())
        self.anzahl.setText(f"{self.proxy.rowCount()} von {self.modell.rowCount()}")

    def _zeile(self, cur, _prev):
        if self._still or not cur.isValid():
            return
        schl = self.proxy.index(cur.row(), 0).data(Qt.UserRole)
        if schl:
            self.gewaehlt.emit(schl)

    def waehle(self, schluessel: str):
        """Zeile markieren, ohne das Signal auszulösen."""
        for r in range(self.proxy.rowCount()):
            if self.proxy.index(r, 0).data(Qt.UserRole) == schluessel:
                self._still = True
                self.tabelle.selectRow(r)
                self.tabelle.scrollTo(self.proxy.index(r, 0))
                self._still = False
                return True
        return False


def _browser() -> QTextBrowser:
    b = QTextBrowser(); b.setOpenLinks(False); b.setOpenExternalLinks(False)
    return b


# --------------------------------------------------------------------------- Seite
class Seite(QWidget):
    TITEL = "Platine"
    SYMBOL = "platine"
    KURZ = "Bauteile, Verbindungen und Leiterbahnen ansehen, Bestückungsliste zum Löten"

    T_BAUTEILE, T_NETZE, T_PLATINE, T_SCHALTPLAN, T_BOM, T_DOKU = range(6)

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        self.pl: modell.Platine | None = None
        self._ordner: Path | None = None
        self._stempel = None
        self._lader: Lader | None = None
        self._verlauf: list[tuple] = []
        self._pos = -1
        self._loetliste: bestueckung.Loetliste | None = None
        self._positionen: list[bestueckung.Position] = []

        haupt = QVBoxLayout(self)
        haupt.addWidget(titel("Platine", "Nachsehen, welcher Pin womit verbunden ist, wo jedes Bauteil liegt "
                                         "und was zu löten ist. Die Platinendateien werden nur gelesen."))
        kopf = QHBoxLayout()
        self.zurueck = QToolButton(); self.zurueck.setText("◀ Zurück"); self.zurueck.setToolTip("Zurück (wie im Browser)")
        self.vor = QToolButton(); self.vor.setText("Vor ▶")
        self.zurueck.clicked.connect(lambda: self._springe(-1)); self.vor.clicked.connect(lambda: self._springe(1))
        self.pfad = QLabel(); self.pfad.setProperty("rolle", "hinweis")
        self.pfad.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.neu = QPushButton("Neu einlesen"); self.neu.clicked.connect(lambda: self.lade(erzwingen=True))
        kopf.addWidget(self.zurueck); kopf.addWidget(self.vor); kopf.addSpacing(12)
        kopf.addWidget(self.pfad, 1); kopf.addWidget(self.neu)
        haupt.addLayout(kopf)
        self.meldung = QLabel(); self.meldung.setWordWrap(True); self.meldung.hide()
        self.meldung.setStyleSheet("color: #9a5b00;")
        haupt.addWidget(self.meldung)

        self.stapel = QStackedWidget()
        haupt.addWidget(self.stapel, 1)
        # Seite 0: Hinweis ohne Platine
        leer = QWidget(); ll = QVBoxLayout(leer)
        self.leer_text = QLabel(); self.leer_text.setWordWrap(True)
        knopf = QPushButton("Einstellungen öffnen"); knopf.setProperty("rolle", "haupt")
        knopf.clicked.connect(lambda: self.fenster.gehe_zu("einstellungen") if hasattr(self.fenster, "gehe_zu") else None)
        ll.addWidget(self.leer_text); ll.addWidget(knopf, 0, Qt.AlignLeft); ll.addStretch()
        self.stapel.addWidget(leer)

        self.tabs = QTabWidget()
        self.stapel.addWidget(self.tabs)
        self._baue_bauteile()
        self._baue_netze()
        self._baue_platine()
        self._baue_schaltplan()
        self._baue_bom()
        self._baue_doku()
        self._knoepfe()

    # ================================================================== Aufbau
    def _baue_bauteile(self):
        w = QSplitter()
        self.bt_liste = Liste(["Ref", "Wert", "Footprint", "Seite", "Montage", "LCSC", "Funktionsblock"],
                              "Suchen: Ref, Wert, Footprint … (z. B. „R33“, „100k“, „SOT-23“)")
        self.bt_liste.gewaehlt.connect(lambda r: self.gehe(("bauteil", r, "")))
        rechts = QWidget(); rl = QVBoxLayout(rechts); rl.setContentsMargins(0, 0, 0, 0)
        knoepfe = QHBoxLayout()
        b1 = QPushButton("Auf der Platine zeigen"); b1.clicked.connect(self._bauteil_auf_platine)
        b2 = QPushButton("Im Schaltplan suchen"); b2.clicked.connect(self._bauteil_im_schaltplan)
        knoepfe.addWidget(b1); knoepfe.addWidget(b2); knoepfe.addStretch()
        self.bt_detail = _browser(); self.bt_detail.anchorClicked.connect(self._link)
        rl.addLayout(knoepfe); rl.addWidget(self.bt_detail, 1)
        w.addWidget(self.bt_liste); w.addWidget(rechts); w.setSizes([520, 600])
        self.tabs.addTab(w, "Bauteile")

    def _baue_netze(self):
        w = QSplitter()
        self.nz_liste = Liste(["Netz", "Pins", "Bauteile"], "Netz suchen (z. B. „GND“, „+5V“, „RFID“) oder Bauteil")
        self.nz_frei = QCheckBox("auch freie Pins"); self.nz_frei.setToolTip("Nicht angeschlossene Pins mit anzeigen")
        self.nz_frei.toggled.connect(lambda _: self._fuelle_netze())
        self.nz_liste.kopf.addWidget(self.nz_frei)
        self.nz_liste.gewaehlt.connect(lambda n: self.gehe(("netz", n, "")))
        rechts = QWidget(); rl = QVBoxLayout(rechts); rl.setContentsMargins(0, 0, 0, 0)
        knoepfe = QHBoxLayout()
        b1 = QPushButton("Auf der Platine zeigen"); b1.clicked.connect(self._netz_auf_platine)
        knoepfe.addWidget(b1); knoepfe.addStretch()
        self.nz_detail = _browser(); self.nz_detail.anchorClicked.connect(self._link)
        rl.addLayout(knoepfe); rl.addWidget(self.nz_detail, 1)
        w.addWidget(self.nz_liste); w.addWidget(rechts); w.setSizes([420, 700])
        self.tabs.addTab(w, "Netze (Verbindungen)")

    def _baue_platine(self):
        from ..platine.ansicht import Platinenansicht
        w = QWidget(); l = QVBoxLayout(w); l.setContentsMargins(0, 0, 0, 0)
        leiste = QHBoxLayout()
        self.seiten_gruppe = QButtonGroup(self)
        for i, (text, schl) in enumerate((("Oben", "oben"), ("Unten (gespiegelt)", "unten"), ("Beide Lagen", "beide"))):
            rb = QRadioButton(text); rb.setProperty("seite", schl)
            if i == 0:
                rb.setChecked(True)
            self.seiten_gruppe.addButton(rb, i); leiste.addWidget(rb)
        self.seiten_gruppe.idClicked.connect(lambda i: self.ansicht.setze_seite(("oben", "unten", "beide")[i]))
        leiste.addSpacing(16)
        self.cb_bahnen = QCheckBox("Leiterbahnen"); self.cb_bahnen.setChecked(True)
        self.cb_flaechen = QCheckBox("Masseflächen"); self.cb_flaechen.setChecked(True)
        self.cb_text = QCheckBox("Beschriftung"); self.cb_text.setChecked(True)
        for cb in (self.cb_bahnen, self.cb_flaechen, self.cb_text):
            leiste.addWidget(cb)
        self.cb_bahnen.toggled.connect(lambda v: self.ansicht.setze_optionen(bahnen=v))
        self.cb_flaechen.toggled.connect(lambda v: self.ansicht.setze_optionen(flaechen=v))
        self.cb_text.toggled.connect(lambda v: self.ansicht.setze_optionen(text=v))
        leiste.addStretch()
        self.pl_suche = QLineEdit(); self.pl_suche.setPlaceholderText("Bauteil oder Netz suchen …")
        self.pl_suche.setClearButtonEnabled(True); self.pl_suche.setMaximumWidth(260)
        self.pl_suche.returnPressed.connect(self._platine_suchen)
        leiste.addWidget(self.pl_suche)
        ganz = QPushButton("Ganze Platine"); ganz.clicked.connect(self._ganz)
        aus = QPushButton("Auswahl aufheben"); aus.clicked.connect(self._auswahl_weg)
        leiste.addWidget(ganz); leiste.addWidget(aus)
        l.addLayout(leiste)
        sp = QSplitter()
        self.ansicht = Platinenansicht()
        self.ansicht.pad_geklickt.connect(lambda r, p: self.gehe(("pin", r, p)))
        self.ansicht.bauteil_geklickt.connect(lambda r: self.gehe(("bauteil", r, "")))
        self.ansicht.netz_geklickt.connect(lambda n: self.gehe(("netz", n, "")))
        self.pl_detail = _browser(); self.pl_detail.anchorClicked.connect(self._link)
        sp.addWidget(self.ansicht); sp.addWidget(self.pl_detail); sp.setStretchFactor(0, 3); sp.setSizes([900, 360])
        l.addWidget(sp, 1)
        leg = QLabel("<span style='color:#d8473b'>■</span> Leiterbahn oben &nbsp; "
                     "<span style='color:#3f86e0'>■</span> Leiterbahn unten &nbsp; "
                     "<span style='color:#d9b54a'>■</span> Lötfläche (Pad) &nbsp; "
                     "<span style='color:#888'>●</span> Durchkontaktierung (Via) &nbsp; — "
                     "Mausrad = zoomen, Ziehen = verschieben, Klick = Pin/Bauteil/Netz anzeigen, Maus drüberhalten = Infos")
        leg.setProperty("rolle", "hinweis"); leg.setWordWrap(True)
        l.addWidget(leg)
        self.tabs.addTab(w, "Platinenansicht")

    def _baue_schaltplan(self):
        self.sp_widget = QWidget(); l = QVBoxLayout(self.sp_widget); l.setContentsMargins(0, 0, 0, 0)
        self.sp_stapel = QStackedWidget()
        # Hinweis
        hw = QWidget(); hl = QVBoxLayout(hw)
        self.sp_hinweis = QLabel(); self.sp_hinweis.setWordWrap(True)
        self.sp_erzeugen = QPushButton("Schaltplan-PDF mit KiCad erzeugen")
        self.sp_erzeugen.clicked.connect(self._schaltplan_erzeugen)
        hl.addWidget(self.sp_hinweis); hl.addWidget(self.sp_erzeugen, 0, Qt.AlignLeft); hl.addStretch()
        self.sp_stapel.addWidget(hw)
        # PDF
        pw = QWidget(); pl_ = QVBoxLayout(pw); pl_.setContentsMargins(0, 0, 0, 0)
        leiste = QHBoxLayout()
        self.pdf_view = None
        self.pdf_doc = None
        self.pdf_suche_modell = None
        try:
            from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
            from PySide6.QtPdfWidgets import QPdfView
            self.pdf_doc = QPdfDocument(self)
            self.pdf_view = QPdfView()
            self.pdf_view.setDocument(self.pdf_doc)
            self.pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
            self.pdf_suche_modell = QPdfSearchModel(self)
            self.pdf_suche_modell.setDocument(self.pdf_doc)
            self.pdf_view.setSearchModel(self.pdf_suche_modell)
            self.pdf_suche_modell.countChanged.connect(self._pdf_anzahl)
        except Exception:  # noqa: BLE001 – QtPdf fehlt
            self.pdf_view = None
        for text, f in (("−", lambda: self._pdf_zoom(1 / 1.25)), ("+", lambda: self._pdf_zoom(1.25)),
                        ("Ganze Seite", lambda: self._pdf_modus("ganz")), ("Seitenbreite", lambda: self._pdf_modus("breite"))):
            b = QPushButton(text); b.clicked.connect(f); leiste.addWidget(b)
        leiste.addSpacing(16)
        self.pdf_suche = QLineEdit(); self.pdf_suche.setPlaceholderText("Im Schaltplan suchen (z. B. R33, GND) …")
        self.pdf_suche.setClearButtonEnabled(True); self.pdf_suche.setMaximumWidth(280)
        self.pdf_suche.returnPressed.connect(lambda: self._pdf_finde(self.pdf_suche.text()))
        bz = QPushButton("◀"); bz.clicked.connect(lambda: self._pdf_treffer(-1))
        bv = QPushButton("▶"); bv.clicked.connect(lambda: self._pdf_treffer(1))
        self.pdf_treffer = QLabel()
        leiste.addWidget(self.pdf_suche); leiste.addWidget(bz); leiste.addWidget(bv); leiste.addWidget(self.pdf_treffer)
        leiste.addStretch()
        extern = QPushButton("Mit PDF-Programm öffnen"); extern.clicked.connect(self._pdf_extern)
        leiste.addWidget(extern)
        pl_.addLayout(leiste)
        if self.pdf_view is not None:
            pl_.addWidget(self.pdf_view, 1)
        self.sp_stapel.addWidget(pw)
        l.addWidget(self.sp_stapel)
        self._pdf_datei: Path | None = None
        self.tabs.addTab(self.sp_widget, "Schaltplan")

    def _baue_bom(self):
        w = QTabWidget()
        # --- Lötliste
        lw = QWidget(); l = QVBoxLayout(lw)
        leiste = QHBoxLayout()
        self.bom_filter = QComboBox()
        self.bom_filter.addItem("Alle Bauteile", "alle")
        self.bom_filter.addItem("Nur von Hand löten (bedrahtet, THT)", "hand")
        self.bom_filter.addItem("Von JLCPCB bestückt (SMD)", "smd")
        self.bom_filter.currentIndexChanged.connect(lambda _: self._fuelle_bom())
        self.bom_fortschritt = QLabel()
        leiste.addWidget(QLabel("Anzeigen:")); leiste.addWidget(self.bom_filter); leiste.addSpacing(12)
        leiste.addWidget(self.bom_fortschritt, 1)
        for text, f in (("Als CSV speichern …", self._bom_csv), ("Als PDF speichern …", self._bom_pdf),
                        ("Häkchen zurücksetzen", self._bom_reset)):
            b = QPushButton(text); b.clicked.connect(f); leiste.addWidget(b)
        l.addLayout(leiste)
        hinweis = QLabel("Häkchen setzen, wenn eine Position gelötet ist – das wird gespeichert. "
                         "Doppelklick zeigt die Bauteile auf der Platine.")
        hinweis.setProperty("rolle", "hinweis"); l.addWidget(hinweis)
        self.bom_tabelle = QTableWidget(0, 7)
        self.bom_tabelle.setHorizontalHeaderLabels(["Gelötet", "Menge", "Referenzen", "Wert", "Footprint", "LCSC", "Montage"])
        self.bom_tabelle.verticalHeader().hide()
        self.bom_tabelle.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.bom_tabelle.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.bom_tabelle.horizontalHeader().setStretchLastSection(True)
        self.bom_tabelle.itemChanged.connect(self._bom_haken)
        self.bom_tabelle.cellDoubleClicked.connect(self._bom_doppelklick)
        l.addWidget(self.bom_tabelle, 1)
        w.addTab(lw, "Zum Löten")
        # --- Vergleiche
        self.vgl = {}
        for schl, text in (("stueckliste", "Stueckliste.csv"), ("bom", "JLCPCB-Stückliste"), ("cpl", "JLCPCB-Bestückplan")):
            vw = QWidget(); vl = QVBoxLayout(vw)
            info = QLabel(); info.setWordWrap(True); info.setTextFormat(Qt.RichText)
            tab = QTableWidget(); tab.verticalHeader().hide(); tab.setEditTriggers(QAbstractItemView.NoEditTriggers)
            tab.horizontalHeader().setStretchLastSection(True)
            vl.addWidget(info); vl.addWidget(tab, 1)
            self.vgl[schl] = (info, tab)
            w.addTab(vw, text)
        self.bom_tabs = w
        self.tabs.addTab(w, "Bestückungsliste")

    def _baue_doku(self):
        from ..webansicht import Webansicht
        self.doku = Webansicht()
        self.doku.link.connect(self._doku_link)
        self._doku_block = ""
        self.tabs.addTab(self.doku, "Wie funktioniert das?")

    def _doku_zeigen(self):
        """Erklärseite neu aufbauen (WebEngine: interaktiv, sonst einfache Fassung)."""
        from ..platine import erklaerung
        from ..webansicht import LINK_SKRIPT, basis_css, lies_daten
        pl = self.pl
        if pl is None:
            return
        if self.doku.ist_web:
            bild = next((p for p in (pl.ordner / "render" / "3d" / "bestueckt_schraeg.png",
                                     pl.ordner / "render" / "3d" / "bestueckt_top.png",
                                     pl.ordner / "render" / "pcb" / "oben.png") if p.is_file()), None)
            css = basis_css() + lies_daten("web", "platine.css")
            skript = LINK_SKRIPT + "<script>" + lies_daten("web", "platine.js") + "</script>"
            self.doku.zeige(erklaerung.seite_html(pl, css, skript, bild), basis=pl.ordner)
        else:
            self.doku.zeige("", basis=pl.ordner, ersatz_html=erklaerung.ersatz_html(pl, self._doku_block))

    def _doku_link(self, url: QUrl):
        s = url.toString()
        art, _, rest = s.partition(":")
        if art == "auswahl":
            self._doku_block = rest
            return
        if art == "block":
            self._doku_block = rest
            if not self.doku.ist_web:
                self._doku_zeigen()
            else:
                self.doku.js(f"werkstattWaehle({rest!r}, true)")
            return
        if art == "zeigen":
            self.zeige_block(rest)
            return
        self._link(url)

    def zeige_block(self, block_id: str):
        """Bauteile eines Funktionsblocks in der Platinenansicht hervorheben."""
        from ..platine import erklaerung
        if self.pl is None:
            return
        b = next((x for x in erklaerung.bloecke(self.pl) if x.id == block_id), None)
        if not b or not b.refs:
            return
        self.tabs.setCurrentIndex(self.T_PLATINE)
        self.ansicht.hervorheben(refs=set(b.refs))
        self.ansicht.zeige_ganz()
        self.pl_detail.setHtml(f"<h2>{b.titel}</h2><p>{b.was}</p><p>" + ", ".join(
            f"<a href='{doku.href('bauteil', r)}'>{r}</a> {self.pl.bauteile[r].wert}" for r in b.refs) + "</p>")
        self._status(f"{b.titel}: {len(b.refs)} Bauteile hervorgehoben")

    def _knoepfe(self):
        self.zurueck.setEnabled(self._pos > 0)
        self.vor.setEnabled(self._pos < len(self._verlauf) - 1)

    # ================================================================== Laden
    def abbrechen_fuer_ende(self):
        l = getattr(self, "_lader", None)
        if l is not None and l.isRunning():
            l.wait(10000)

    def betreten(self):
        self.lade()

    def _stempel_von(self, ordner: Path):
        try:
            pcb, sch = modell.finde_dateien(ordner)
            teile = [pcb, sch, ordner / "README.md", ordner / "Stueckliste.csv",
                     ordner / "jlcpcb" / "BOM_JLCPCB.csv", ordner / "jlcpcb" / "CPL_JLCPCB.csv"]
            return tuple((str(p), p.stat().st_mtime_ns) for p in teile if p and p.exists())
        except OSError:
            return None

    def lade(self, erzwingen: bool = False, synchron: bool = False):
        ordner = config.aktuell().pfad_platine
        if ordner is None or not ordner.is_dir() or modell.finde_dateien(ordner)[0] is None:
            self.pl = None
            self.stapel.setCurrentIndex(0)
            self.pfad.setText("")
            if ordner is None:
                t = "Es ist noch kein Projektordner eingestellt."
            elif not ordner.is_dir():
                t = f"Den Platinenordner <b>{ordner}</b> gibt es nicht."
            else:
                t = f"Im Ordner <b>{ordner}</b> liegt keine KiCad-Platine (<code>*.kicad_pcb</code>)."
            self.leer_text.setText(f"<h3>Keine Platine gefunden</h3><p>{t}</p><p>Bitte unter <i>Einstellungen</i> "
                                   "den Projektordner oder den Platinenordner wählen.</p>")
            return
        stempel = self._stempel_von(ordner)
        if not erzwingen and self.pl is not None and ordner == self._ordner and stempel == self._stempel:
            return
        if self._lader is not None and self._lader.isRunning():
            return
        self._ordner, self._stempel = ordner, stempel
        self.stapel.setCurrentIndex(1)
        self.pfad.setText(f"{ordner}  –  wird eingelesen …")
        self.neu.setEnabled(False)
        if synchron:
            try:
                self._geladen(modell.laden(ordner))
            except Exception as e:  # noqa: BLE001
                self._fehler(str(e))
            return
        self._lader = Lader(ordner, self)
        self._lader.fertig.connect(self._geladen)
        self._lader.fehlgeschlagen.connect(self._fehler)
        self._lader.start()

    def warte(self, ms: int = 30000):
        """Für Tests: bis das Einlesen fertig ist."""
        from PySide6.QtWidgets import QApplication
        if self._lader is not None:
            self._lader.wait(ms)
        QApplication.processEvents()

    def _fehler(self, text: str):
        self.neu.setEnabled(True)
        self.pfad.setText(str(self._ordner))
        self.meldung.setText("Die Platine konnte nicht gelesen werden: " + text.splitlines()[0])
        self.meldung.show()
        self._status("Platine konnte nicht gelesen werden")

    def _geladen(self, pl: modell.Platine):
        self.pl = pl
        self.neu.setEnabled(True)
        quelle = {"kicad-cli": "Netzliste von KiCad (kicad-cli)", "Schaltplan": "Schaltplan direkt gelesen",
                  "": "nur Platine (keine Pin-Namen)"}.get(pl.pin_quelle, pl.pin_quelle)
        self.pfad.setText(f"{pl.pcb_datei}   ·   Pin-Namen: {quelle}")
        if pl.hinweise:
            self.meldung.setText("Hinweis: " + " ".join(pl.hinweise)); self.meldung.show()
        else:
            self.meldung.hide()
        self._verlauf, self._pos = [], -1
        self._knoepfe()
        self._fuelle_bauteile()
        self._fuelle_netze()
        self.ansicht.setze_platine(pl)
        self.pl_detail.setHtml(bericht.uebersicht_html(pl))
        self.bt_detail.setHtml(bericht.uebersicht_html(pl))
        self.nz_detail.setHtml(bericht.uebersicht_html(pl).replace("Ein Bauteil links", "Ein Netz links"))
        comp = QCompleter(pl.refs() + pl.netznamen(), self)
        comp.setCaseSensitivity(Qt.CaseInsensitive); comp.setFilterMode(Qt.MatchContains)
        self.pl_suche.setCompleter(comp)
        self._lade_schaltplan()
        self._loetliste = bestueckung.Loetliste(config.daten_ordner() / "loetliste.json", str(pl.pcb_datei.resolve()))
        self._positionen = bestueckung.positionen(pl)
        self._fuelle_bom()
        self._fuelle_vergleiche()
        try:
            self._doku_zeigen()
        except Exception as e:  # noqa: BLE001
            import html as _h
            self.doku.zeige(f"<p>Die Erklärung konnte nicht angezeigt werden: {_h.escape(str(e))}</p>")
        self._status(f"Platine eingelesen: {len(pl.bauteile)} Bauteile, {len(pl.netznamen())} Netze")

    def _status(self, text: str):
        if hasattr(self.fenster, "status"):
            self.fenster.status(text)

    # ================================================================== Listen füllen
    def _fuelle_bauteile(self):
        pl = self.pl
        zeilen = []
        for r in pl.refs():
            b = pl.bauteile[r]
            zeilen.append([r, b.wert, b.footprint_kurz, b.seite, bestueckung.montage(b) or "—", b.lcsc, b.gruppe])
        self.bt_liste.fuellen(zeilen)

    def _fuelle_netze(self):
        pl = self.pl
        if pl is None:
            return
        zeilen = []
        for n in pl.netznamen(freie=self.nz_frei.isChecked()):
            knoten = pl.pins(n)
            refs = sorted({r for r, _ in knoten}, key=modell.natuerlich)
            zeilen.append([n, str(len(knoten)), ", ".join(refs[:10]) + (" …" if len(refs) > 10 else "")])
        self.nz_liste.fuellen(zeilen)

    # ================================================================== Navigation
    def gehe(self, ziel: tuple, merken: bool = True, tab: int | None = None):
        """ziel = ('bauteil', ref, '') | ('pin', ref, pin) | ('netz', name, '')."""
        if self.pl is None:
            return
        art, a, b = ziel
        if tab is None:
            jetzt = self.tabs.currentIndex()
            if jetzt == self.T_PLATINE:
                tab = self.T_PLATINE
            elif art == "netz":
                tab = self.T_NETZE
            else:
                tab = self.T_BAUTEILE
        if merken:
            eintrag = (ziel, tab)
            if not (self._pos >= 0 and self._verlauf[self._pos] == eintrag):
                del self._verlauf[self._pos + 1:]
                self._verlauf.append(eintrag)
                self._pos = len(self._verlauf) - 1
        self._knoepfe()
        if self.tabs.currentIndex() != tab:
            self.tabs.setCurrentIndex(tab)
        if art in ("bauteil", "pin"):
            ref, pin = a, b or None
            html = bericht.bauteil_html(self.pl, ref, pin)
            if tab == self.T_PLATINE:
                self.pl_detail.setHtml(html)
            else:
                self.bt_detail.setHtml(html)
                if pin:
                    self.bt_detail.scrollToAnchor(f"pin-{pin}")
                self.bt_liste.waehle(ref)
            self.ansicht.hervorheben(ref=ref, pin=pin)
            if tab == self.T_PLATINE:
                self.ansicht.zentriere(ref=ref)
            p = self.pl.pad(ref, pin) if pin else None
            if p:
                self._status(f"{self.pl.pin_text(ref, pin)} – Netz {p.netz}")
        elif art == "netz":
            html = bericht.netz_html(self.pl, a)
            if tab == self.T_PLATINE:
                self.pl_detail.setHtml(html)
            else:
                self.nz_detail.setHtml(html)
                self.nz_liste.waehle(a)
            self.ansicht.hervorheben(netz=a)
            if tab == self.T_PLATINE:
                self.ansicht.zentriere(netz=a)

    def _springe(self, schritt: int):
        neu = self._pos + schritt
        if 0 <= neu < len(self._verlauf):
            self._pos = neu
            ziel, tab = self._verlauf[neu]
            self.gehe(ziel, merken=False, tab=tab)

    def _link(self, url: QUrl):
        s = url.toString()
        z = doku.link_ziel(s)
        if z:
            von_doku = self.sender() is self.doku or self.tabs.currentIndex() == self.T_DOKU
            self.gehe(z, tab=(self.T_NETZE if z[0] == "netz" else self.T_BAUTEILE) if von_doku else None)
            return
        if self.pl is not None:
            p = doku.relativer_pfad(self.pl, s)
            if p is not None:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))
                return
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
        elif s.startswith("#"):
            self.doku.scrolle_zu(s[1:])

    def _aktuelles(self):
        if 0 <= self._pos < len(self._verlauf):
            return self._verlauf[self._pos][0]
        return None

    def _bauteil_auf_platine(self):
        z = self._aktuelles()
        idx = self.bt_liste.tabelle.currentIndex()
        ref = z[1] if z and z[0] in ("bauteil", "pin") else (
            self.bt_liste.proxy.index(idx.row(), 0).data(Qt.UserRole) if idx.isValid() else None)
        if ref:
            self.gehe(("pin", ref, z[2]) if z and z[0] == "pin" and z[1] == ref else ("bauteil", ref, ""),
                      tab=self.T_PLATINE)

    def _netz_auf_platine(self):
        z = self._aktuelles()
        if z and z[0] == "netz":
            self.gehe(z, tab=self.T_PLATINE)

    def _bauteil_im_schaltplan(self):
        z = self._aktuelles()
        if z and z[0] in ("bauteil", "pin"):
            self.tabs.setCurrentIndex(self.T_SCHALTPLAN)
            self.pdf_suche.setText(z[1])
            self._pdf_finde(z[1])

    def _platine_suchen(self):
        t = self.pl_suche.text().strip()
        if not t or self.pl is None:
            return
        treffer_ref = {r.lower(): r for r in self.pl.bauteile}
        treffer_netz = {n.lower(): n for n in self.pl.netze}
        if t.lower() in treffer_ref:
            self.gehe(("bauteil", treffer_ref[t.lower()], ""), tab=self.T_PLATINE)
        elif t.lower() in treffer_netz:
            self.gehe(("netz", treffer_netz[t.lower()], ""), tab=self.T_PLATINE)
        else:
            self._status(f"„{t}“ nicht gefunden – Bauteil (z. B. R33) oder Netz (z. B. GND) eingeben")

    def _ganz(self):
        self.ansicht._auto_fit = True
        self.ansicht.zeige_ganz()

    def _auswahl_weg(self):
        self.ansicht.hervorheben()
        if self.pl:
            self.pl_detail.setHtml(bericht.uebersicht_html(self.pl))

    # ================================================================== Schaltplan
    def _lade_schaltplan(self):
        pdf = None
        if self.pl is not None:
            for k in [self.pl.ordner / "Schaltplan.pdf", *sorted(self.pl.ordner.glob("*.pdf")), self._pdf_cache()]:
                if k is not None and k.exists():
                    pdf = k
                    break
        self._pdf_datei = pdf
        if pdf is None or self.pdf_view is None:
            if self.pdf_view is None:
                t = "Die PDF-Anzeige (QtPdf) ist in dieser Installation nicht vorhanden."
            else:
                t = "Im Platinenordner liegt kein Schaltplan als PDF (z. B. <code>Schaltplan.pdf</code>)."
            kicad = finden("kicad-cli")
            if kicad and self.pl and self.pl.sch_datei:
                t += "<br>KiCad ist installiert – damit kann die App ein PDF erzeugen (die Platine bleibt unverändert)."
            self.sp_erzeugen.setVisible(bool(kicad and self.pl and self.pl.sch_datei and self.pdf_view is not None))
            self.sp_hinweis.setText(t)
            self.sp_stapel.setCurrentIndex(0)
            return
        self.pdf_doc.load(str(pdf))
        self.sp_stapel.setCurrentIndex(1)

    def _pdf_cache(self) -> Path | None:
        if self.pl is None or self.pl.sch_datei is None:
            return None
        import hashlib
        h = hashlib.sha1(str(self.pl.sch_datei.resolve()).encode()).hexdigest()[:16]
        return modell.cache_ordner_standard() / f"{h}-schaltplan.pdf"

    def _schaltplan_erzeugen(self):
        from ..prozess import Lauf
        ziel = self._pdf_cache()
        kicad = finden("kicad-cli")
        if not ziel or not kicad:
            return
        self.sp_erzeugen.setEnabled(False)
        self.sp_hinweis.setText("Schaltplan-PDF wird erzeugt …")
        self._lauf = Lauf(None, self)
        self._lauf.fertig.connect(lambda code: (self.sp_erzeugen.setEnabled(True), self._lade_schaltplan()
                                                if code == 0 else self.sp_hinweis.setText("Erzeugen fehlgeschlagen.")))
        self._lauf.start([kicad, "sch", "export", "pdf", "-o", str(ziel), str(self.pl.sch_datei)])

    def _pdf_zoom(self, f: float):
        if self.pdf_view is None:
            return
        from PySide6.QtPdfWidgets import QPdfView
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.pdf_view.setZoomFactor(max(0.1, min(20.0, self.pdf_view.zoomFactor() * f)))

    def _pdf_modus(self, art: str):
        if self.pdf_view is None:
            return
        from PySide6.QtPdfWidgets import QPdfView
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView if art == "ganz" else QPdfView.ZoomMode.FitToWidth)

    def _pdf_finde(self, text: str):
        if self.pdf_suche_modell is None:
            return
        # Die Suche läuft im Hintergrund; Treffer kommen über countChanged (_pdf_anzahl).
        self._pdf_springen = bool(text.strip())
        self.pdf_treffer.setText("suche …" if text.strip() else "")
        self.pdf_suche_modell.setSearchString(text.strip())
        self._pdf_anzahl()

    def _pdf_anzahl(self):
        if self.pdf_suche_modell is None:
            return
        n = self.pdf_suche_modell.rowCount(QModelIndex())
        if n and getattr(self, "_pdf_springen", False):
            self._pdf_springen = False
            self._pdf_auf(0)
        elif self.pdf_suche_modell.searchString():
            self.pdf_treffer.setText(f"{n} Treffer" if n else "keine Treffer (noch am Suchen?)")

    def _pdf_treffer(self, schritt: int):
        if self.pdf_suche_modell is None:
            return
        n = self.pdf_suche_modell.rowCount(QModelIndex())
        if n:
            self._pdf_auf((self.pdf_view.currentSearchResultIndex() + schritt) % n)

    def _pdf_auf(self, i: int):
        from PySide6.QtCore import QTimer
        from PySide6.QtPdfWidgets import QPdfView
        v = self.pdf_view
        v.setCurrentSearchResultIndex(i)
        link = self.pdf_suche_modell.resultAtIndex(i)
        if v.zoomMode() != QPdfView.ZoomMode.Custom or v.zoomFactor() < 1.5:
            v.setZoomMode(QPdfView.ZoomMode.Custom)
            v.setZoomFactor(2.5)

        def scrollen():
            # QPdfView.pageNavigator().jump() scrollt nicht zuverlässig – selbst rechnen
            sk = v.zoomFactor() * v.logicalDpiX() / 72
            rand = v.documentMargins()
            y0 = sum(self.pdf_doc.pagePointSize(k).height() * sk + v.pageSpacing() for k in range(link.page()))
            loc = link.location()
            v.horizontalScrollBar().setValue(int(loc.x() * sk + rand.left() - v.viewport().width() / 2))
            v.verticalScrollBar().setValue(int(y0 + loc.y() * sk + rand.top() - v.viewport().height() / 2))
        QTimer.singleShot(60, scrollen)
        self.pdf_treffer.setText(f"Treffer {i + 1} von {self.pdf_suche_modell.rowCount(QModelIndex())}")

    def _pdf_extern(self):
        if self._pdf_datei:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._pdf_datei)))

    # ================================================================== Bestückungsliste
    def _bom_auswahl(self) -> list[bestueckung.Position]:
        return bestueckung.filtern(self._positionen, self.bom_filter.currentData())

    def _fuelle_bom(self):
        t = self.bom_tabelle
        t.blockSignals(True)
        pos = self._bom_auswahl()
        t.setRowCount(len(pos))
        gel = self._loetliste.geloetet if self._loetliste else set()
        for i, p in enumerate(pos):
            haken = QTableWidgetItem()
            haken.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            haken.setCheckState(Qt.Checked if all(r in gel for r in p.refs) else Qt.Unchecked)
            haken.setData(Qt.UserRole, i)
            t.setItem(i, 0, haken)
            for j, text in enumerate([str(p.menge), p.refs_text, p.wert, p.footprint.split(":", 1)[-1], p.lcsc,
                                      bestueckung.MONTAGE_TEXT.get(p.montage, p.montage)], 1):
                it = QTableWidgetItem(text)
                if j == 4:
                    it.setToolTip(p.footprint)
                t.setItem(i, j, it)
            self._bom_farbe(i, haken.checkState() == Qt.Checked)
        t.resizeColumnsToContents()
        t.blockSignals(False)
        self._bom_zaehlen()

    def _bom_farbe(self, zeile: int, fertig: bool):
        farbe = QBrush(QColor("#dcefc8")) if fertig else QBrush()
        for j in range(self.bom_tabelle.columnCount()):
            it = self.bom_tabelle.item(zeile, j)
            if it:
                it.setBackground(farbe)

    def _bom_zaehlen(self):
        pos = self._bom_auswahl()
        gel = self._loetliste.geloetet if self._loetliste else set()
        fertig = sum(1 for p in pos if all(r in gel for r in p.refs))
        teile = sum(p.menge for p in pos)
        teile_fertig = sum(1 for p in pos for r in p.refs if r in gel)
        self.bom_fortschritt.setText(f"<b>{fertig} von {len(pos)}</b> Positionen gelötet "
                                     f"({teile_fertig} von {teile} Bauteilen)")

    def _bom_haken(self, it: QTableWidgetItem):
        if it.column() != 0 or self._loetliste is None:
            return
        pos = self._bom_auswahl()[it.data(Qt.UserRole)]
        an = it.checkState() == Qt.Checked
        self._loetliste.setzen(pos.refs, an)
        self.bom_tabelle.blockSignals(True)
        self._bom_farbe(it.row(), an)
        self.bom_tabelle.blockSignals(False)
        self._bom_zaehlen()

    def _bom_doppelklick(self, zeile: int, _spalte: int):
        pos = self._bom_auswahl()
        if 0 <= zeile < len(pos):
            p = pos[zeile]
            self.tabs.setCurrentIndex(self.T_PLATINE)
            self.ansicht.hervorheben(refs=set(p.refs))
            self.pl_detail.setHtml(bericht.STIL + f"<h2>{p.menge} × {p.wert}</h2><p>{p.footprint}</p><p>" +
                                   ", ".join(f"<a href='{doku.href('bauteil', r)}'>{r}</a>" for r in p.refs) + "</p>")

    def _bom_reset(self):
        from ..stil import frage
        if self._loetliste and frage(self, "Häkchen zurücksetzen", "Alle Häkchen der Lötliste entfernen?"):
            self._loetliste.setzen(list(self._loetliste.geloetet), False)
            self._fuelle_bom()

    def _bom_titel(self) -> str:
        return {"alle": "Bestückungsliste", "hand": "Lötliste – von Hand (THT)",
                "smd": "Bestückungsliste – SMD (JLCPCB)"}[self.bom_filter.currentData()]

    def _bom_csv(self, pfad: str | None = None):
        if not pfad:
            pfad, _ = QFileDialog.getSaveFileName(self, "Bestückungsliste speichern",
                                                  str(Path.home() / "Bestueckungsliste.csv"), "CSV (*.csv)")
        if not pfad:
            return
        try:
            Path(pfad).write_text(bestueckung.als_csv(self._bom_auswahl(), self._loetliste.geloetet
                                                      if self._loetliste else None), encoding="utf-8")
            self._status(f"Gespeichert: {pfad}")
        except OSError as e:
            fehler(self, f"Konnte nicht speichern: {e}")

    def _bom_pdf(self, pfad: str | None = None):
        if not pfad:
            pfad, _ = QFileDialog.getSaveFileName(self, "Bestückungsliste als PDF",
                                                  str(Path.home() / "Bestueckungsliste.pdf"), "PDF (*.pdf)")
        if not pfad:
            return
        html = bestueckung.als_html(self._bom_auswahl(), self._bom_titel(),
                                    self._loetliste.geloetet if self._loetliste else None,
                                    str(self.pl.pcb_datei.name) if self.pl else "")
        schreiber = QPdfWriter(pfad)
        schreiber.setPageSize(QPageSize(QPageSize.A4))
        schreiber.setResolution(150)
        schreiber.setTitle(self._bom_titel())
        dok = QTextDocument()
        f = QFont(); f.setPointSize(9); dok.setDefaultFont(f)
        dok.setHtml(html)
        dok.print_(schreiber)
        self._status(f"Gespeichert: {pfad}")

    def _fuelle_vergleiche(self):
        pl = self.pl
        o = pl.ordner
        for schl, pfad, f in (("stueckliste", o / "Stueckliste.csv", bestueckung.vergleiche_stueckliste),
                              ("bom", o / "jlcpcb" / "BOM_JLCPCB.csv", bestueckung.vergleiche_jlcpcb_bom),
                              ("cpl", o / "jlcpcb" / "CPL_JLCPCB.csv", bestueckung.vergleiche_jlcpcb_cpl)):
            info, tab = self.vgl[schl]
            tab.clear(); tab.setRowCount(0); tab.setColumnCount(0)
            if not pfad.exists():
                info.setText(f"<b>{pfad.name}</b> gibt es im Platinenordner nicht.")
                continue
            v = f(pl, pfad)
            if v.fehler:
                info.setText(f"<b>{pfad.name}</b> konnte nicht gelesen werden: {v.fehler}")
                continue
            if v.unterschiede == 0:
                text = (f"<b>{pfad.relative_to(o)}</b>: {len(v.zeilen)} Zeilen – "
                        "<span style='color:#2e7d32'><b>stimmt mit der Platine überein.</b></span>")
            else:
                text = (f"<b>{pfad.relative_to(o)}</b>: {len(v.zeilen)} Zeilen – "
                        f"<span style='color:#b03030'><b>{v.unterschiede} Unterschiede</b></span> (farbig markiert).")
            if v.nur_platine:
                text += "<br>Auf der Platine, aber nicht in der Datei: " + ", ".join(v.nur_platine)
            if schl == "cpl":
                text += "<br><span style='color:#666'>Die Drehung weicht absichtlich ab (Korrekturen für JLCPCB) " \
                        "und wird nicht bewertet.</span>"
            info.setText(text)
            tab.setColumnCount(len(v.spalten) + 1)
            tab.setHorizontalHeaderLabels(v.spalten + ["Vergleich"])
            tab.setRowCount(len(v.zeilen))
            for i, z in enumerate(v.zeilen):
                farbe = {"gleich": None, "anders": QColor("#ffe7a8"), "fehlt": QColor("#f8c4c4")}[z.status]
                for j, t in enumerate(z.werte + [z.hinweis or "✓"]):
                    it = QTableWidgetItem(t)
                    if farbe:
                        it.setBackground(farbe)
                    tab.setItem(i, j, it)
            tab.resizeColumnsToContents()
