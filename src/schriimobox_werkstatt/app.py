"""Hauptfenster der Schriimobox-Werkstatt."""
from __future__ import annotations
import importlib
import sys
import traceback

from PySide6.QtCore import Qt, QSize, QTranslator, QLibraryInfo, QLocale, QLoggingCategory
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QStackedWidget, QVBoxLayout, QWidget)

from . import __version__, config
from .seiten import REIHENFOLGE
from . import stil
from .stil import FARBEN, STIL, logo, symbol


class Fehlerseite(QWidget):
    def __init__(self, name, text):
        super().__init__()
        self.TITEL = name
        l = QVBoxLayout(self)
        lab = QLabel(f"<h2>Seite „{name}“ konnte nicht geladen werden</h2><pre>{text}</pre>")
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l.addWidget(lab); l.addStretch()


class Hauptfenster(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Schriimobox-Werkstatt {__version__}")
        self.setWindowIcon(symbol("app"))
        self.resize(1280, 820)
        zentrum = QWidget(); h = QHBoxLayout(zentrum); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        leiste = self._seitenleiste()
        self.stapel = QStackedWidget()
        h.addWidget(leiste); h.addWidget(self.stapel, 1)
        self.setCentralWidget(zentrum)
        self.seiten = {}
        for name in REIHENFOLGE:
            try:
                mod = importlib.import_module(f".seiten.{name}", __package__)
                s = mod.Seite(self)
            except Exception:
                s = Fehlerseite(name, traceback.format_exc())
            self.seiten[name] = s
            self._seite_einpassen(s)
            it = QListWidgetItem(symbol(getattr(s, "SYMBOL", ""), FARBEN["leiste_text"], FARBEN["auf_bambus"]),
                                 getattr(s, "TITEL", name))
            it.setToolTip(getattr(s, "KURZ", ""))
            it.setData(Qt.UserRole, name)
            self.liste.addItem(it)
            self.stapel.addWidget(s)
        self.liste.currentRowChanged.connect(self._wechsel)
        start = config.aktuell().zuletzt_seite
        self.liste.setCurrentRow(REIHENFOLGE.index(start) if start in REIHENFOLGE else 0)
        self.statusBar().showMessage("Bereit")

    def _seitenleiste(self) -> QFrame:
        """Dunkelgrüne Leiste links: Logo, drei Tasten-Punkte, Seiten, Version."""
        leiste = QFrame(); leiste.setObjectName("leiste"); leiste.setFixedWidth(220)
        v = QVBoxLayout(leiste); v.setContentsMargins(0, 26, 0, 14); v.setSpacing(0)
        lg = QLabel(); lg.setObjectName("leiste_logo"); lg.setPixmap(logo(34, FARBEN["bambus_hell"]))
        lg.setAlignment(Qt.AlignCenter); lg.setToolTip("Schriimobox-Werkstatt")
        v.addWidget(lg)
        unter = QLabel("Werkstatt"); unter.setAlignment(Qt.AlignCenter)
        unter.setStyleSheet("font-size: 13px; font-weight: 600; letter-spacing: 1px; color: #b9d39a;")
        v.addSpacing(6); v.addWidget(unter)
        punkte = QLabel(); punkte.setAlignment(Qt.AlignCenter)
        punkte.setText(" ".join(f"<span style='color:{FARBEN[c]}; font-size:15px'>●</span>"
                                for c in ("rot", "gruen", "blau")))
        v.addSpacing(2); v.addWidget(punkte); v.addSpacing(20)
        self.liste = QListWidget(); self.liste.setObjectName("seitenleiste")
        self.liste.setIconSize(QSize(20, 20)); self.liste.setFocusPolicy(Qt.NoFocus)
        self.liste.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.liste.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(self.liste, 1)
        ver = QLabel(f"Version {__version__}"); ver.setObjectName("leiste_version"); ver.setAlignment(Qt.AlignCenter)
        v.addWidget(ver)
        return leiste

    @staticmethod
    def _seite_einpassen(s):
        """Einheitliche Ränder und Seitenkopf-Symbol für jede Seite."""
        lay = s.layout()
        if lay is not None:
            lay.setContentsMargins(24, 22, 24, 14)
        try:
            from PySide6.QtWidgets import QWidget as _W
            kopf = s.findChild(_W, "seitenkopf")
            if kopf is not None:
                stil.kopf_symbol(kopf, getattr(s, "SYMBOL", ""))
        except Exception:
            pass

    def _wechsel(self, i):
        alt = self.stapel.currentWidget()
        if alt is not None and hasattr(alt, "verlassen") and alt is not self.stapel.widget(i):
            try:
                alt.verlassen()
            except Exception:
                pass
        self.stapel.setCurrentIndex(i)
        name = REIHENFOLGE[i]; s = self.seiten[name]
        if hasattr(s, "betreten"):
            try:
                s.betreten()
            except Exception:
                self.status("Fehler: " + traceback.format_exc().splitlines()[-1])
        e = config.aktuell(); e.zuletzt_seite = name; config.speichern(e)

    def closeEvent(self, ereignis):
        """Beim Schließen: laufende Arbeiten (Karte schreiben, Flashen …) nicht still abwürgen."""
        laufend = []
        for s in self.seiten.values():
            if hasattr(s, "beschaeftigt"):
                try:
                    t = s.beschaeftigt()
                except Exception:
                    t = ""
                if t:
                    laufend.append(t)
        if laufend:
            from PySide6.QtWidgets import QMessageBox
            antwort = QMessageBox.warning(
                self, "Noch beschäftigt",
                "Es läuft noch:\n  • " + "\n  • ".join(laufend) +
                "\n\nWirklich beenden? Das bricht die Arbeit ab (z. B. halb beschriebene SD-Karte).",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if antwort != QMessageBox.Yes:
                ereignis.ignore()
                return
        for s in self.seiten.values():
            for m in ("speichern_jetzt", "abbrechen_fuer_ende"):
                if hasattr(s, m):
                    try:
                        getattr(s, m)()
                    except Exception:
                        pass
        ereignis.accept()

    def gehe_zu(self, name: str):
        if name in REIHENFOLGE:
            self.liste.setCurrentRow(REIHENFOLGE.index(name))

    def status(self, text: str, ms: int = 8000):
        self.statusBar().showMessage(text, ms)


def main():
    QLoggingCategory.setFilterRules("qt.pdf.links=false")  # harmlose Meldungen bei PDF-Links
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)  # nötig für die Web-Ansichten (Anleitung, Platine)
    QApplication.setApplicationName("schriimobox-werkstatt")
    QApplication.setApplicationDisplayName("Schriimobox-Werkstatt")
    QApplication.setDesktopFileName("schriimobox-werkstatt")
    app = QApplication(sys.argv)
    # Qt-eigene Texte (Abbrechen, Öffnen ...) auf Deutsch
    app._uebersetzer = []
    pfad = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    for name in ("qtbase", "qt"):
        t = QTranslator(app)
        if t.load(QLocale("de_DE"), name, "_", pfad):
            app.installTranslator(t); app._uebersetzer.append(t)
    stil.einrichten(app)
    config.laden()
    f = Hauptfenster(); f.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
