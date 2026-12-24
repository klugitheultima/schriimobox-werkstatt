"""Seite „SD-Karte“: Übersicht, neue Inhalte aufbereiten und einsortieren, Karte beschreiben.

Die eigentliche Arbeit macht das Paket `medien` (ohne Qt). Diese Seite zeigt nur an,
fragt nach und lässt alles Langsame im Hintergrund laufen.
"""
from __future__ import annotations
import subprocess
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar,
                               QPushButton, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .. import config, werkzeuge
from ..medien import analyse as an, karte, plan as planmod, umwandeln as uw, zwischenspeicher as zs
from ..prozess import Protokoll
from ..stil import fehler, frage, titel

AMPEL_FARBE = {"gruen": "#2e8540", "gelb": "#e0a800", "rot": "#c62828", "": "#c2c9b8"}
AMPEL_TEXT = {"gruen": "passt", "gelb": "besser aufbereiten", "rot": "muss umgewandelt werden", "": "nicht geprüft"}


def _punkt(farbe: str) -> QIcon:
    pm = QPixmap(14, 14); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(farbe)); p.setPen(QColor(farbe).darker(130)); p.drawEllipse(1, 1, 12, 12); p.end()
    return QIcon(pm)


def _zeit(s: float | None) -> str:
    if not s:
        return ""
    s = int(round(s)); h, r = divmod(s, 3600); m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _komma(x, fmt="{:.1f}") -> str:
    return "" if x is None else fmt.format(x).replace(".", ",")


def ziel_schluessel(modus: str, nr: int | None) -> str:
    """Ziel eines Eintrags als Text für die Auswahlliste (Tupel findet QComboBox.findData nicht)."""
    return f"{modus}:{nr or ''}"


def ziel_aus_schluessel(text) -> tuple[str, int | None] | None:
    if not isinstance(text, str) or ":" not in text:
        return None
    modus, nr = text.split(":", 1)
    if modus not in zs.MODI:
        return None
    try:
        return modus, (int(nr) if nr else None)
    except ValueError:
        return None


def _knopf(text: str, rolle: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if rolle:
        b.setProperty("rolle", rolle)
    if tip:
        b.setToolTip(tip)
    return b


def _hinweis(text: str) -> QLabel:
    l = QLabel(text); l.setProperty("rolle", "hinweis"); l.setWordWrap(True)
    return l


# ------------------------------------------------------------------ Hintergrundarbeit
class _Bote(QObject):
    nachricht = Signal(object)    # (rückruf, wert) – wird im Hauptthread ausgeführt


class _Aufgabe(QRunnable):
    """Führt fn(aufgabe) in einem Hintergrund-Thread aus. Rückmeldungen gehen über den Boten
    in den Hauptthread (Fenster friert nicht ein)."""
    def __init__(self, bote: _Bote, fn, fortschritt, fertig, fehlschlag):
        super().__init__()
        self.bote = bote; self.fn = fn
        self.rueck = {"fort": fortschritt, "fertig": fertig, "fehler": fehlschlag}
        self.abbruch = threading.Event()

    def melden(self, *wert):
        self.bote.nachricht.emit((self, "fort", wert))

    def text(self, t: str):
        self.bote.nachricht.emit((self, "protokoll", t))

    def run(self):
        try:
            r = self.fn(self)
            self.bote.nachricht.emit((self, "fertig", r))
        except InterruptedError:
            self.bote.nachricht.emit((self, "fehler", "Abgebrochen."))
        except Exception as e:   # noqa: BLE001
            self.bote.nachricht.emit((self, "protokoll", traceback.format_exc()))
            self.bote.nachricht.emit((self, "fehler", str(e) or e.__class__.__name__))


# ------------------------------------------------------------------ Listen mit Drag & Drop
class _DateiListe(QTreeWidget):
    """Dateien eines Eintrags: Reihenfolge per Ziehen, Dateien von außen hineinziehen."""
    dateien_gezogen = Signal(list)
    umsortiert = Signal()

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True); self.setAcceptDrops(True); self.setDropIndicatorShown(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setRootIsDecorated(False); self.setUniformRowHeights(True)
        self.invisibleRootItem().setFlags(self.invisibleRootItem().flags() | Qt.ItemIsDropEnabled)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls() and ev.source() is None:
            ev.acceptProposedAction()
        else:
            super().dragEnterEvent(ev)

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls() and ev.source() is None:
            ev.acceptProposedAction()
        else:
            super().dragMoveEvent(ev)

    def dropEvent(self, ev):
        if ev.mimeData().hasUrls() and ev.source() is None:
            pfade = [Path(u.toLocalFile()) for u in ev.mimeData().urls() if u.isLocalFile()]
            ev.acceptProposedAction()
            if pfade:
                self.dateien_gezogen.emit(pfade)
            return
        super().dropEvent(ev)
        self.umsortiert.emit()


class _EintragListe(QListWidget):
    dateien_gezogen = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        pfade = [Path(u.toLocalFile()) for u in ev.mimeData().urls() if u.isLocalFile()]
        ev.acceptProposedAction()
        if pfade:
            self.dateien_gezogen.emit(pfade)


# ------------------------------------------------------------------ Seite
class Seite(QWidget):
    TITEL = "SD-Karte"
    SYMBOL = "sd"
    KURZ = "Musik und Hörspiele hinzufügen, aufbereiten und auf die SD-Karte schreiben"

    def __init__(self, fenster=None):
        super().__init__()
        self.fenster = fenster
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.bote = _Bote(self)
        self.bote.nachricht.connect(self._nachricht)
        self._aufgabe_text = ""
        self.aufgabe: _Aufgabe | None = None
        self.eintrag: zs.Eintrag | None = None
        self.geraete: list[karte.Geraet] = []
        self._fuellt = False

        v = QVBoxLayout(self); v.setContentsMargins(18, 14, 18, 10)
        v.addWidget(titel("SD-Karte", "Hier kommen neue Lieder und Hörspiele auf die Box: erst in den "
                          "Zwischenspeicher, dann prüfen und aufbereiten, dann einsortieren und auf die Karte schreiben. "
                          "Vorhandene Ordner- und Dateinummern werden nie verändert, damit alle Karten gültig bleiben."))
        self.banner = QFrame(); self.banner.setProperty("rolle", "karte_hinweis")
        bl = QHBoxLayout(self.banner)
        self.banner_text = QLabel(); self.banner_text.setWordWrap(True); bl.addWidget(self.banner_text, 1)
        b = _knopf("Zu den Einstellungen"); b.clicked.connect(lambda: self.fenster and self.fenster.gehe_zu("einstellungen"))
        bl.addWidget(b)
        v.addWidget(self.banner)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._tab_uebersicht(), "Übersicht")
        self.tabs.addTab(self._tab_neu(), "Neue Inhalte")
        self.tabs.addTab(self._tab_format(), "Zielformat")
        self.tabs.addTab(self._tab_karte(), "Auf SD-Karte schreiben")
        v.addWidget(self.tabs, 1)

        leiste = QHBoxLayout()
        self.lauf_text = QLabel("")
        self.balken = QProgressBar(); self.balken.setMaximumWidth(360); self.balken.setVisible(False)
        self.b_abbruch = _knopf("Abbrechen"); self.b_abbruch.setVisible(False)
        self.b_abbruch.clicked.connect(self._abbrechen)
        leiste.addWidget(self.lauf_text, 1); leiste.addWidget(self.balken); leiste.addWidget(self.b_abbruch)
        v.addLayout(leiste)
        self.protokoll = Protokoll(); self.protokoll.setMaximumHeight(130)
        v.addWidget(self.protokoll)
        self._planfehler = ""
        try:
            self.betreten()
        except Exception:   # noqa: BLE001 – Seite soll trotzdem erscheinen
            self.protokoll.zeile(traceback.format_exc())
            self.banner_text.setText("Beim Laden ist ein Fehler aufgetreten (siehe Protokoll unten).")
            self.banner.setVisible(True)

    # ================================================================ Grundlagen
    def _e(self):
        return config.aktuell()

    def _sd(self) -> Path | None:
        return self._e().pfad_sd_quelle

    def _planpfad(self) -> Path | None:
        return self._e().pfad_kartenplan

    def _plan(self) -> list[dict]:
        """Plan zum Anzeigen. Ist er kaputt, wird [] gezeigt und oben gewarnt; geschrieben wird
        dann nichts (zs.uebernehmen liest den Plan selbst und bricht ab)."""
        try:
            plan = planmod.laden(self._planpfad())
            self._planfehler = ""
            return plan
        except (OSError, ValueError) as ex:
            if str(ex) != self._planfehler:
                self.protokoll.zeile(f"Kartenplan (plan.json) nicht lesbar: {ex}")
            self._planfehler = str(ex)
            return []

    def _zw(self) -> Path | None:
        e = self._e()
        if not (e.projekt or e.sd_quelle):
            return None
        try:
            return e.pfad_zwischenspeicher
        except OSError:
            return None

    def _zf(self) -> uw.Zielformat:
        return uw.Zielformat.aus_dict(self._e().audio)

    def status(self, text: str):
        self.protokoll.zeile(text)
        if self.fenster is not None and hasattr(self.fenster, "status"):
            self.fenster.status(text)

    def betreten(self):
        if self.aufgabe is not None:
            # Während etwas läuft nichts neu laden – sonst gehen die Ergebnisse verloren
            return
        sd = self._sd()
        fehlt = []
        if not sd:
            fehlt.append("Es ist noch kein Projektordner eingestellt.")
        elif not sd.is_dir():
            fehlt.append(f"Der Kartenordner (SD-Quelle) „{sd}“ wurde nicht gefunden.")
        if sd and self._zw() is None:
            fehlt.append("Der Zwischenspeicher im Projektordner lässt sich nicht anlegen "
                         "(Projektordner vorhanden und beschreibbar?).")
        self._plan()
        if self._planfehler:
            fehlt.append(f"Der Kartenplan (plan.json) ist fehlerhaft: {self._planfehler}<br>"
                         "Solange das so ist, wird nichts übernommen.")
        for w in ("ffmpeg", "ffprobe"):
            if not werkzeuge.finden(w):
                fehlt.append(f"Programm „{w}“ fehlt: {werkzeuge.HINWEISE[w]}")
        self.banner_text.setText("<br>".join(fehlt))
        self.banner.setVisible(bool(fehlt))
        self._format_laden()
        self.uebersicht_laden()
        self.eintraege_laden()
        self._quelle_info()

    def beschaeftigt(self) -> str:
        """Leer, wenn nichts läuft; sonst kurze Beschreibung (fürs Nachfragen beim Schließen)."""
        return self._aufgabe_text if self.aufgabe is not None else ""

    def abbrechen_fuer_ende(self):
        """Beim Schließen: laufende Aufgabe abbrechen und höchstens 10 s warten."""
        if self.aufgabe is not None:
            self.aufgabe.abbruch.set()
        self.pool.waitForDone(10000)

    def _laeuft(self) -> bool:
        if self.aufgabe is not None:
            fehler(self, "Es läuft gerade schon etwas. Bitte warten oder abbrechen.")
            return True
        return False

    def _starten(self, text: str, fn, fortschritt=None, fertig=None, fehlschlag=None, kurz: str = ""):
        if self._laeuft():
            return
        self._aufgabe_text = kurz or text.rstrip(" …")
        a = _Aufgabe(self.bote, fn, fortschritt or self._fort_standard, fertig or (lambda r: None),
                     fehlschlag or self._fehler_standard)
        self.aufgabe = a
        self.lauf_text.setText(text); self.protokoll.zeile(text)
        self.balken.setRange(0, 0); self.balken.setVisible(True); self.b_abbruch.setVisible(True)
        self._sperren(True)
        self.pool.start(a)

    def _nachricht(self, paket):
        aufgabe, art, wert = paket
        if art == "protokoll":
            self.protokoll.zeile(str(wert)); return
        if art in ("fertig", "fehler") and aufgabe is self.aufgabe:
            self.aufgabe = None
            self.balken.setVisible(False); self.b_abbruch.setVisible(False); self.lauf_text.setText("")
            self._sperren(False)
        try:
            if art == "fort":
                if aufgabe is self.aufgabe:
                    aufgabe.rueck["fort"](*wert)
            else:
                aufgabe.rueck[art](wert)
        except Exception:   # noqa: BLE001
            self.protokoll.zeile(traceback.format_exc())

    def _fort_standard(self, i, n, name=""):
        self.balken.setRange(0, max(1, n)); self.balken.setValue(i)
        if name:
            self.lauf_text.setText(f"{i}/{n}  {name}")

    def _fehler_standard(self, text):
        self.status("Fehler: " + text.splitlines()[0] if text else "Fehler")
        fehler(self, text)

    def _abbrechen(self):
        if self.aufgabe:
            self.aufgabe.abbruch.set()
            self.lauf_text.setText("Wird abgebrochen …")

    def _sperren(self, an: bool):
        for w in self._sperrbar + self._karte_sperrbar + self._format_sperrbar:
            w.setEnabled(not an)
        if not an:
            self._felder_fuellen()

    # ================================================================ Tab Übersicht
    def _tab_uebersicht(self) -> QWidget:
        w = QWidget(); v = QVBoxLayout(w)
        self.ue_info = QLabel(); self.ue_info.setWordWrap(True); v.addWidget(self.ue_info)
        self.ue_baum = QTreeWidget()
        self.ue_baum.setHeaderLabels(["Ordner", "Name", "Art", "Dateien", "Größe", "Folgen auf der Karte"])
        self.ue_baum.setAlternatingRowColors(True)
        self.ue_baum.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.ue_baum.setSelectionMode(QAbstractItemView.SingleSelection)
        self.ue_baum.itemDoubleClicked.connect(lambda *_: self._ordner_oeffnen())
        v.addWidget(self.ue_baum, 1)
        h = QHBoxLayout()
        b1 = _knopf("Aktualisieren"); b1.clicked.connect(self.uebersicht_laden)
        b2 = _knopf("Im Dateimanager öffnen"); b2.clicked.connect(self._ordner_oeffnen)
        self.b_anhaengen = _knopf("Etwas hinten anhängen …", tip="Neue Folgen/Lieder HINTEN an den gewählten Ordner")
        self.b_anhaengen.clicked.connect(lambda: self._eintrag_fuer_ordner("anhaengen"))
        self.b_tausch = _knopf("Tauschordner neu befüllen …", tip="Inhalt eines Tauschordners (Musik 1/2/3) ersetzen")
        self.b_tausch.clicked.connect(lambda: self._eintrag_fuer_ordner("tausch"))
        self.b_neuauf = _knopf("Ordner neu aufbereiten …",
                               tip="Vorhandene Dateien erneut ins Zielformat bringen (Namen und Nummern bleiben)")
        self.b_neuauf.clicked.connect(lambda: self._eintrag_fuer_ordner("aufbereiten"))
        for b in (b1, b2, self.b_anhaengen, self.b_tausch, self.b_neuauf):
            h.addWidget(b)
        h.addStretch(); v.addLayout(h)
        return w

    def uebersicht_laden(self):
        sd = self._sd(); plan = self._plan()
        infos = planmod.uebersicht(sd if sd and sd.is_dir() else None, plan)
        self.ue_baum.clear()
        for i in infos:
            art = "System" if i.art == "system" else planmod.ART_TEXT.get(i.art, i.art)
            if not i.vorhanden:
                gr = "fehlt in der SD-Quelle"
            else:
                gr = planmod.lesbar_groesse(i.groesse)
            folgen = ""
            if i.episoden:
                folgen = f"{i.episoden_auf_karte} von {len(i.episoden)}"
            it = QTreeWidgetItem([i.name, i.titel, art, str(i.dateien) if i.vorhanden else "–", gr, folgen])
            it.setData(0, Qt.UserRole, i.nr)
            it.setTextAlignment(3, Qt.AlignRight | Qt.AlignVCenter)
            if i.vorhanden and i.dateien == 0 and i.nr:
                it.setToolTip(1, "Leerer Platzhalter: bleibt absichtlich, damit die anderen Ordner ihre Nummer behalten.")
                it.setForeground(1, QBrush(QColor("#888")))
                it.setText(1, i.titel + "  (leer – Platzhalter)")
            if not i.vorhanden:
                it.setForeground(4, QBrush(QColor("#c62828")))
            for ep in i.episoden:
                von, bis = ep.get("von"), ep.get("bis")
                bereich = f"Datei {von:03d}" if von == bis else f"Datei {von:03d}–{bis:03d}"
                k = QTreeWidgetItem(["", ep.get("titel", ""), bereich, "", "",
                                     "✓ auf der Karte" if ep.get("auf_karte", True) else "– nur in der Sammlung"])
                if not ep.get("auf_karte", True):
                    for c in range(6):
                        k.setForeground(c, QBrush(QColor("#999")))
                k.setData(0, Qt.UserRole, i.nr)
                it.addChild(k)
            self.ue_baum.addTopLevelItem(it)
        for c in (0, 2, 3, 4, 5):
            self.ue_baum.resizeColumnToContents(c)
        n, g = planmod.gesamt(infos)
        teile = [f"<b>SD-Quelle:</b> {sd or '(nicht eingestellt)'}",
                 f"<b>Inhalt:</b> {n} Dateien, {planmod.lesbar_groesse(g)}"]
        if sd and sd.is_dir():
            nx = planmod.naechster_freier_ordner(sd, plan)
            teile.append(f"<b>Nächster freier Ordner:</b> {nx:02d}" if nx else "<b>Alle 99 Ordner belegt</b>")
            sp = planmod.speicherplatz(sd)
            if sp:
                teile.append(f"Platz auf der Festplatte: {planmod.lesbar_groesse(sp[0])} frei von "
                             f"{planmod.lesbar_groesse(sp[1])}")
        warn = []
        if n > planmod.VIELE_DATEIEN:
            warn.append(f"Sehr viele Dateien ({n}): Der MP3-Player startet dann langsam (gut sind ~1100).")
        if g > planmod.GRENZE_32GB:
            warn.append("Mehr als 32 GB: Der MP3-Player kann offiziell nur Karten bis 32 GB.")
        txt = " &nbsp;·&nbsp; ".join(teile)
        if warn:
            txt += "<br><span style='color:#c62828'><b>Achtung:</b> " + " ".join(warn) + "</span>"
        self.ue_info.setText(txt)

    def _gewaehlter_ordner(self) -> int | None:
        it = self.ue_baum.currentItem()
        return it.data(0, Qt.UserRole) if it else None

    def _ordner_oeffnen(self):
        sd = self._sd()
        if not sd:
            return
        it = self.ue_baum.currentItem()
        p = sd
        if it:
            name = (it.parent() or it).text(0)
            if (sd / name).is_dir():
                p = sd / name
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _eintrag_fuer_ordner(self, modus: str):
        zw = self._zw(); sd = self._sd()
        if not zw or not sd or not sd.is_dir():
            fehler(self, "Bitte zuerst den Projektordner in den Einstellungen wählen."); return
        nr = self._gewaehlter_ordner()
        plan = self._plan()
        if not nr:
            fehler(self, "Bitte oben einen Nummernordner (01–99) auswählen."); return
        o = planmod.ordner_im_plan(plan, nr)
        name = planmod.anzeigename(o) or f"Ordner {nr:02d}"
        if modus == "tausch" and not planmod.ist_tauschordner(o):
            if not frage(self, "Kein Tauschordner",
                         f"Ordner {nr:02d} „{name}“ ist im Kartenplan NICHT als Tauschordner markiert.\n\n"
                         "Wenn sein Inhalt ersetzt wird, spielen Karten mit „Einzel“ oder „Von–bis“ auf "
                         "diesen Ordner danach etwas anderes.\n\nTrotzdem den Inhalt ersetzen?"):
                return
        if modus == "aufbereiten":
            if not frage(self, "Ordner neu aufbereiten",
                         f"Die Dateien aus Ordner {nr:02d} „{name}“ werden zuerst in den Zwischenspeicher KOPIERT. "
                         "Dort kannst du sie prüfen und umwandeln.\n\nErst beim Übernehmen werden die alten Dateien "
                         "ersetzt (sie werden vorher gesichert). Namen und Nummern bleiben gleich.\n\nWeiter?"):
                return
            self._starten(f"Kopiere Ordner {nr:02d} in den Zwischenspeicher …",
                          lambda a: zs.aus_ordner_aufbereiten(zw, sd, nr, plan, a.melden, a.abbruch),
                          fertig=self._nach_neuem_eintrag)
            return
        art = (o or {}).get("art", "album")
        e = zs.neu(zw, (o or {}).get("inhalt", "") if modus == "tausch" else name,
                   art if art in zs.ARTEN else "album", modus, nr,
                   pegel="einzeln" if modus == "tausch" else None)
        if modus == "tausch":
            e.daten["name"] = ""
            e.speichern()
        self._nach_neuem_eintrag(e)
        self.status(f"Neuer Eintrag: {zs.MODI[modus]} {nr:02d}. Jetzt Dateien hineinziehen oder hinzufügen.")

    def _nach_neuem_eintrag(self, e):
        self.eintraege_laden(e.id)
        self.tabs.setCurrentIndex(1)

    # ================================================================ Tab Neue Inhalte
    def _tab_neu(self) -> QWidget:
        w = QWidget(); h = QHBoxLayout(w)
        sp = QSplitter(); h.addWidget(sp)
        links = QWidget(); lv = QVBoxLayout(links); lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("<b>Zwischenspeicher</b>"))
        lv.addWidget(_hinweis("Jeder Eintrag wird ein neuer Ordner oder eine Ergänzung. "
                              "Dateien oder Ordner einfach hierher ziehen."))
        self.liste = _EintragListe()
        self.liste.currentItemChanged.connect(lambda *_: self._eintrag_waehlen())
        self.liste.dateien_gezogen.connect(lambda p: self._dateien_rein(p, neu=True))
        lv.addWidget(self.liste, 1)
        hl = QHBoxLayout()
        b_neu = _knopf("Neuer Eintrag"); b_neu.clicked.connect(self._neuer_eintrag)
        b_weg = _knopf("Eintrag löschen"); b_weg.clicked.connect(self._eintrag_loeschen)
        hl.addWidget(b_neu); hl.addWidget(b_weg); lv.addLayout(hl)
        sp.addWidget(links)

        rechts = QWidget(); rv = QVBoxLayout(rechts); rv.setContentsMargins(6, 0, 0, 0)
        form = self._form = QFormLayout()
        self.f_name = QLineEdit(); self.f_name.setPlaceholderText("z. B. „Die Mondbären – Lieder zur Nacht“")
        self.f_name.editingFinished.connect(self._eintrag_felder)
        self.f_art = QComboBox()
        for k, t in zs.ARTEN.items():
            self.f_art.addItem(t, k)
        self.f_art.currentIndexChanged.connect(self._eintrag_felder)
        self.f_ziel = QComboBox(); self.f_ziel.currentIndexChanged.connect(self._eintrag_felder)
        self.f_pegel = QComboBox()
        self.f_pegel.addItem("Jede Datei einzeln angleichen (Hörspiele, gemischte Musik)", "einzeln")
        self.f_pegel.addItem("Alle gemeinsam angleichen (ein Album: Lieder bleiben zueinander passend)", "gemeinsam")
        self.f_pegel.currentIndexChanged.connect(self._eintrag_felder)
        self.f_folgen = QComboBox()
        self.f_folgen.addItem("Eine Folge = ein Quellordner (mehrteilige Folgen)", "ordner")
        self.f_folgen.addItem("Eine Folge = eine Datei", "datei")
        self.f_folgen.currentIndexChanged.connect(self._eintrag_felder)
        form.addRow("Name:", self.f_name); form.addRow("Art:", self.f_art); form.addRow("Ziel:", self.f_ziel)
        form.addRow("Lautstärke:", self.f_pegel); form.addRow("Folgen:", self.f_folgen)
        rv.addLayout(form)

        self.tabelle = _DateiListe()
        self.tabelle.setHeaderLabels(["Nr.", "Titel", "Ampel", "Stand", "Format", "kbit/s",
                                      "Bitrate", "kHz", "Kanäle", "Länge", "Tags/Cover", "LUFS", "Spitze", "Hinweise"])
        self.tabelle.headerItem().setToolTip(1, "Doppelklick ändert den Titel (wird Teil des Dateinamens)")
        self.tabelle.headerItem().setToolTip(0, "Diese Nummer bekommt die Datei im Ordner. Reihenfolge per Ziehen ändern.")
        self.tabelle.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tabelle.itemDoubleClicked.connect(self._titel_bearbeiten)
        self.tabelle.itemChanged.connect(self._titel_geaendert)
        self.tabelle.dateien_gezogen.connect(lambda p: self._dateien_rein(p, neu=self.eintrag is None))
        self.tabelle.umsortiert.connect(self._umsortiert)
        rv.addWidget(self.tabelle, 1)
        self.vorschau_text = _hinweis(""); rv.addWidget(self.vorschau_text)

        hb = QHBoxLayout()
        self.b_dateien = _knopf("Dateien hinzufügen …"); self.b_dateien.clicked.connect(self._dateien_dialog)
        self.b_ordner = _knopf("Ordner hinzufügen …"); self.b_ordner.clicked.connect(self._ordner_dialog)
        self.b_entf = _knopf("Entfernen"); self.b_entf.clicked.connect(self._dateien_entfernen)
        self.b_pruefen = _knopf("Prüfen", tip="Format, Bitrate, Lautheit … jeder Datei messen")
        self.b_pruefen.clicked.connect(self._pruefen)
        self.b_wandeln = _knopf("Umwandeln", tip="Alle (oder die markierten) Dateien ins Zielformat bringen")
        self.b_wandeln.clicked.connect(self._umwandeln)
        self.b_ueber = _knopf("In die SD-Quelle übernehmen", "haupt")
        self.b_ueber.clicked.connect(self._uebernehmen)
        for b in (self.b_dateien, self.b_ordner, self.b_entf):
            hb.addWidget(b)
        hb.addStretch()
        for b in (self.b_pruefen, self.b_wandeln, self.b_ueber):
            hb.addWidget(b)
        rv.addLayout(hb)
        sp.addWidget(rechts)
        sp.setStretchFactor(1, 3); sp.setSizes([260, 900])
        self._sperrbar = [self.liste, b_neu, b_weg, self.f_name, self.f_art, self.f_ziel, self.f_pegel,
                          self.f_folgen, self.tabelle, self.b_dateien, self.b_ordner, self.b_entf, self.b_pruefen,
                          self.b_wandeln, self.b_ueber]
        return w

    def eintraege_laden(self, waehle: str | None = None):
        zw = self._zw()
        alt = waehle or (self.eintrag.id if self.eintrag else None)
        self.liste.blockSignals(True); self.liste.clear()
        for e in (zs.eintraege(zw) if zw else []):
            it = QListWidgetItem(e.beschreibung()); it.setData(Qt.UserRole, e.id)
            if e.daten.get("uebernommen"):
                it.setForeground(QBrush(QColor("#888"))); it.setText("✓ " + e.beschreibung())
            self.liste.addItem(it)
            if e.id == alt:
                self.liste.setCurrentItem(it)
        self.liste.blockSignals(False)
        self._eintrag_waehlen()

    def _eintrag_waehlen(self):
        it = self.liste.currentItem(); zw = self._zw()
        self.eintrag = None
        if it and zw and (zw / it.data(Qt.UserRole) / "eintrag.json").is_file():
            try:
                self.eintrag = zs.Eintrag.laden(zw / it.data(Qt.UserRole))
            except (OSError, ValueError):
                self.eintrag = None
        self._felder_fuellen(); self._tabelle_fuellen()

    def _felder_fuellen(self):
        e = self.eintrag; self._fuellt = True
        try:
            for w in (self.f_name, self.f_art, self.f_ziel, self.f_pegel, self.f_folgen):
                w.setEnabled(e is not None and self.aufgabe is None and not e.gesperrt)
            self.f_ziel.clear()
            if e is None:
                self.f_name.setText(""); return
            self.f_name.setText(e.name)
            self.f_art.setCurrentIndex(max(0, self.f_art.findData(e.art)))
            self.f_pegel.setCurrentIndex(max(0, self.f_pegel.findData(e.pegel)))
            self.f_folgen.setCurrentIndex(max(0, self.f_folgen.findData(e.folgen_je)))
            self.f_folgen.setVisible(e.art == "serie")
            lab = self._form.labelForField(self.f_folgen)
            if lab:
                lab.setVisible(e.art == "serie")
            sd = self._sd(); plan = self._plan()
            if e.modus == "aufbereiten" or e.gesperrt:
                if e.gesperrt and e.modus != "aufbereiten":
                    self.f_ziel.addItem(f"Schon übernommen in Ordner {e.daten['uebernommen'].get('nr', 0):02d}",
                                        ziel_schluessel(e.modus, e.nr))
                    self.f_ziel.setEnabled(False)
                    return
                self.f_ziel.addItem(f"Ordner {e.nr:02d} neu aufbereiten (Namen bleiben gleich)", ziel_schluessel("aufbereiten", e.nr))
                self.f_ziel.setEnabled(False)
            else:
                nx = planmod.naechster_freier_ordner(sd, plan) if sd and sd.is_dir() else None
                self.f_ziel.addItem(f"Neuer Ordner (nächster freier: {nx:02d})" if nx else "Neuer Ordner", ziel_schluessel("neu", None))
                for i in planmod.uebersicht(sd if sd and sd.is_dir() else None, plan):
                    if i.nr and i.vorhanden:
                        self.f_ziel.addItem(f"Hinten an Ordner {i.nr:02d} anhängen – {i.titel}", ziel_schluessel("anhaengen", i.nr))
                for i in planmod.uebersicht(sd if sd and sd.is_dir() else None, plan):
                    if i.nr and i.vorhanden and (i.art == "tausch" or (e.modus == "tausch" and e.nr == i.nr)):
                        self.f_ziel.addItem(f"Inhalt von Ordner {i.nr:02d} ersetzen – {i.titel}", ziel_schluessel("tausch", i.nr))
                schl = ziel_schluessel(e.modus, e.nr if e.modus != "neu" else None)
                idx = self.f_ziel.findData(schl)
                if idx < 0:
                    # Ziel nicht (mehr) in der Liste → trotzdem anzeigen, nie stillschweigend ändern
                    self.f_ziel.addItem(f"{zs.MODI.get(e.modus, e.modus)} {e.nr:02d}  (nicht gefunden)"
                                        if e.nr else zs.MODI.get(e.modus, e.modus), schl)
                    idx = self.f_ziel.count() - 1
                self.f_ziel.setCurrentIndex(idx)
        finally:
            self._fuellt = False

    def _eintrag_felder(self):
        e = self.eintrag
        if self._fuellt or e is None or e.gesperrt or self.aufgabe is not None:
            return
        e.daten["name"] = self.f_name.text().strip()
        alt_art = e.art
        e.daten["art"] = self.f_art.currentData()
        e.daten["pegel"] = self.f_pegel.currentData()
        e.daten["folgen_je"] = self.f_folgen.currentData()
        ziel = ziel_aus_schluessel(self.f_ziel.currentData())
        if ziel and e.modus != "aufbereiten":
            modus, nr = ziel
            if modus == "tausch" and (e.modus, e.nr) != (modus, nr):
                o = planmod.ordner_im_plan(self._plan(), nr)
                if not planmod.ist_tauschordner(o) and not frage(
                        self, "Kein Tauschordner", f"Ordner {nr:02d} ist kein Tauschordner. Inhalt wirklich ersetzen?"):
                    self._felder_fuellen(); return
            e.daten["modus"], e.daten["nr"] = modus, nr
        if alt_art != e.art:
            # Voreinstellung für den Pegel passend zur Art
            e.daten["pegel"] = "gemeinsam" if e.art == "album" and self._zf().album_gemeinsam else "einzeln"
        zs.bewerte_eintrag(e, self._zf())
        e.speichern()
        it = self.liste.currentItem()
        if it:
            it.setText(e.beschreibung())
        self._felder_fuellen(); self._tabelle_fuellen()

    def _tabelle_fuellen(self):
        e = self.eintrag
        self.tabelle.blockSignals(True); self.tabelle.clear()
        try:
            if e is None:
                self.vorschau_text.setText("Links einen Eintrag wählen – oder Dateien/Ordner hierher ziehen, "
                                           "dann wird automatisch ein neuer Eintrag angelegt.")
                return
            v = None
            sd = self._sd()
            if sd and sd.is_dir():
                v = zs.vorschau(e, sd, self._plan())
            for i, d in enumerate(e.dateien):
                fertig = bool(d.get("fertig"))
                a = zs.analyse_von(e, d, fertig) if fertig else zs.analyse_von(e, d)
                if fertig and a is None:
                    a = None
                stand = "aufbereitet" if fertig else "Original"
                if fertig and d.get("gain") is not None:
                    stand += f" ({_komma(d['gain'], '{:+.1f}')} dB)"
                if v and i < len(v.zuordnung) and v.zuordnung[i][2]:
                    nr = v.zuordnung[i][2][:3]
                else:
                    nr = f"{i + 1}"
                ampel = a.ampel if a else ""
                werte = [nr, d.get("titel", ""), AMPEL_TEXT.get(ampel, ampel), stand]
                if a and a.ok:
                    werte += [a.codec or a.format, str(a.bitrate_k or ""),
                              {True: "CBR", False: "VBR", None: "?"}[a.cbr],
                              _komma((a.abtastrate or 0) / 1000, "{:g}") if a.abtastrate else "",
                              {1: "Mono", 2: "Stereo"}.get(a.kanaele, str(a.kanaele or "")),
                              _zeit(a.dauer_s),
                              " ".join(x for x, j in (("Tags", a.tags), ("Cover", a.cover)) if j) or "–",
                              _komma(a.lufs), _komma(a.spitze_dbfs), ", ".join(a.gruende)]
                elif a:
                    werte += [""] * 9 + [a.fehler or ", ".join(a.gruende)]
                else:
                    werte += [Path(d["original"]).suffix.lstrip(".")] + [""] * 8 + ["noch nicht geprüft"]
                it = QTreeWidgetItem(werte)
                it.setData(0, Qt.UserRole, d["id"])
                it.setIcon(2, _punkt(AMPEL_FARBE.get(ampel, "#bbb")))
                it.setToolTip(1, d.get("quelle", ""))
                it.setToolTip(2, "\n".join(a.gruende) if a else "noch nicht geprüft")
                it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsDragEnabled | Qt.ItemIsEditable)
                self.tabelle.addTopLevelItem(it)
            for c in range(self.tabelle.columnCount()):
                self.tabelle.resizeColumnToContents(c)
            self.tabelle.setColumnWidth(1, max(220, min(self.tabelle.columnWidth(1), 380)))
            self.tabelle.setColumnWidth(13, min(self.tabelle.columnWidth(13), 360))
            if e.modus == "aufbereiten":
                self.tabelle.setDragDropMode(QAbstractItemView.DropOnly)
            else:
                self.tabelle.setDragDropMode(QAbstractItemView.DragDrop)
            self.vorschau_text.setText(self._vorschau_text(e, v))
        finally:
            self.tabelle.blockSignals(False)

    def _vorschau_text(self, e, v) -> str:
        if not e.dateien:
            return "Noch keine Dateien. Dateien oder Ordner hierher ziehen oder „Dateien hinzufügen …“."
        if v is None:
            return "SD-Quelle nicht gefunden."
        z = []
        if v.nr:
            if e.modus == "neu":
                z.append(f"Wird Ordner <b>{v.nr:02d}</b>, Dateien 001–{len(e.dateien):03d}.")
            elif e.modus == "anhaengen":
                z.append(f"Kommt hinten an Ordner <b>{v.nr:02d}</b>: Dateien {v.start:03d}–"
                         f"{v.start + len(e.dateien) - 1:03d}. Vorhandenes bleibt, wie es ist.")
            elif e.modus == "tausch":
                z.append(f"Ersetzt den Inhalt von Ordner <b>{v.nr:02d}</b> ({len(v.alte_dateien)} alte Dateien "
                         "werden vorher gesichert).")
            else:
                n = sum(1 for d in e.dateien if d.get("fertig"))
                z.append(f"{n} von {len(e.dateien)} Dateien in Ordner <b>{v.nr:02d}</b> werden durch die "
                         "aufbereitete Fassung ersetzt (gleicher Name, alte Datei wird gesichert).")
        if v.fehler:
            z.append("<span style='color:#c62828'>" + "<br>".join(v.fehler[:4]) + "</span>")
        return " ".join(z[:1]) + ("<br>" + "<br>".join(z[1:]) if len(z) > 1 else "")

    def _titel_bearbeiten(self, it, spalte):
        if (spalte == 1 and self.eintrag and self.eintrag.modus != "aufbereiten" and not self.eintrag.gesperrt
                and self.aufgabe is None):
            self.tabelle.editItem(it, 1)

    def _titel_geaendert(self, it, spalte):
        if spalte != 1 or not self.eintrag:
            return
        d = self.eintrag.datei(it.data(0, Qt.UserRole))
        if d is not None:
            d["titel"] = it.text(1).strip() or d["titel"]
            self.eintrag.speichern()
            self._tabelle_fuellen()

    def _umsortiert(self):
        if not self.eintrag or self.eintrag.gesperrt:
            self._tabelle_fuellen()
            return
        ids = [self.tabelle.topLevelItem(i).data(0, Qt.UserRole) for i in range(self.tabelle.topLevelItemCount())]
        zs.reihenfolge(self.eintrag, ids)
        self._tabelle_fuellen()

    def _neuer_eintrag(self):
        zw = self._zw()
        if not zw:
            fehler(self, "Bitte zuerst den Projektordner in den Einstellungen wählen."); return
        name, ok = QInputDialog.getText(self, "Neuer Eintrag", "Name (Album oder Hörspielserie):")
        if not ok:
            return
        e = zs.neu(zw, name.strip(), "album")
        self.eintraege_laden(e.id)

    def _eintrag_loeschen(self):
        e = self.eintrag
        if not e:
            return
        txt = (f"Eintrag „{e.name}“ aus dem Zwischenspeicher löschen?\n\nGelöscht werden nur die KOPIEN im "
               "Zwischenspeicher. Deine Originaldateien und die SD-Quelle bleiben unverändert.")
        if frage(self, "Eintrag löschen", txt):
            zs.loeschen(e); self.eintrag = None
            self.eintraege_laden()

    def _dateien_dialog(self):
        dat, _ = QFileDialog.getOpenFileNames(self, "Audiodateien wählen", str(Path.home()),
                                              "Audio (" + " ".join("*" + x for x in sorted(an.AUDIO_ENDUNGEN)) + ")")
        if dat:
            self._dateien_rein([Path(d) for d in dat], neu=self.eintrag is None)

    def _ordner_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner wählen (mit Unterordnern)", str(Path.home()))
        if d:
            self._dateien_rein([Path(d)], neu=self.eintrag is None)

    def _dateien_rein(self, pfade: list[Path], neu: bool):
        zw = self._zw()
        if not zw:
            fehler(self, "Bitte zuerst den Projektordner in den Einstellungen wählen."); return
        if self._laeuft():
            return
        if self.eintrag is not None and self.eintrag.gesperrt and not neu:
            neu = True      # übernommene Einträge bleiben, wie sie sind → neuer Eintrag
        if self.eintrag is not None and self.eintrag.modus == "aufbereiten" and not neu:
            fehler(self, "In einen Aufbereiten-Eintrag können keine neuen Dateien. Bitte einen neuen Eintrag anlegen.")
            return
        liste = zs.sammeln(pfade)
        if not liste:
            fehler(self, "Darin wurden keine Audiodateien gefunden."); return
        e = zs.neu(zw, "", "album") if neu else self.eintrag

        def arbeit(a):
            return zs.hinzufuegen(e, pfade, a.melden, a.abbruch)

        def fertig(n):
            self.status(f"{n} Dateien in den Zwischenspeicher kopiert (Originale unverändert). Jetzt wird geprüft …")
            self.eintraege_laden(e.id)
            self._pruefen()

        self._starten(f"Kopiere {len(liste)} Dateien in den Zwischenspeicher …", arbeit, fertig=fertig,
                      fehlschlag=lambda t: (self._fehler_standard(t), self.eintraege_laden(e.id)))

    def _markierte_ids(self) -> list[str]:
        return [it.data(0, Qt.UserRole) for it in self.tabelle.selectedItems()]

    def _dateien_entfernen(self):
        ids = self._markierte_ids()
        if self.eintrag and self.eintrag.gesperrt:
            fehler(self, "Dieser Eintrag ist schon übernommen."); return
        if self.eintrag and ids and frage(self, "Entfernen", f"{len(ids)} Datei(en) aus dem Eintrag entfernen?\n"
                                          "(Nur die Kopie im Zwischenspeicher wird gelöscht.)"):
            zs.entfernen(self.eintrag, ids); self.eintraege_laden(self.eintrag.id)

    def _pruefen(self):
        e = self.eintrag
        if not e or not e.dateien:
            return
        zf = self._zf()
        self._starten("Prüfe Dateien (Lautheit messen dauert etwas) …",
                      lambda a: zs.alle_analysieren(e, zf, a.melden, a.abbruch),
                      fertig=lambda n: (self.status(f"{n} Dateien geprüft."), self.eintraege_laden(e.id)),
                      fehlschlag=lambda t: (self._fehler_standard(t), self.eintraege_laden(e.id)))

    def _umwandeln(self):
        e = self.eintrag
        if not e or not e.dateien:
            return
        if e.gesperrt:
            fehler(self, "Dieser Eintrag ist schon übernommen."); return
        zf = self._zf()
        ids = self._markierte_ids() or None
        if ids and len(ids) == len(e.dateien):
            ids = None
        wieviel = f"{len(ids)} markierte" if ids else f"alle {len(e.dateien)}"
        if not frage(self, "Umwandeln", f"{wieviel} Dateien umwandeln in:\n{zf.beschreibung()}\n\n"
                     "Das passiert im Zwischenspeicher, die Originale bleiben, wie sie sind."):
            return

        def arbeit(a):
            erg = zs.alle_umwandeln(e, zf, a.melden, a.abbruch, nur_ids=ids)
            namen = {str(e.pfad / d["original"]): d.get("titel", "") for d in e.dateien}
            for r in erg:
                a.text(("OK     " if r.ok else "FEHLER ") + f"{r.gain:+.2f} dB  {namen.get(r.quelle, Path(r.quelle).name)}"
                       + ("" if r.ok else f"  {r.meldung}"))
            zs.alle_analysieren(e, zf, None, a.abbruch)
            return erg

        def fertig(erg):
            gut = sum(1 for r in erg if r.ok)
            self.status(f"{gut} von {len(erg)} Dateien umgewandelt.")
            if gut < len(erg):
                fehler(self, f"{len(erg) - gut} Datei(en) ließen sich nicht umwandeln (siehe Protokoll unten).")
            self.eintraege_laden(e.id)

        self._starten("Wandle um …", arbeit, fertig=fertig,
                      fehlschlag=lambda t: (self._fehler_standard(t), self.eintraege_laden(e.id)))

    def _uebernehmen(self):
        e = self.eintrag; sd = self._sd(); pp = self._planpfad()
        if not e:
            return
        if e.gesperrt:
            fehler(self, "Dieser Eintrag ist schon übernommen."); return
        if self._plan() == [] and self._planfehler:
            fehler(self, "Der Kartenplan (plan.json) ist fehlerhaft:\n" + self._planfehler +
                   "\n\nBitte erst reparieren (oder die letzte Sicherung plan.json.bak-… zurückholen)."); return
        if not sd or not sd.is_dir() or not pp:
            fehler(self, "SD-Quelle oder Kartenplan nicht gefunden (Einstellungen)."); return
        if not e.name and e.modus != "aufbereiten":
            fehler(self, "Bitte zuerst einen Namen eingeben."); return
        v = zs.vorschau(e, sd, self._plan())
        if not v.ok:
            fehler(self, "So geht es noch nicht:\n\n" + "\n".join(v.fehler)); return
        z = [self._vorschau_text(e, v).replace("<b>", "").replace("</b>", "").replace("<br>", "\n")]
        if v.hinweise:
            z.append("\nNoch nicht ganz passend (geht trotzdem):\n• " + "\n• ".join(v.hinweise[:8]))
            if len(v.hinweise) > 8:
                z.append(f"… und {len(v.hinweise) - 8} weitere")
        z.append("\nDer Kartenplan (plan.json) wird vorher gesichert. Jetzt übernehmen?")
        if e.modus == "tausch" and not frage(self, "Inhalt ersetzen", f"Der bisherige Inhalt von Ordner {v.nr:02d} "
                                              "wird aus der SD-Quelle in den Zwischenspeicher (_sicherung) verschoben. "
                                              "Weiter?"):
            return
        if not frage(self, "In die SD-Quelle übernehmen", "\n".join(z)):
            return
        cover = self._e().pfad_cover

        def fertig(b):
            t = f"Ordner {b.nr:02d}: {len(b.dateien)} Dateien übernommen."
            if b.cover:
                t += f" {len(b.cover)} Cover gesichert."
            if b.plan_sicherung:
                t += f" Sicherung des Plans: {Path(b.plan_sicherung).name}."
            if b.alt_gesichert:
                t += f" Alte Dateien gesichert in {b.alt_gesichert}."
            self.status(t)
            if frage(self, "Fertig", t + "\n\nDen Eintrag wird nicht mehr gebraucht. Seine Kopien im "
                     "Zwischenspeicher jetzt löschen?"):
                zs.loeschen(e); self.eintrag = None
                self.eintraege_laden()
            else:
                self.eintraege_laden(e.id)
            self.uebersicht_laden(); self._quelle_info()

        self._starten("Übernehme in die SD-Quelle …", lambda a: zs.uebernehmen(e, sd, pp, cover, a.melden),
                      fertig=fertig, fehlschlag=lambda t: (self._fehler_standard(t), self.eintraege_laden(e.id)))

    # ================================================================ Tab Zielformat
    def _tab_format(self) -> QWidget:
        w = QWidget(); v = QVBoxLayout(w)
        v.addWidget(_hinweis("So sollen die Dateien für den MP3-Player (DFPlayer) aussehen. Die Voreinstellung ist "
                             "erprobt: damit startet die Box schnell und alles ist gleich laut."))
        g = QGroupBox("Zielformat"); f = QFormLayout(g)
        self.z_bitrate = QComboBox()
        for b in uw.BITRATEN:
            self.z_bitrate.addItem(f"{b} kbit/s" + ("  (empfohlen)" if b == 128 else ""), b)
        self.z_rate = QComboBox()
        for r in uw.ABTASTRATEN:
            self.z_rate.addItem(f"{r / 1000:g} kHz".replace(".", ",") + ("  (empfohlen)" if r == 44100 else ""), r)
        self.z_kanaele = QComboBox(); self.z_kanaele.addItem("Stereo", 2); self.z_kanaele.addItem("Mono (spart Platz)", 1)
        self.z_lufs = QDoubleSpinBox(); self.z_lufs.setRange(-30, -10); self.z_lufs.setDecimals(1)
        self.z_lufs.setSingleStep(0.5); self.z_lufs.setSuffix(" LUFS")
        self.z_spitze = QDoubleSpinBox(); self.z_spitze.setRange(-6, 0); self.z_spitze.setDecimals(1)
        self.z_spitze.setSingleStep(0.5); self.z_spitze.setSuffix(" dBFS")
        self.z_tags = QCheckBox("Tags und eingebettete Cover entfernen (sonst startet der Player langsam)")
        self.z_album = QCheckBox("Bei Alben alle Lieder gemeinsam angleichen (Voreinstellung für neue Einträge)")
        f.addRow("Bitrate (konstant, CBR):", self.z_bitrate); f.addRow("Abtastrate:", self.z_rate)
        f.addRow("Kanäle:", self.z_kanaele); f.addRow("Lautheit:", self.z_lufs)
        f.addRow("Höchste Spitze:", self.z_spitze); f.addRow("", self.z_tags); f.addRow("", self.z_album)
        v.addWidget(g)
        v.addWidget(_hinweis("Lautheit: −18 LUFS ist eine angenehme, einheitliche Lautstärke (größere Zahl = lauter). "
                             "Spitze: Höhere Ausschläge werden sanft begrenzt, damit nichts verzerrt."))
        h = QHBoxLayout()
        b1 = _knopf("Speichern", "haupt"); b1.clicked.connect(self._format_speichern)
        b2 = _knopf("Voreinstellung"); b2.clicked.connect(lambda: self._format_laden(uw.Zielformat()))
        self.b_format_speichern = b1
        self._format_sperrbar = [b1, b2]
        h.addWidget(b1); h.addWidget(b2); h.addStretch(); v.addLayout(h)
        self.z_info = _hinweis(""); v.addWidget(self.z_info)
        v.addStretch()
        return w

    def _format_laden(self, zf: uw.Zielformat | None = None):
        zf = zf or self._zf()
        for box, wert in ((self.z_bitrate, zf.bitrate_k), (self.z_rate, zf.abtastrate), (self.z_kanaele, zf.kanaele)):
            i = box.findData(wert)
            if i < 0:
                box.addItem(str(wert), wert); i = box.count() - 1
            box.setCurrentIndex(i)
        self.z_lufs.setValue(zf.lufs); self.z_spitze.setValue(zf.spitze_dbfs)
        self.z_tags.setChecked(zf.tags_entfernen); self.z_album.setChecked(zf.album_gemeinsam)
        self.z_info.setText("Gespeichert: " + self._zf().beschreibung())

    def _format_speichern(self):
        if self.aufgabe is not None:
            self._laeuft(); return
        zf = uw.Zielformat(self.z_bitrate.currentData(), self.z_rate.currentData(), self.z_kanaele.currentData(),
                           round(self.z_lufs.value(), 1), round(self.z_spitze.value(), 1), self.z_tags.isChecked(),
                           self.z_album.isChecked())
        e = config.aktuell(); e.audio.update(zf.als_dict()); config.speichern(e)
        self.z_info.setText("Gespeichert: " + zf.beschreibung())
        self.status("Zielformat gespeichert.")
        if self.eintrag:
            zs.bewerte_eintrag(self.eintrag, zf); self.eintrag.speichern(); self._tabelle_fuellen()

    # ================================================================ Tab SD-Karte
    def _tab_karte(self) -> QWidget:
        w = QWidget(); v = QVBoxLayout(w)
        self.k_quelle = QLabel(); self.k_quelle.setWordWrap(True); v.addWidget(self.k_quelle)
        v.addWidget(_hinweis("Der MP3-Player findet Dateien in der Reihenfolge, in der sie auf die Karte geschrieben "
                             "wurden. Darum wird die Karte am besten frisch formatiert und dann Ordner für Ordner "
                             "beschrieben: mp3, advert, 01, 02 … Auf der Karte heißen die Dateien kurz (001.MP3)."))
        g = QGroupBox("1. SD-Karte wählen"); gv = QVBoxLayout(g)
        self.k_liste = QListWidget(); self.k_liste.setMinimumHeight(90)
        self.k_liste.currentRowChanged.connect(lambda *_: self._karte_gewaehlt())
        gv.addWidget(self.k_liste)
        h = QHBoxLayout()
        self.b_suchen = _knopf("Karten suchen"); self.b_suchen.clicked.connect(self.karten_suchen)
        self.b_aushaengen = _knopf("Karte aushängen"); self.b_aushaengen.clicked.connect(self._aushaengen)
        h.addWidget(self.b_suchen); h.addWidget(self.b_aushaengen); h.addStretch(); gv.addLayout(h)
        self.k_info = QLabel(); self.k_info.setWordWrap(True); gv.addWidget(self.k_info)
        v.addWidget(g)

        g2 = QGroupBox("2. Beschreiben"); g2v = QVBoxLayout(g2)
        self.k_format = QCheckBox("Vorher formatieren (FAT32) – LÖSCHT ALLES auf der Karte")
        self.k_format.setChecked(True)
        self.k_format.toggled.connect(lambda *_: self._karte_gewaehlt())
        g2v.addWidget(self.k_format)
        self.k_name = _hinweis(""); g2v.addWidget(self.k_name)
        self.b_schreiben = _knopf("Auf die Karte schreiben", "gefahr"); self.b_schreiben.clicked.connect(self._karte_schreiben)
        hh = QHBoxLayout(); hh.addWidget(self.b_schreiben); hh.addStretch(); g2v.addLayout(hh)
        v.addWidget(g2)

        g3 = QGroupBox("Oder: in einen Ordner kopieren (z. B. eine schon eingehängte, leere Karte)")
        g3h = QHBoxLayout(g3)
        self.k_ziel = QLineEdit(); self.k_ziel.setPlaceholderText("/media/…/SCHRIIMOBOX")
        b_w = _knopf("Wählen …"); b_w.clicked.connect(self._ziel_waehlen)
        self.b_ordner_kopieren = _knopf("In diesen Ordner kopieren"); self.b_ordner_kopieren.clicked.connect(self._in_ordner)
        g3h.addWidget(self.k_ziel, 1); g3h.addWidget(b_w); g3h.addWidget(self.b_ordner_kopieren)
        v.addWidget(g3)
        v.addStretch()
        self._karte_sperrbar = [self.b_suchen, self.b_aushaengen, self.b_schreiben, self.b_ordner_kopieren,
                                self.k_format, self.k_liste, b_w]
        return w

    def _quelle_info(self):
        sd = self._sd()
        if not sd or not (sd / "mp3").is_dir():
            self.k_quelle.setText(f"<b>Quelle:</b> {sd or '(nicht eingestellt)'} – <span style='color:#c62828'>"
                                  "kein gültiger Kartenordner (mp3/ fehlt)</span>")
            self._quelle_bytes = 0
            return
        try:
            liste, hoechster = karte.kopierliste(sd)
        except OSError as ex:
            self.k_quelle.setText(f"Quelle nicht lesbar: {ex}"); return
        self._quelle_bytes = sum(k.groesse for k in liste)
        t = (f"<b>Quelle:</b> {sd}<br>{len(liste)} Dateien, {planmod.lesbar_groesse(self._quelle_bytes)}, "
             f"Ordner bis {hoechster:02d}")
        doppelt = karte.doppelte_kurznamen(liste)
        if doppelt:
            t += "<br><span style='color:#c62828'>Nummer doppelt: " + "; ".join(doppelt[:3]) + "</span>"
        self.k_quelle.setText(t)

    def karten_suchen(self):
        self.k_liste.clear()
        try:
            self.geraete = karte.kandidaten()
        except Exception as ex:   # noqa: BLE001
            self.geraete = []
            self.protokoll.zeile(f"Karten suchen ging nicht: {ex}")
        for g in self.geraete:
            t = g.text()
            for mp in g.mountpoints:
                inh = karte.inhalt_kurz(mp)
                t += f"\n      Inhalt: {inh or '(leer)'}"
            it = QListWidgetItem(_punkt("#e0a800" if g.ueber_32gb else "#2e8540"), t)
            self.k_liste.addItem(it)
        if not self.geraete:
            self.k_info.setText("Keine SD-Karte gefunden. Karte einstecken und „Karten suchen“ drücken. "
                                "(Es werden nur Wechseldatenträger bis 64 GB angezeigt.)")
        else:
            self.k_liste.setCurrentRow(0)
        self._karte_gewaehlt()

    def _gewaehlte_karte(self) -> karte.Geraet | None:
        r = self.k_liste.currentRow()
        return self.geraete[r] if 0 <= r < len(self.geraete) else None

    def _karte_gewaehlt(self):
        name = karte.label_pruefen(self._e().sd_name or "SCHRIIMOBOX")
        self.k_name.setText(f"Kartenname nach dem Formatieren: <b>{name}</b> (änderbar in den Einstellungen)"
                            if self.k_format.isChecked() else
                            "Die Karte muss dann schon leer und mit FAT32 formatiert sein.")
        g = self._gewaehlte_karte()
        if g is None:
            if self.geraete:
                self.k_info.setText("")
            return
        z = [f"<b>{g.pfad}</b> – {planmod.lesbar_groesse(g.groesse)} – {g.modell or 'unbekannt'}"]
        need = getattr(self, "_quelle_bytes", 0)
        for mp in g.mountpoints:
            sp = planmod.speicherplatz(Path(mp))
            if sp:
                z.append(f"Eingehängt unter {mp}: {planmod.lesbar_groesse(sp[0])} frei von "
                         f"{planmod.lesbar_groesse(sp[1])}")
        z.append(f"Benötigt: {planmod.lesbar_groesse(need)}")
        if need > g.groesse * 0.97:
            z.append("<span style='color:#c62828'><b>Die Karte ist zu klein.</b></span>")
        if g.ueber_32gb:
            z.append("<span style='color:#c62828'><b>Hinweis:</b> Karte ist größer als 32 GB. Der MP3-Player "
                     "verträgt offiziell nur Karten bis 32 GB.</span>")
        self.k_info.setText("<br>".join(z))

    def _kopier_fortschritt(self, stand: karte.Stand):
        self.balken.setRange(0, 1000)
        self.balken.setValue(int(stand.fertig * 1000 / stand.gesamt) if stand.gesamt else 1000)
        rest = stand.rest_s
        t = f"{stand.prozent} %  ·  Ordner {stand.ordner}  ·  Datei {stand.nr}/{stand.anzahl}"
        if rest is not None:
            t += f"  ·  noch ca. {max(1, int(rest / 60 + 0.99))} min"
        self.lauf_text.setText(t)

    def _schreib_start(self, text, arbeit, fertig):
        self._starten(text, arbeit, fortschritt=self._kopier_fortschritt, fertig=fertig, kurz="SD-Karte wird beschrieben",
                      fehlschlag=lambda t: (self._fehler_standard(t), self.karten_suchen()))

    def _quelle_pruefen(self) -> Path | None:
        sd = self._sd()
        if not sd or not (sd / "mp3").is_dir():
            fehler(self, "Die SD-Quelle ist nicht gültig (mp3/ fehlt). Bitte in den Einstellungen prüfen.")
            return None
        zw = self._zw()
        if zw and any(not e.daten.get("uebernommen") and e.dateien for e in zs.eintraege(zw)):
            if not frage(self, "Zwischenspeicher", "Im Zwischenspeicher liegen noch Einträge, die nicht übernommen "
                         "sind. Diese kommen NICHT auf die Karte.\n\nTrotzdem weiter?"):
                return None
        return sd

    def _karte_schreiben(self):
        if self.aufgabe is not None:
            self._laeuft(); return
        g = self._gewaehlte_karte()
        if g is None:
            fehler(self, "Bitte zuerst eine SD-Karte auswählen (Karten suchen)."); return
        sd = self._quelle_pruefen()
        if not sd:
            return
        formatieren = self.k_format.isChecked()
        name = karte.label_pruefen(self._e().sd_name or "SCHRIIMOBOX")
        if not formatieren:
            mps = g.mountpoints
            if len(mps) != 1:
                fehler(self, "Die Karte ist nicht (oder mehrfach) eingehängt. Bitte im Dateimanager öffnen "
                       "oder „Vorher formatieren“ wählen."); return
            rest = karte.ziel_rest(Path(mps[0]))
            if rest:
                fehler(self, f"Die Karte ist nicht leer ({', '.join(rest[:5])} …).\n\n"
                       "Bitte „Vorher formatieren“ ankreuzen."); return
            ziel = Path(mps[0])
            if not frage(self, "Auf die Karte schreiben", f"Jetzt {sd.name} auf die leere Karte\n{g.text()}\nschreiben?"):
                return
            self._schreib_start("Schreibe auf die Karte …", lambda a: self._kopieren_arbeit(a, sd, ziel, None),
                                self._schreiben_fertig)
            return
        inhalt = "\n".join(f"   {mp}: {karte.inhalt_kurz(mp) or '(leer)'}" for mp in g.mountpoints)
        t1 = (f"ACHTUNG: ALLES auf diesem Datenträger wird gelöscht!\n\n"
              f"Gerät: {g.pfad}\nGröße: {planmod.lesbar_groesse(g.groesse)}\nModell: {g.modell or 'unbekannt'}\n"
              + (f"Inhalt jetzt:\n{inhalt}\n" if inhalt else "")
              + f"\nDanach heißt die Karte „{name}“ (FAT32).\n\nIst das wirklich die SD-Karte der Box?")
        mb = QMessageBox(QMessageBox.Warning, "Karte formatieren?", t1, QMessageBox.Yes | QMessageBox.Cancel, self)
        mb.setDefaultButton(QMessageBox.Cancel)
        if mb.exec() != QMessageBox.Yes:
            return
        text, ok = QInputDialog.getText(self, "Letzte Sicherheitsfrage",
                                        f"Zum Löschen und Formatieren von {g.pfad} "
                                        f"({planmod.lesbar_groesse(g.groesse)}, {g.modell})\n"
                                        "genau JA eintippen (alles andere bricht ab):")
        if not ok or text.strip() != "JA":
            self.status("Abgebrochen, nichts verändert."); return
        self._schreib_start(f"Formatiere {g.pfad} … (das Passwort ist dein normales Anmelde-Passwort)",
                            lambda a: self._formatieren_und_kopieren(a, g, name, sd), self._schreiben_fertig)

    def _formatieren_und_kopieren(self, a: _Aufgabe, g: karte.Geraet, name: str, sd: Path):
        karte.nochmal_pruefen(g)
        a.text("Hänge Karte aus …")
        karte.aushaengen_alle(g, a.text)
        if a.abbruch.is_set():
            raise InterruptedError()
        befehl = karte.formatier_befehl(g.pfad, name, g.groesse)
        a.text(f"Formatiere {g.pfad} als FAT32 „{name}“ (Passwortabfrage) …")
        r = subprocess.run(befehl, capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
        aus = (r.stdout + r.stderr).decode("utf-8", "replace")
        for z in aus.splitlines():
            if z.strip():
                a.text(z)
        if r.returncode in (126, 127):
            raise RuntimeError("Formatieren abgelehnt oder Passwort falsch. Es wurde nichts verändert.")
        if r.returncode != 0:
            raise RuntimeError(f"Formatieren fehlgeschlagen (Fehlercode {r.returncode}).")
        part = next((z.split("=", 1)[1].strip() for z in aus.splitlines() if z.startswith("PARTITION=")),
                    karte.partition_von(g.pfad))
        a.text("Hänge die frisch formatierte Karte ein …")
        mp = karte.einhaengen(part)
        if not mp:
            raise RuntimeError("Karte formatiert, ließ sich aber nicht einhängen. Bitte im Dateimanager öffnen und "
                               "dann „In diesen Ordner kopieren“ nutzen.")
        a.text(f"Formatiert, eingehängt unter {mp}")
        return self._kopieren_arbeit(a, sd, Path(mp), part)

    def _kopieren_arbeit(self, a: _Aufgabe, sd: Path, ziel: Path, part: str | None):
        if part is None:
            try:
                gp = karte.geraet_zu_mountpoint(ziel)
                part = gp[1]["pfad"] if gp else None
            except Exception:   # noqa: BLE001
                part = None
        n = karte.auf_karte_kopieren(sd, ziel, a.melden, a.abbruch, a.text)
        ausgehaengt = False
        if part:
            code, txt = karte.udisks("unmount", "-b", part)
            ausgehaengt = code == 0
            a.text("Ausgehängt." if ausgehaengt else f"Aushängen ging nicht: {txt}")
        return n, str(ziel), ausgehaengt

    def _schreiben_fertig(self, r):
        n, ziel, aus = r
        t = f"Fertig: {n} Dateien nach {ziel} geschrieben."
        t += (" Die Karte ist ausgehängt und kann jetzt herausgenommen werden." if aus
              else " Bitte die Karte jetzt sicher auswerfen.")
        self.status(t); QMessageBox.information(self, "Fertig", t)
        self.karten_suchen()

    def _ziel_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Zielordner (leer)", self.k_ziel.text() or "/media")
        if d:
            self.k_ziel.setText(d)

    def _in_ordner(self):
        if self.aufgabe is not None:
            self._laeuft(); return
        sd = self._quelle_pruefen()
        if not sd:
            return
        t = self.k_ziel.text().strip()
        if not t:
            fehler(self, "Bitte einen Zielordner wählen."); return
        ziel = Path(t).expanduser()
        if not ziel.is_dir():
            fehler(self, f"Den Ordner {ziel} gibt es nicht."); return
        rest = karte.ziel_rest(ziel)
        if rest:
            fehler(self, f"Der Ordner ist nicht leer ({', '.join(rest[:5])} …). Es wird nur in leere Ordner kopiert.")
            return
        if not frage(self, "Kopieren", f"Inhalt von\n{sd}\nin der richtigen Reihenfolge nach\n{ziel}\nkopieren?"):
            return
        self._schreib_start("Kopiere …", lambda a: self._kopieren_arbeit(a, sd, ziel, None), self._schreiben_fertig)

    def _aushaengen(self):
        g = self._gewaehlte_karte()
        if not g:
            return
        if not g.mountpoints:
            self.status("Die Karte ist nicht eingehängt – kann herausgenommen werden."); return

        def arbeit(a):
            try:
                subprocess.run(["sync"], timeout=300)
            except (OSError, subprocess.TimeoutExpired):
                pass
            karte.aushaengen_alle(g, a.text)

        self._starten("Schreibe letzte Daten und hänge die Karte aus …", arbeit, kurz="Karte wird ausgehängt",
                      fertig=lambda r: self.karten_suchen(),
                      fehlschlag=lambda t: (self._fehler_standard(t), self.karten_suchen()))
