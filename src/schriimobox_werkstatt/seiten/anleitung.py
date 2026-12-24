"""Interaktive Anleitung: Inhaltsverzeichnis, Suche, Vor/Zurück, Links in die App."""
from __future__ import annotations
import html
import json
import re
from importlib import resources

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSplitter, QStackedWidget, QTabWidget, QTextBrowser,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import config
from ..stil import titel

CSS = """
h1 { color: #2f4a10; } h2 { color: #3d5f14; margin-top: 18px; }
a { color: #1f6fd0; } code { background: #eee; font-family: monospace; }
th { background: #e9f2d6; } td, th { padding: 4px; }
"""


# ---- Inhalt (ohne Oberfläche, damit testbar) --------------------------------
def _daten():
    return resources.files("schriimobox_werkstatt") / "daten" / "anleitung"


def lade_kapitel() -> list[dict]:
    """Flache Liste aller Kapitel: id, titel, datei, html, text, ebene, eltern."""
    d = _daten()
    baum = json.loads((d / "inhalt.json").read_text(encoding="utf-8"))
    ergebnis: list[dict] = []

    def gehe(eintraege, ebene, eltern):
        for e in eintraege:
            h = (d / e["datei"]).read_text(encoding="utf-8")
            ergebnis.append({"id": e["id"], "titel": e["titel"], "datei": e["datei"], "html": h,
                             "text": nur_text(h), "ebene": ebene, "eltern": eltern})
            gehe(e.get("kinder", []), ebene + 1, e["id"])
    gehe(baum, 0, None)
    return ergebnis


def nur_text(h: str) -> str:
    t = re.sub(r"<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def suche(kapitel: list[dict], anfrage: str) -> list[dict]:
    """Volltextsuche: alle Wörter müssen im Kapitel vorkommen. Liefert Treffer mit Ausschnitt."""
    worte = [w for w in anfrage.lower().split() if w]
    if not worte:
        return []
    treffer = []
    for k in kapitel:
        voll = (k["titel"] + " " + k["text"]).lower()
        if not all(w in voll for w in worte):
            continue
        anzahl = sum(voll.count(w) for w in worte)
        text = k["text"]
        i = text.lower().find(worte[0])
        if i < 0:
            ausschnitt = text[:90]
        else:
            a = max(0, i - 40)
            ausschnitt = ("… " if a else "") + text[a:i + 80] + " …"
        treffer.append({"id": k["id"], "titel": k["titel"], "ausschnitt": ausschnitt,
                        "anzahl": anzahl, "wort": worte[0]})
    treffer.sort(key=lambda t: -t["anzahl"])
    return treffer


class Browser(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.document().setDefaultStyleSheet(CSS)


class Seite(QWidget):
    TITEL = "Anleitung"
    SYMBOL = "anleitung"
    KURZ = "Bedienung der Box und der Werkstatt, mit Suche"

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        self.kapitel = lade_kapitel()
        self.nach_id = {k["id"]: k for k in self.kapitel}
        self.verlauf: list[str] = []
        self.pos = -1
        self.aktuell_id = ""

        aussen = QVBoxLayout(self)
        aussen.addWidget(titel("Anleitung"))
        self.tabs = QTabWidget(); self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self._tab_zu)
        aussen.addWidget(self.tabs, 1)

        seite = QWidget(); self.tabs.addTab(seite, "Anleitung")
        self.tabs.tabBar().setTabButton(0, self.tabs.tabBar().ButtonPosition.RightSide, None)
        l = QHBoxLayout(seite); l.setContentsMargins(0, 6, 0, 0)
        sp = QSplitter(); l.addWidget(sp)

        links = QWidget(); ll = QVBoxLayout(links); ll.setContentsMargins(0, 0, 6, 0)
        self.suchfeld = QLineEdit(); self.suchfeld.setPlaceholderText("Suchen in der ganzen Anleitung …")
        self.suchfeld.setClearButtonEnabled(True)
        self.suchfeld.textChanged.connect(self._suchen)
        self.stapel = QStackedWidget()
        self.baum = QTreeWidget(); self.baum.setHeaderHidden(True)
        self.baum.itemClicked.connect(lambda it, _c: self.zeige(it.data(0, Qt.UserRole)))
        self.treffer = QListWidget(); self.treffer.setWordWrap(True)
        self.treffer.itemClicked.connect(self._treffer_klick)
        self.stapel.addWidget(self.baum); self.stapel.addWidget(self.treffer)
        ll.addWidget(self.suchfeld); ll.addWidget(self.stapel, 1)
        sp.addWidget(links)

        rechts = QWidget(); rl = QVBoxLayout(rechts); rl.setContentsMargins(6, 0, 0, 0)
        leiste = QHBoxLayout()
        self.zurueck = QPushButton("◀ Zurück"); self.vor = QPushButton("Vor ▶")
        self.zurueck.clicked.connect(lambda: self._gehe_verlauf(-1))
        self.vor.clicked.connect(lambda: self._gehe_verlauf(1))
        self.pdf_knopf = QPushButton("Projekt-Handbuch (PDF) öffnen")
        self.pdf_knopf.clicked.connect(self._pdf_oeffnen)
        self.pfad_label = QLabel(); self.pfad_label.setProperty("rolle", "hinweis")
        leiste.addWidget(self.zurueck); leiste.addWidget(self.vor); leiste.addWidget(self.pfad_label, 1)
        leiste.addWidget(self.pdf_knopf)
        rl.addLayout(leiste)
        self.browser = Browser()
        self.browser.anchorClicked.connect(self._link)
        rl.addWidget(self.browser, 1)
        sp.addWidget(rechts)
        sp.setStretchFactor(1, 1); sp.setSizes([280, 900])

        self._baum_fuellen()
        self.zeige("teil1")
        self._pdf_pruefen()

    # ---- Baum -------------------------------------------------------------
    def _baum_fuellen(self):
        items = {}
        for k in self.kapitel:
            it = QTreeWidgetItem([k["titel"]]); it.setData(0, Qt.UserRole, k["id"])
            if k["eltern"]:
                items[k["eltern"]].addChild(it)
            else:
                self.baum.addTopLevelItem(it)
                f = it.font(0); f.setBold(True); it.setFont(0, f)
            items[k["id"]] = it
        self.items = items
        self.baum.expandAll()

    # ---- Anzeigen & Verlauf -----------------------------------------------
    def zeige(self, kid: str, anker: str = "", verlauf: bool = True, suchwort: str = ""):
        k = self.nach_id.get(kid)
        if not k:
            return
        if self.tabs.currentIndex() != 0:
            self.tabs.setCurrentIndex(0)
        self.browser.setHtml(k["html"])
        if anker:
            self.browser.scrollToAnchor(anker)
        if suchwort:
            self.browser.find(suchwort)
        self.aktuell_id = kid
        if verlauf and (self.pos < 0 or self.verlauf[self.pos] != kid):
            del self.verlauf[self.pos + 1:]
            self.verlauf.append(kid); self.pos = len(self.verlauf) - 1
        it = self.items[kid]
        self.baum.setCurrentItem(it)
        self.pfad_label.setText(k["titel"])
        self.zurueck.setEnabled(self.pos > 0)
        self.vor.setEnabled(self.pos < len(self.verlauf) - 1)

    def _gehe_verlauf(self, d: int):
        n = self.pos + d
        if 0 <= n < len(self.verlauf):
            self.pos = n
            self.zeige(self.verlauf[n], verlauf=False)

    def _link(self, url: QUrl):
        s = url.toString()
        if s.startswith("kapitel:"):
            ziel, _, anker = s[len("kapitel:"):].partition("#")
            self.zeige(ziel, anker)
        elif s.startswith("werkstatt:"):
            self.fenster.gehe_zu(s[len("werkstatt:"):])
        elif s.startswith("#"):
            self.browser.scrollToAnchor(s[1:])
        else:
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(url)

    # ---- Suche ---------------------------------------------------------------
    def _suchen(self, text: str):
        self.treffer.clear()
        if not text.strip():
            self.stapel.setCurrentWidget(self.baum)
            return
        self.stapel.setCurrentWidget(self.treffer)
        erg = suche(self.kapitel, text)
        if not erg:
            self.treffer.addItem("Nichts gefunden.")
            return
        for t in erg:
            it = QListWidgetItem(f"{t['titel']}  ({t['anzahl']}×)\n{t['ausschnitt']}")
            it.setData(Qt.UserRole, (t["id"], t["wort"]))
            self.treffer.addItem(it)

    def _treffer_klick(self, it):
        d = it.data(Qt.UserRole)
        if d:
            self.zeige(d[0], suchwort=d[1])

    # ---- PDF -----------------------------------------------------------------
    def _pdf_datei(self):
        p = config.aktuell().pfad_anleitung
        if p and p.is_dir():
            kand = sorted(p.glob("Bedienungsanleitung*.pdf"))
            return kand[0] if kand else None
        return None

    def _pdf_pruefen(self):
        d = self._pdf_datei()
        self.pdf_knopf.setVisible(d is not None)

    def _pdf_oeffnen(self):
        d = self._pdf_datei()
        if not d:
            return
        for i in range(1, self.tabs.count()):
            if self.tabs.tabToolTip(i) == str(d):
                self.tabs.setCurrentIndex(i); return
        try:
            from PySide6.QtPdf import QPdfDocument
            from PySide6.QtPdfWidgets import QPdfView
        except ImportError:
            self.fenster.status("PDF-Anzeige nicht verfügbar (QtPdf fehlt)")
            return
        doc = QPdfDocument(self)
        doc.load(str(d))
        v = QPdfView(); v.setDocument(doc)
        v.setPageMode(QPdfView.PageMode.MultiPage)
        v.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        v._doc = doc
        i = self.tabs.addTab(v, d.stem)
        self.tabs.setTabToolTip(i, str(d))
        self.tabs.setCurrentIndex(i)

    def _tab_zu(self, i: int):
        if i > 0:
            w = self.tabs.widget(i); self.tabs.removeTab(i); w.deleteLater()

    def betreten(self):
        self._pdf_pruefen()
