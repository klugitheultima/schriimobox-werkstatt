"""Interaktive Anleitung: Inhaltsverzeichnis, Suche, Vor/Zurück, Links in die App."""
from __future__ import annotations
import html
import json
import re
from importlib import resources

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSplitter, QStackedWidget, QTabWidget,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import config
from ..stil import titel
from ..webansicht import LINK_SKRIPT, Webansicht, basis_css, daten_pfad, lies_daten

# Einfaches CSS für den Ersatzbrowser (QTextBrowser), falls Qt WebEngine fehlt
CSS = """
h1 { color: #24451a; font-size: 26px; } h2 { color: #24451a; margin-top: 18px; }
a { color: #3d6f14; } code { background: #eef6e2; font-family: monospace; }
th { background: #eef6e2; } td, th { padding: 5px; }
.rot { color: #c0282b; font-weight: bold; } .gruen { color: #158a44; font-weight: bold; }
.blau { color: #1f66c8; font-weight: bold; } .lang { font-weight: bold; }
.hinweis, .achtung, .tipp { background: #fff2d6; }
dt { font-weight: bold; margin-top: 8px; }
"""


# ---- Inhalt (ohne Oberfläche, damit testbar) --------------------------------
def _daten():
    return resources.files("schriimobox_werkstatt") / "daten" / "anleitung"


def lade_kapitel() -> list[dict]:
    """Flache Liste aller Kapitel: id, titel, datei, html, text, ebene, eltern, teil, stil, bild, symbol, kurz."""
    d = _daten()
    baum = json.loads((d / "inhalt.json").read_text(encoding="utf-8"))
    ergebnis: list[dict] = []

    def gehe(eintraege, ebene, eltern, teil):
        for e in eintraege:
            h = (d / e["datei"]).read_text(encoding="utf-8")
            t = teil or e
            ergebnis.append({"id": e["id"], "titel": e["titel"], "datei": e["datei"], "html": h,
                             "text": nur_text(h), "ebene": ebene, "eltern": eltern,
                             "teil": t["id"] if ebene or e.get("kinder") else None,
                             "stil": t.get("stil", "teil-box"), "bild": e.get("bild", ""),
                             "symbol": e.get("symbol", ""), "kurz": e.get("kurz", ""),
                             "kinder": [k["id"] for k in e.get("kinder", [])]})
            gehe(e.get("kinder", []), ebene + 1, e["id"], t)
    gehe(baum, 0, None, None)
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


# ---- Gestaltung --------------------------------------------------------------
_SYMBOLE: dict | None = None


def symbol_svg(name: str) -> str:
    global _SYMBOLE
    if _SYMBOLE is None:
        _SYMBOLE = json.loads((_daten() / "symbole.json").read_text(encoding="utf-8"))
    pfad = _SYMBOLE.get(name) or _SYMBOLE["box"]
    return ("<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2' "
            f"stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>{pfad}</svg>")


def _kopf_und_rest(h: str) -> tuple[str, str, str]:
    """Trennt <h1> und den ersten Absatz (Einleitung) vom Rest."""
    m = re.match(r"\s*<h1[^>]*>(.*?)</h1>\s*", h, re.S)
    if not m:
        return "", "", h
    titel_, rest = m.group(1), h[m.end():]
    m2 = re.match(r"<p>(.*?)</p>\s*", rest, re.S)
    if m2:
        return titel_, m2.group(1), rest[m2.end():]
    return titel_, "", rest


def _kachel(k: dict) -> str:
    return (f"<a class='kachel' href='kapitel:{k['id']}'><span class='sym'>{symbol_svg(k['symbol'])}</span>"
            f"<b>{html.escape(k['titel'])}</b><span>{html.escape(k['kurz'])}</span></a>")


def _kacheln(ids: list[str], nach_id: dict) -> str:
    return "<div class='kacheln'>" + "".join(_kachel(nach_id[i]) for i in ids if i in nach_id) + "</div>"


def _seite(body_klasse: str, inhalt: str) -> str:
    css = basis_css() + lies_daten("web", "anleitung.css")
    return (f"<!doctype html><html lang='de'><head><meta charset='utf-8'><style>{css}</style></head>"
            f"<body class='{body_klasse}'>{inhalt}{LINK_SKRIPT}</body></html>")


def startseite_html(kapitel: list[dict]) -> str:
    nach_id = {k["id"]: k for k in kapitel}
    s = nach_id["start"]
    titel_, lead, _ = _kopf_und_rest(s["html"])
    legende = ("<div class='tasten-legende'><div><span class='taste rot'>Rot</span><small>zurück, leiser</small></div>"
               "<div><span class='taste gruen'>Play</span><small>Start, Pause</small></div>"
               "<div><span class='taste blau'>Blau</span><small>weiter, lauter</small></div></div>")
    teile = [k for k in kapitel if k["ebene"] == 0 and k["kinder"]]
    t = (f"<header class='start-held'><div class='text'><h1>{titel_}</h1><p>{lead}</p>{legende}</div>"
         "<div class='foto'><img src='../bilder/cover.jpg' alt=''></div></header>")
    for teil in teile:
        t += (f"<section class='teil-abschnitt {teil['stil']}'><h2><a href='kapitel:{teil['id']}'>"
              f"{html.escape(teil['titel'])}</a></h2><p>{html.escape(teil['kurz'])}</p>"
              f"{_kacheln(teil['kinder'], nach_id)}</section>")
    return _seite("teil-box start", t)


def kapitel_html(kid: str, kapitel: list[dict]) -> str:
    """Ganze Seite für Qt WebEngine (Kopf in Teilfarbe, Inhalt, Blättern)."""
    nach_id = {k["id"]: k for k in kapitel}
    if kid == "start":
        return startseite_html(kapitel)
    k = nach_id[kid]
    titel_, lead, rest = _kopf_und_rest(k["html"])
    rest = rest.replace("<!--kacheln-->", _kacheln(k["kinder"], nach_id))
    teil = nach_id.get(k["eltern"]) if k["eltern"] else None
    teil_link = (f"<a class='teil-link' href='kapitel:{teil['id']}'>{html.escape(teil['titel'])}</a>"
                 if teil else "<a class='teil-link' href='kapitel:start'>Übersicht</a>")
    if k["bild"]:
        bild = f"<div class='kopf-bild'><img src='bilder/{k['bild']}' alt=''></div>"
    else:
        bild = f"<div class='kopf-symbol'>{symbol_svg(k['symbol'])}</div>"
    kopf = (f"<header class='kopf'><div class='kopf-text'>{teil_link}<h1>{titel_}</h1>"
            + (f"<p class='lead'>{lead}</p>" if lead else "") + f"</div>{bild}</header>")
    # Blättern in Lesereihenfolge (ohne Übersicht)
    folge = [x["id"] for x in kapitel if x["id"] != "start"]
    i = folge.index(kid)
    nav = "<nav class='blaettern'>"
    if i > 0:
        v = nach_id[folge[i - 1]]
        nav += f"<a class='zurueck' href='kapitel:{v['id']}'>Zurück<b>{html.escape(v['titel'])}</b></a>"
    if i < len(folge) - 1:
        n = nach_id[folge[i + 1]]
        nav += f"<a class='weiter' href='kapitel:{n['id']}'>Weiter<b>{html.escape(n['titel'])}</b></a>"
    nav += "</nav>"
    return _seite(k["stil"], f"{kopf}<main class='inhalt'>{rest}</main>{nav}")


def kapitel_ersatz_html(kid: str, kapitel: list[dict]) -> str:
    """Einfache Fassung für QTextBrowser."""
    nach_id = {k["id"]: k for k in kapitel}
    k = nach_id[kid]
    h = re.sub(r"<img[^>]*>", "", k["html"])
    liste = "".join(f"<li><a href='kapitel:{c}'>{html.escape(nach_id[c]['titel'])}</a>: "
                    f"{html.escape(nach_id[c]['kurz'])}</li>" for c in k["kinder"])
    if kid == "start":
        liste = "".join(f"<li><a href='kapitel:{t['id']}'>{html.escape(t['titel'])}</a></li>"
                        for t in kapitel if t["ebene"] == 0 and t["kinder"])
        h = h.replace("<!--start-->", f"<ul>{liste}</ul>")
    return h.replace("<!--kacheln-->", f"<ul>{liste}</ul>" if liste else "")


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
        self.browser = Webansicht(ersatz_css=CSS)
        self.browser.link.connect(self._link)
        rl.addWidget(self.browser, 1)
        sp.addWidget(rechts)
        sp.setStretchFactor(1, 1); sp.setSizes([280, 900])

        self._baum_fuellen()
        self.zeige("start")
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
        if self.browser.ist_web:
            self.browser.zeige(kapitel_html(kid, self.kapitel), basis=daten_pfad("anleitung"),
                               anker=anker, suchwort=suchwort)
        else:
            self.browser.zeige("", basis=daten_pfad("anleitung"), anker=anker, suchwort=suchwort,
                               ersatz_html=kapitel_ersatz_html(kid, self.kapitel))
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
            if ziel == self.aktuell_id and anker:
                self.browser.scrolle_zu(anker)
            else:
                self.zeige(ziel, anker)
        elif s.startswith("werkstatt:"):
            self.fenster.gehe_zu(s[len("werkstatt:"):])
        elif s.startswith("#"):
            self.browser.scrolle_zu(s[1:])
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
