"""HTML-Anzeige für Anleitung und Platinen-Erklärung.

Bevorzugt QWebEngineView (richtiges CSS, SVG, Animation). Ist Qt WebEngine nicht
installiert oder abgeschaltet (Umgebungsvariable SCHRIIMOBOX_OHNE_WEBENGINE=1),
wird ein QTextBrowser benutzt; die Seiten liefern dafür eine einfachere Fassung.

Links mit eigenem Schema (kapitel:, werkstatt:, bauteil:, block: …) fängt ein
kleines Skript in der Seite ab und meldet sie über die Konsole an Python
(kein QWebChannel nötig). Beide Fassungen melden Links über das Signal `link`.
"""
from __future__ import annotations
import html as _html
import os
import re
from importlib import resources
from pathlib import Path

from PySide6.QtCore import QUrl, Signal, QTimer
from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

_MARKE = "\u0001werkstatt "
_FREMD = ("http:", "https:", "file:", "mailto:", "data:", "about:", "javascript:")

# Fängt Klicks auf Links mit eigenem Schema ab (die kennt Chromium nicht).
LINK_SKRIPT = """<script>
document.addEventListener('click', function (e) {
  var a = e.target.closest ? e.target.closest('a[href]') : null;
  if (!a) return;
  var h = a.getAttribute('href') || '';
  if (h.charAt(0) === '#') return;
  if (/^[a-z][a-z0-9+.-]*:/i.test(h) && !/^(https?|file|mailto|data|about|javascript):/i.test(h)) {
    e.preventDefault();
    console.log('\\u0001werkstatt ' + h);
  } else if (/^(https?|mailto):/i.test(h)) {
    e.preventDefault();
    console.log('\\u0001werkstatt ' + h);
  }
}, true);
function werkstattMelde(h) { console.log('\\u0001werkstatt ' + h); }
</script>"""


def daten_pfad(*teile: str) -> Path:
    return Path(str(resources.files("schriimobox_werkstatt").joinpath("daten", *teile)))


def lies_daten(*teile: str) -> str:
    return daten_pfad(*teile).read_text(encoding="utf-8")


def farben() -> dict:
    """Leitfarben des Programms (aus stil.FARBEN, falls vorhanden)."""
    f = {"bambus": "#8fc13a", "dunkel": "#24451a", "moos": "#5a8f29", "flaeche": "#eef6e2",
         "text": "#1d2418", "rot": "#e5383b", "gruen": "#21b357", "blau": "#2f7fe6"}
    try:
        from . import stil
        extra = getattr(stil, "FARBEN", None)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if isinstance(v, str) and v.startswith("#"):
                    f[k] = v
    except Exception:  # noqa: BLE001
        pass
    return f


def basis_css() -> str:
    """Gemeinsames CSS (Variablen + Grundbausteine), Farben aus der Programmpalette."""
    f = farben()
    var = (":root{" + ";".join(f"--{k}:{v}" for k, v in f.items()) + "}\n")
    return var + lies_daten("web", "basis.css")


_WEB: bool | None = None


def verfuegbar() -> bool:
    """True, wenn Qt WebEngine benutzbar ist (und nicht abgeschaltet)."""
    global _WEB
    if os.environ.get("SCHRIIMOBOX_OHNE_WEBENGINE"):
        return False
    if _WEB is None:
        try:
            from PySide6 import QtWebEngineWidgets  # noqa: F401
            from PySide6 import QtWebEngineCore  # noqa: F401
            _WEB = True
        except Exception:  # noqa: BLE001
            _WEB = False
    return _WEB


def ohne_svg(h: str) -> str:
    """Für den einfachen Ersatzbrowser: eingebettete SVG-Grafiken und Skripte entfernen."""
    h = re.sub(r"<svg\b.*?</svg>", "", h, flags=re.S | re.I)
    h = re.sub(r"<script\b.*?</script>", "", h, flags=re.S | re.I)
    h = re.sub(r"<style\b.*?</style>", "", h, flags=re.S | re.I)
    return h


def nur_text(h: str) -> str:
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", h, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", _html.unescape(t)).strip()


class Webansicht(QWidget):
    """Einheitliche Hülle um QWebEngineView bzw. QTextBrowser."""
    link = Signal(QUrl)
    geladen = Signal()

    def __init__(self, parent=None, web: bool | None = None, ersatz_css: str = ""):
        super().__init__(parent)
        self.ist_web = verfuegbar() if web is None else web
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self._anker = ""
        self._suchwort = ""
        self._fertig = False
        self._html = ""
        if self.ist_web:
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView
            huelle = self

            class Seite(QWebEnginePage):
                def javaScriptConsoleMessage(self, _stufe, text, _zeile, _quelle):
                    if text.startswith(_MARKE):
                        huelle.link.emit(QUrl(text[len(_MARKE):]))

                def acceptNavigationRequest(self, url, art, haupt):
                    s = url.scheme()
                    if s in ("http", "https", "mailto") and art == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
                        huelle.link.emit(url)
                        return False
                    return True

            self.view = QWebEngineView(self)
            self.view.setPage(Seite(self.view))
            st = self.view.settings()
            st.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            st.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
            self.view.loadFinished.connect(self._nach_laden)
        else:
            self.view = QTextBrowser(self)
            self.view.setOpenLinks(False)
            self.view.setOpenExternalLinks(False)
            self.view.anchorClicked.connect(self._textlink)
            if ersatz_css:
                self.view.document().setDefaultStyleSheet(ersatz_css)
        lay.addWidget(self.view)

    # ------------------------------------------------------------------ Inhalt
    def zeige(self, html: str, basis: Path | None = None, anker: str = "", suchwort: str = "",
              ersatz_html: str | None = None):
        """Zeigt eine ganze HTML-Seite. basis: Ordner für relative Bild-Pfade."""
        self._anker, self._suchwort, self._fertig = anker, suchwort, False
        self._html = html
        if self.ist_web:
            url = QUrl.fromLocalFile(str(basis) + "/") if basis else QUrl("file:///")
            self.view.setHtml(html, url)
        else:
            h = ersatz_html if ersatz_html is not None else ohne_svg(html)
            if basis:
                self.view.setSearchPaths([str(basis)])
            self.view.setHtml(h)
            self._fertig = True
            if anker:
                self.view.scrollToAnchor(anker)
            if suchwort:
                self.view.find(suchwort)
            QTimer.singleShot(0, self.geladen.emit)

    def _nach_laden(self, _ok: bool):
        self._fertig = True
        if self._anker:
            self.scrolle_zu(self._anker)
        if self._suchwort:
            self.finde(self._suchwort)
        self.geladen.emit()

    def scrolle_zu(self, anker: str):
        if self.ist_web:
            a = anker.replace("\\", "\\\\").replace("'", "\\'")
            self.view.page().runJavaScript(
                f"(function(){{var e=document.getElementById('{a}')||document.getElementsByName('{a}')[0];"
                "if(e){e.scrollIntoView({behavior:'instant',block:'start'});}})()")
        else:
            self.view.scrollToAnchor(anker)

    def finde(self, text: str):
        if self.ist_web:
            self.view.findText(text)
        else:
            self.view.find(text)

    def js(self, code: str, rueckruf=None):
        """JavaScript ausführen (nur WebEngine; im Ersatzbrowser ohne Wirkung)."""
        if self.ist_web:
            if rueckruf is None:
                self.view.page().runJavaScript(code)
            else:
                self.view.page().runJavaScript(code, 0, rueckruf)

    def fertig(self) -> bool:
        return self._fertig

    def text(self) -> str:
        """Sichtbarer Text (für Tests)."""
        if self.ist_web:
            return nur_text(self._html)
        return self.view.toPlainText()

    def bild(self):
        return self.view.grab()

    def _textlink(self, url: QUrl):
        s = url.toString()
        if s.startswith("#"):
            self.view.scrollToAnchor(s[1:])
            return
        self.link.emit(url)


def warte_geladen(w: Webansicht, ms: int = 15000) -> bool:
    """Für Tests/Screenshots: Ereignisse verarbeiten, bis die Seite geladen ist."""
    from PySide6.QtCore import QElapsedTimer
    from PySide6.QtWidgets import QApplication
    t = QElapsedTimer(); t.start()
    while not w.fertig() and t.elapsed() < ms:
        QApplication.processEvents()
    return w.fertig()
