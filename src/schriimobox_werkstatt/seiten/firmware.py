"""Seite „Firmware“: TonUINO-TNG holen, einstellen, bauen, auf den Nano spielen, Monitor."""
from __future__ import annotations
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QIODevice
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import config, werkzeuge
from ..firmware import geraete, optionen, quelle, varianten
from ..prozess import Lauf, Protokoll
from ..stil import fehler, frage, titel

try:
    from PySide6.QtSerialPort import QSerialPort
except ImportError:  # pragma: no cover
    QSerialPort = None

# Option -> Schalter, von dem sie abhängt
ABHAENGIG = {
    "HPJACK_PEGEL": "HPJACKDETECT", "PIN_KOPFHOERER": "HPJACKDETECT",
    "BAT_LOW": "BAT_VOLTAGE_MEASUREMENT", "BAT_EMPTY": "BAT_VOLTAGE_MEASUREMENT",
    "BAT_KORREKTUR": "BAT_VOLTAGE_MEASUREMENT", "PIN_AKKU": "BAT_VOLTAGE_MEASUREMENT",
    "PIN_LED_PLAY": "USE_LED_BUTTONS", "PIN_LED_VOR": "USE_LED_BUTTONS", "PIN_LED_ZURUECK": "USE_LED_BUTTONS",
}
NUR_CLASSIC_EVERY = {"PIN_AKKU", "PIN_ZUFALL", "PIN_KOPFHOERER", "PIN_AUS", "PIN_LED_PLAY", "PIN_LED_VOR",
                     "PIN_LED_ZURUECK"}
NUR_CLASSIC = {"BAT_KORREKTUR"}


def _hinweis(text: str) -> QLabel:
    l = QLabel(text); l.setProperty("rolle", "hinweis"); l.setWordWrap(True)
    l.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return l


def _knopf(text, fn, rolle=None, tip=""):
    b = QPushButton(text); b.clicked.connect(fn)
    if rolle:
        b.setProperty("rolle", rolle)
    if tip:
        b.setToolTip(tip)
    return b


class Seite(QWidget):
    TITEL = "Firmware"
    SYMBOL = "firmware"
    KURZ = "TonUINO-Firmware einstellen, bauen und auf den Nano spielen"

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        self._schritte: list = []
        self._bei_fertig = None
        self._gesammelt: list[str] = []
        self._monitor_wieder = False
        self._ports: list[geraete.Port] = []
        self._felder: dict[str, QWidget] = {}
        self._aktiv = False
        self._taetigkeit = ""
        self._nr = 0  # Nummer des aktuellen Ablaufs (gegen verspätete Timer)
        self._laedt = False
        self.v: varianten.Variante | None = None   # aktive Variante

        haupt = QVBoxLayout(self)
        haupt.addWidget(titel("Firmware", "Hier entsteht das Programm für den Arduino Nano in der Box: "
                              "Quelle holen, einstellen, bauen und per USB aufspielen."))
        haupt.addWidget(self._varianten_zeile())
        haupt.addWidget(self._nano_zeile())

        self.tabs = QTabWidget()
        self.tabs.addTab(self._tab_quelle(), "1 · Quelle")
        self.tabs.addTab(self._tab_einstellungen(), "2 · Einstellungen")
        self.tabs.addTab(self._tab_bauen(), "3 · Bauen und aufspielen")
        self.tabs.addTab(self._tab_monitor(), "Serieller Monitor")

        self.protokoll = Protokoll()
        self.lauf = Lauf(self.protokoll, self)
        self.lauf.ausgabe.connect(self._gesammelt.append)
        self.lauf.fertig.connect(self._lauf_fertig)

        teiler = QSplitter(Qt.Vertical)
        teiler.addWidget(self.tabs); teiler.addWidget(self.protokoll)
        teiler.setStretchFactor(0, 3); teiler.setStretchFactor(1, 1)
        haupt.addWidget(teiler, 1)

        self.serial = None
        self._serial_rest = b""
        self.zeitgeber = QTimer(self); self.zeitgeber.setInterval(2000)
        self.zeitgeber.timeout.connect(self._ports_auto)
        self._monitor_beim_verlassen = False   # Monitor lief beim Wegklicken -> beim Betreten wieder an

        self._varianten_fuellen()
        self.ports_aktualisieren()
        self.werkzeuge_aktualisieren()
        self._beschaeftigt(False)

    # ------------------------------------------------------------------ Hilfen
    @property
    def fo(self) -> dict:
        return config.aktuell().firmware_optionen

    def _speichern(self):
        config.speichern()

    def _log(self, text):
        self.protokoll.zeile(text)

    def _status(self, text):
        if hasattr(self.fenster, "status"):
            self.fenster.status(text)

    def betreten(self):
        self.ports_aktualisieren()
        self.quelle_aktualisieren()
        self.werkzeuge_aktualisieren()
        self.zeitgeber.start()
        if self._monitor_beim_verlassen:
            self._monitor_beim_verlassen = False
            self.monitor_start()

    def verlassen(self):
        """Seite wird weggeklickt: Port-Abfrage und Monitor anhalten (Bauen/Aufspielen läuft weiter)."""
        self.zeitgeber.stop()
        if self.monitor_laeuft():
            self._monitor_beim_verlassen = True
            self.monitor_stopp()

    # ------------------------------------------------------------------ Nano-Zeile
    def _nano_zeile(self):
        rahmen = QFrame(); rahmen.setProperty("rolle", "karte")
        v = QVBoxLayout(rahmen)
        h = QHBoxLayout()
        h.addWidget(QLabel("<b>Nano:</b>"))
        self.port_wahl = QComboBox(); self.port_wahl.setMinimumWidth(360)
        self.port_wahl.currentIndexChanged.connect(self._port_gewaehlt)
        h.addWidget(self.port_wahl, 1)
        h.addWidget(_knopf("Aktualisieren", self.ports_aktualisieren))
        v.addLayout(h)
        self.port_info = _hinweis("")
        v.addWidget(self.port_info)
        self.rechte_zeile = QWidget(); r = QHBoxLayout(self.rechte_zeile); r.setContentsMargins(0, 0, 0, 0)
        self.rechte_befehl = QLineEdit(); self.rechte_befehl.setReadOnly(True)
        r.addWidget(self.rechte_befehl, 1)
        r.addWidget(_knopf("Befehl kopieren",
                           lambda: QGuiApplication.clipboard().setText(self.rechte_befehl.text())))
        self.rechte_zeile.hide()
        v.addWidget(self.rechte_zeile)
        return rahmen

    def _ports_auto(self):
        if not self.lauf.laeuft():
            self.ports_aktualisieren(still=True)

    def ports_aktualisieren(self, still=False):
        try:
            neu = geraete.ports()
        except Exception as e:  # pyserial-Probleme nicht zum Absturz werden lassen
            neu = []
            if not still:
                self._log(f"Ports lesen fehlgeschlagen: {e}")
        if still and [p.geraet for p in neu] == [p.geraet for p in self._ports] and self.port_wahl.count():
            self._port_gewaehlt(); return
        alt = self.port_wahl.currentData() or self.fo.get("port", "")
        self._ports = neu
        self.port_wahl.blockSignals(True)
        self.port_wahl.clear()
        for p in neu:
            self.port_wahl.addItem(p.anzeige(), p.geraet)
        if not neu:
            self.port_wahl.addItem("– kein Gerät gefunden –", "")
        i = self.port_wahl.findData(alt)
        self.port_wahl.setCurrentIndex(i if i >= 0 else 0)
        self.port_wahl.blockSignals(False)
        self._port_gewaehlt()

    def _port_gewaehlt(self, *_):
        port = self.port_wahl.currentData() or ""
        self.rechte_zeile.hide()
        if not port:
            self.port_info.setText("Kein Nano gefunden. USB-Kabel einstecken – es muss ein <b>Datenkabel</b> sein, "
                                   "reine Ladekabel funktionieren nicht. Die Liste aktualisiert sich von selbst.")
            return
        p = next((x for x in self._ports if x.geraet == port), None)
        z = geraete.zugriff_pruefen(port)
        if not z.ok:
            self.port_info.setText(f"<span style='color:#c62828'><b>{z.text}</b></span>")
            if z.befehl:
                self.rechte_befehl.setText(z.befehl); self.rechte_zeile.show()
        elif p and p.wahrscheinlich_nano:
            self.port_info.setText(f"Gefunden: {p.beschreibung} ({p.wandler}). Bereit.")
        else:
            self.port_info.setText("Unbekanntes Gerät – ist das wirklich der Nano? Nanos mit CH340-Chip werden "
                                   "automatisch erkannt.")
        if self.fo.get("port") != port:
            self.fo["port"] = port; self._speichern()

    # ------------------------------------------------------------------ Varianten
    def _varianten_zeile(self):
        rahmen = QFrame(); rahmen.setProperty("rolle", "karte")
        v = QVBoxLayout(rahmen)
        h = QHBoxLayout()
        h.addWidget(QLabel("<b>Variante:</b>"))
        self.var_wahl = QComboBox(); self.var_wahl.setMinimumWidth(240)
        self.var_wahl.activated.connect(self._variante_gewaehlt)
        h.addWidget(self.var_wahl)
        self.var_beschr = QLineEdit(); self.var_beschr.setPlaceholderText("Beschreibung (wofür ist diese Variante?)")
        self.var_beschr.editingFinished.connect(self._beschreibung_geaendert)
        h.addWidget(self.var_beschr, 1)
        imp = QPushButton("Importieren …")
        menue = QMenu(imp)
        menue.addAction("Patch- oder ZIP-Datei …", self.variante_importieren_datei)
        menue.addAction("Ordner mit variante.json …", self.variante_importieren_ordner)
        imp.setMenu(menue)
        imp.setToolTip("Neue Variante aus einer heruntergeladenen Patch-Datei, einem ZIP oder Ordner")
        self.b_imp = imp
        self.b_exp = _knopf("Exportieren …", self.variante_exportieren, tip="Als ZIP zum Weitergeben speichern")
        self.b_dup = _knopf("Duplizieren …", self.variante_duplizieren)
        self.b_umb = _knopf("Umbenennen …", self.variante_umbenennen)
        self.b_del = _knopf("Löschen", self.variante_loeschen)
        for b in (imp, self.b_exp, self.b_dup, self.b_umb, self.b_del):
            h.addWidget(b)
        v.addLayout(h)
        self.var_info = _hinweis("")
        v.addWidget(self.var_info)
        return rahmen

    def _varianten_fuellen(self, aktiv: str | None = None):
        vs = varianten.alle()
        aktiv = aktiv or varianten.aktive().kennung
        self.var_wahl.blockSignals(True)
        self.var_wahl.clear()
        for x in vs:
            self.var_wahl.addItem(x.name + ("  (eingebaut)" if x.eingebaut else ""), x.kennung)
        i = self.var_wahl.findData(aktiv)
        self.var_wahl.setCurrentIndex(max(i, 0))
        self.var_wahl.blockSignals(False)
        self._variante_laden(self.var_wahl.currentData())

    def _variante_gewaehlt(self, *_):
        k = self.var_wahl.currentData()
        if self.v is not None and k == self.v.kennung:
            return
        self._variante_laden(k)
        self._log(f"Variante „{self.v.name}“ gewählt.")

    def _variante_laden(self, kennung):
        self.v = next((x for x in varianten.alle() if x.kennung == kennung), None) or varianten.aktive()
        varianten.aktivieren(self.v)
        self.var_beschr.setText(self.v.beschreibung)
        self.b_del.setEnabled(not self.v.eingebaut)
        self.b_del.setToolTip("Eingebaute Varianten können nicht gelöscht werden." if self.v.eingebaut else "")
        self.git_feld.setText(self.v.git_url)
        self.commit_feld.setText(self.v.commit_oder_standard)
        self._werte_setzen(self._anzeige_werte())
        self.quelle_aktualisieren()

    def _anzeige_werte(self) -> dict:
        """Werte für das Formular: gespeicherte Werte der Variante; fehlende aus Quelle+Patch."""
        v = self.v
        if v.werte_vollstaendig():
            return dict(v.werte)
        basis = v.standard_werte()
        if basis is None:
            basis = dict(optionen.VORLAGE_TNG)
            klon = quelle.klon_pfad(v.git_url)
            try:
                if quelle.ist_klon(klon):
                    basis.update(quelle.werte_aus_quelle(klon, v.commit_oder_standard, v.patch_zum_bauen()))
            except (quelle.QuellFehler, OSError) as e:
                self._log(f"Hinweis: Einstellungen der Variante nicht aus dem Patch lesbar ({e}).")
        basis.update(v.werte)
        return basis

    def _variante_speichern(self):
        varianten.speichern(self.v)

    def _beschreibung_geaendert(self):
        if self.v and self.var_beschr.text() != self.v.beschreibung:
            self.v.beschreibung = self.var_beschr.text().strip(); self._variante_speichern()

    def variante_importieren_datei(self):
        d, _ = QFileDialog.getOpenFileName(self, "Variante importieren", str(Path.home()),
                                           "Varianten (*.patch *.diff *.zip);;Alle (*)")
        if d:
            self._importieren(Path(d))

    def variante_importieren_ordner(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner mit variante.json wählen", str(Path.home()))
        if d:
            self._importieren(Path(d))

    def _importieren(self, pfad: Path):
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            erg = varianten.importieren(pfad)
        except (varianten.VariantenFehler, quelle.QuellFehler, OSError) as e:
            QGuiApplication.restoreOverrideCursor()
            fehler(self, f"Import fehlgeschlagen:\n{e}"); return
        QGuiApplication.restoreOverrideCursor()
        self._log(f"== Variante „{erg.variante.name}“ importiert ==")
        self._log(erg.meldung)
        if erg.zustand == quelle.PASST_NICHT:
            QMessageBox.warning(self, "Patch passt nicht",
                                f"Die Variante „{erg.variante.name}“ wurde angelegt, aber ihr Patch passt nicht "
                                f"zur eingestellten TonUINO-TNG-Version:\n\n{erg.meldung}\n\n"
                                "Bauen klappt erst, wenn im Tab Quelle eine passende Version (Commit) "
                                "gewählt ist – oder der Patch angepasst wird.")
        else:
            QMessageBox.information(self, "Variante importiert", f"„{erg.variante.name}“ ist angelegt.\n\n{erg.meldung}")
        self._varianten_fuellen(erg.variante.kennung)

    def variante_exportieren(self):
        d, _ = QFileDialog.getSaveFileName(self, "Variante exportieren",
                                           str(Path.home() / f"{varianten._ordnername(self.v.name)}.zip"), "ZIP (*.zip)")
        if not d:
            return
        try:
            z = varianten.exportieren(self.v, Path(d))
        except OSError as e:
            fehler(self, str(e)); return
        self._status(f"Exportiert: {z}")
        self._log(f"Variante „{self.v.name}“ exportiert nach {z}")

    def variante_duplizieren(self):
        name, ok = QInputDialog.getText(self, "Variante duplizieren", "Name der Kopie:",
                                        text=varianten.freier_name(self.v.name + " Kopie"))
        if ok and name.strip():
            neu = varianten.duplizieren(self.v, name)
            self._varianten_fuellen(neu.kennung)

    def variante_umbenennen(self):
        name, ok = QInputDialog.getText(self, "Variante umbenennen", "Neuer Name:", text=self.v.name)
        if not ok or not name.strip():
            return
        try:
            varianten.umbenennen(self.v, name)
        except varianten.VariantenFehler as e:
            fehler(self, str(e)); return
        self._varianten_fuellen(self.v.kennung)

    def variante_loeschen(self):
        if self.v.eingebaut:
            return
        if not frage(self, "Variante löschen?", f"Die Variante „{self.v.name}“ mit ihrem Patch und ihren "
                                                "Einstellungen wirklich löschen?"):
            return
        varianten.loeschen(self.v)
        self.v = None
        self._varianten_fuellen()

    # ------------------------------------------------------------------ Tab Quelle
    def _tab_quelle(self):
        w = QWidget(); v = QVBoxLayout(w)
        box = QGroupBox("TonUINO-TNG (Original-Quelltext)"); f = QFormLayout(box)
        self.klon_lab = QLabel(); self.klon_lab.setWordWrap(True)
        self.klon_lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        f.addRow("Ordner:", self.klon_lab)
        h = QHBoxLayout()
        self.k_holen = _knopf("Herunterladen", self.klonen, "haupt", "Lädt den Quelltext mit git aus dem Internet.")
        self.k_fetch = _knopf("Neueste Version holen", self.holen,
                              tip="Holt neue Versionen. Gebaut wird trotzdem der eingestellte Commit.")
        h.addWidget(self.k_holen); h.addWidget(self.k_fetch)
        self.k_ordner = _knopf("Anderen Ordner wählen …", self.klon_waehlen)
        h.addWidget(self.k_ordner); h.addStretch()
        f.addRow("", h)
        self.git_feld = QLineEdit(); self.git_feld.setPlaceholderText(f"{quelle.TNG_URL} (offizielles TonUINO-TNG)")
        self.git_feld.editingFinished.connect(self._git_geaendert)
        f.addRow("Quelle (git):", self.git_feld)
        self.commit_feld = QLineEdit(quelle.TNG_COMMIT); self.commit_feld.setMaximumWidth(220)
        self.commit_feld.editingFinished.connect(self._commit_geaendert)
        hc = QHBoxLayout(); hc.addWidget(self.commit_feld)
        hc.addWidget(_knopf("Erprobter Stand", lambda: (self.commit_feld.setText(quelle.TNG_COMMIT),
                                                       self._commit_geaendert())))
        hc.addStretch()
        f.addRow("Version (Commit):", hc)
        self.commit_info = _hinweis(""); f.addRow("", self.commit_info)
        f.addRow("", _hinweis("Quelle und Version gehören zur gewählten Variante."))
        v.addWidget(box)

        box = QGroupBox("Anpassungen der Variante (Patch)"); f = QFormLayout(box)
        self.patch_an = QCheckBox("Patch einspielen")
        # Gespeichert wird nur, wenn der Nutzer selbst klickt (clicked, nicht toggled)
        self.patch_an.clicked.connect(self._patch_umgeschaltet)
        f.addRow(self.patch_an)
        self.patch_lab = QLabel(); self.patch_lab.setWordWrap(True)
        self.patch_lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        hp = QHBoxLayout(); hp.addWidget(self.patch_lab, 1)
        self.p_waehlen = _knopf("Datei wählen …", self.patch_waehlen)
        self.p_standard = _knopf("Projekt-Patch", self.patch_standard,
                                 tip="Patch aus dem Firmware-Ordner des Projekts (firmware/schriimobox.patch)")
        hp.addWidget(self.p_waehlen); hp.addWidget(self.p_standard)
        f.addRow("Datei:", hp)
        self.patch_info = _hinweis(""); f.addRow("", self.patch_info)
        v.addWidget(box)
        v.addWidget(_hinweis("Der heruntergeladene Ordner wird nie verändert. Zum Bauen entsteht jedes Mal eine "
                             "frische Arbeitskopie, in die Patch und Einstellungen eingespielt werden."))
        v.addStretch()
        return w

    def quelle_aktualisieren(self):
        if self.v is None:
            return
        klon = quelle.klon_pfad(self.v.git_url)
        da = quelle.ist_klon(klon)
        git = werkzeuge.finden("git")
        offiziell = klon == quelle.klon_pfad()
        self.k_holen.setVisible(not da)
        self.k_fetch.setVisible(da)
        self.k_ordner.setVisible(offiziell)
        self.k_holen.setEnabled(bool(git) and not self._aktiv)
        if da:
            self.klon_lab.setText(str(klon))
            info = quelle.commit_info(klon, self.v.commit_oder_standard) if git else None
            if info:
                self.commit_info.setText(f"✔ {info}")
            else:
                self.commit_info.setText("<span style='color:#c62828'>Diese Version ist im Ordner nicht "
                                         "vorhanden. „Neueste Version holen“ drücken oder Commit prüfen.</span>")
        else:
            self.klon_lab.setText(f"{klon}  <i>(noch nicht heruntergeladen)</i>")
            self.commit_info.setText("" if git else "git fehlt. " + werkzeuge.HINWEISE["git"])
        # Patch
        p = self.v.patch_datei()
        self.patch_an.setChecked(self.v.patch_aktiv())
        self.patch_an.setEnabled(bool(p) or self.v.patch_aktiv())
        tng = self.v.eingebaut == varianten.TNG
        self.p_waehlen.setEnabled(not tng)
        self.p_standard.setVisible(self.v.eingebaut == varianten.SCHRIIMOBOX)
        if p:
            herkunft = ("eigene Kopie in der Variante" if p == self.v.eigener_patch else
                        "Projekt-Patch" if not self.v.patch_extern else "Verweis auf Datei")
            self.patch_lab.setText(f"{p}  <i>({herkunft})</i>")
        else:
            self.patch_lab.setText("<i>unverändertes TonUINO-TNG</i>" if tng else
                                   "<i>keine Patch-Datei</i>" + (" – im Projektordner „firmware/schriimobox.patch“ "
                                                                  "ablegen (Einstellungen → Projektordner)"
                                                                  if self.v.eingebaut == varianten.SCHRIIMOBOX else ""))
        txt = ""
        if p and not p.is_file():
            txt = "<span style='color:#c62828'>Datei fehlt.</span>"
        elif p and da and git:
            z, meldung = varianten.pruefen(self.v, p, klon)
            if z == quelle.PASST_NICHT:
                txt = "<span style='color:#c62828'>" + meldung.replace("\n", "<br>") + "</span>"
            else:
                txt = meldung
            n = len(quelle.patch_dateien(p))
            txt += f" Ändert {n} Datei{'en' if n != 1 else ''}."
        self.patch_info.setText(txt)
        # Kurzinfo in der Variantenzeile
        teile = [f"Quelle: {'TonUINO-TNG' if offiziell else self.v.git_url} {self.v.commit_oder_standard}",
                 f"Patch: {'an' if self.v.patch_aktiv() else 'aus'}",
                 f"Platine: {optionen.PLATINEN.get(self.platine.currentData(), ('?',))[0]}"]
        self.var_info.setText(" · ".join(teile))
        self._anzeige_aktualisieren()

    def _git_geaendert(self):
        url = self.git_feld.text().strip()
        if url.rstrip("/").removesuffix(".git") == quelle.TNG_URL:
            url = ""
        if url != self.v.git_url:
            self.v.git_url = url; self._variante_speichern(); self.quelle_aktualisieren()

    def _commit_geaendert(self):
        c = self.commit_feld.text().strip()
        c = "" if c == quelle.TNG_COMMIT else c
        if c != self.v.commit:
            self.v.commit = c; self._variante_speichern()
        self.quelle_aktualisieren()

    def _patch_umgeschaltet(self, an):
        self.v.patch_nutzen = bool(an); self._variante_speichern(); self.quelle_aktualisieren()

    def patch_waehlen(self):
        start = str(self.v.patch_datei() or Path.home())
        d, _ = QFileDialog.getOpenFileName(self, "Patch-Datei wählen", start, "Patch (*.patch *.diff);;Alle (*)")
        if not d:
            return
        # Eingebaute Schriimobox verweist auf die Datei (sie wird im Projekt weitergepflegt),
        # eigene Varianten bekommen eine Kopie (damit sie sich weitergeben lassen).
        varianten.patch_setzen(self.v, Path(d), kopieren=self.v.eingebaut != varianten.SCHRIIMOBOX)
        self.v.patch_nutzen = True; self._variante_speichern()
        self.quelle_aktualisieren()

    def patch_standard(self):
        varianten.patch_setzen(self.v, None, kopieren=False)
        self.quelle_aktualisieren()

    def klon_waehlen(self):
        d = QFileDialog.getExistingDirectory(self, "Ordner mit TonUINO-TNG wählen", str(quelle.klon_pfad().parent))
        if not d:
            return
        if not quelle.ist_klon(Path(d)):
            fehler(self, "In diesem Ordner liegt kein TonUINO-TNG (es fehlen .git oder platformio.ini).")
            return
        self.fo["klon"] = d; self._speichern(); self.quelle_aktualisieren()

    def klonen(self):
        ziel = quelle.klon_pfad(self.v.git_url)
        if not quelle.ist_klon(ziel) and ziel == quelle.klon_pfad():
            ziel = config.daten_ordner() / "TonUINO-TNG"
        if ziel.exists() and any(ziel.iterdir()):
            fehler(self, f"{ziel} ist nicht leer, aber kein gültiger Klon. Bitte den Ordner löschen.")
            return
        try:
            befehle = quelle.klon_befehle(ziel, self.v.commit_oder_standard, self.v.git_url or None)
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return
        ziel.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"== Quelltext herunterladen nach {ziel} ==")
        offiziell = not self.v.git_url

        def fertig(code):
            if code == 0:
                if offiziell:
                    self.fo["klon"] = str(ziel); self._speichern()
                self._log("Fertig heruntergeladen.")
            self.quelle_aktualisieren()
            self._weiter(code == 0)
        self._starte([lambda: self._prozess_kette(befehle, fertig)], "Herunterladen")

    def holen(self):
        try:
            b = quelle.hole_befehl(quelle.klon_pfad(self.v.git_url))
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return

        def fertig(code):
            self.quelle_aktualisieren(); self._weiter(code == 0)
        self._starte([lambda: self._prozess_kette([b], fertig)], "Aktualisieren")

    # ------------------------------------------------------------------ Tab Einstellungen
    def _tab_einstellungen(self):
        aussen = QWidget(); av = QVBoxLayout(aussen); av.setContentsMargins(0, 0, 0, 0)
        oben = QHBoxLayout()
        oben.addWidget(_hinweis("Die Einstellungen gehören zur oben gewählten Variante und werden sofort gespeichert."))
        oben.addStretch()
        oben.addWidget(_knopf("Zurücksetzen", self.werte_zuruecksetzen,
                              tip="Einstellungen auf den Stand der Variante (bzw. ihres Patches) zurücksetzen"))
        self.b_diff = _knopf("Änderungen ansehen …", self.diff_zeigen,
                             tip="Zeigt, was gegenüber dem Original-TNG geändert wird.")
        oben.addWidget(self.b_diff)
        av.addLayout(oben)
        self.warn_lab = QLabel(); self.warn_lab.setWordWrap(True); self.warn_lab.setStyleSheet("color:#b7791f")
        av.addWidget(self.warn_lab)

        flaeche = QScrollArea(); flaeche.setWidgetResizable(True); flaeche.setFrameShape(QFrame.NoFrame)
        inhalt = QWidget(); spalten = QHBoxLayout(inhalt)
        links, rechts = QVBoxLayout(), QVBoxLayout()
        spalten.addLayout(links, 1); spalten.addLayout(rechts, 1)

        box = QGroupBox("Platine"); f = QFormLayout(box)
        self.platine = QComboBox()
        for k, (anz, _) in optionen.PLATINEN.items():
            self.platine.addItem(anz, k)
        self.tasten = QComboBox()
        for k, anz in optionen.TASTEN.items():
            self.tasten.addItem(anz, k)
        self.platine.currentIndexChanged.connect(self._feld_geaendert)
        self.tasten.currentIndexChanged.connect(self._feld_geaendert)
        f.addRow("Platine:", self.platine); f.addRow("Tasten:", self.tasten)
        self.env_lab = _hinweis(""); f.addRow("", self.env_lab)
        links.addWidget(box)

        gruppen: dict[str, QFormLayout] = {}
        ziel = {optionen.G_FUNK: links, optionen.G_AKKU: links, optionen.G_PINS: links,
                optionen.G_SPIEL: rechts, optionen.G_LAUT: rechts, optionen.G_TECH: rechts}
        for o in optionen.OPTIONEN:
            if o.gruppe not in gruppen:
                b = QGroupBox(o.gruppe); gruppen[o.gruppe] = QFormLayout(b)
                if o.gruppe == optionen.G_LAUT:
                    gruppen[o.gruppe].addRow(_hinweis(
                        "Diese Werte bekommt die Box nur, wenn ihre Einstellungen neu angelegt werden "
                        "(neuer Nano oder „EEPROM löschen“). Danach ändert man sie im Admin-Menü der Box."))
                ziel[o.gruppe].addWidget(b)
            feld = self._feld_fuer(o)
            feld.setToolTip(o.hinweis)
            self._felder[o.key] = feld
            fl = gruppen[o.gruppe]
            if o.art == "schalter":
                fl.addRow(feld)
            else:
                fl.addRow(o.titel + ":", feld)
            if o.hinweis and o.art != "schalter":
                fl.addRow("", _hinweis(o.hinweis))
        links.addStretch(); rechts.addStretch()
        flaeche.setWidget(inhalt)
        av.addWidget(flaeche, 1)
        return aussen

    def _feld_fuer(self, o: optionen.Option) -> QWidget:
        if o.art == "schalter":
            w = QCheckBox(o.titel); w.toggled.connect(self._feld_geaendert)
        elif o.art in ("auswahl", "pin"):
            w = QComboBox()
            for wert, anz in (o.auswahl if o.art == "auswahl" else [(p, p) for p in optionen.PINS]):
                w.addItem(anz, wert)
            w.currentIndexChanged.connect(self._feld_geaendert)
        elif o.art == "komma":
            w = QDoubleSpinBox(); w.setDecimals(3); w.setSingleStep(0.01); w.setRange(*o.bereich)
            w.valueChanged.connect(self._feld_geaendert)
        else:
            w = QSpinBox(); w.setRange(*o.bereich); w.valueChanged.connect(self._feld_geaendert)
        return w

    @staticmethod
    def _setze(w, wert):
        if isinstance(w, QCheckBox):
            w.setChecked(bool(wert))
        elif isinstance(w, QComboBox):
            i = w.findData(wert)
            if i >= 0:
                w.setCurrentIndex(i)
        elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
            w.setValue(wert)

    @staticmethod
    def _wert(w):
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, QComboBox):
            return w.currentData()
        return w.value()

    def werte(self) -> dict:
        d = {"platine": self.platine.currentData(), "tasten": self.tasten.currentData()}
        for k, w in self._felder.items():
            v = self._wert(w)
            d[k] = round(v, 3) if isinstance(v, float) else v
        return d

    def _werte_setzen(self, werte: dict):
        """Formular füllen, ohne zu speichern."""
        self._laedt = True
        try:
            self._setze(self.platine, werte.get("platine", "TonUINO_Classic"))
            self._setze(self.tasten, werte.get("tasten", "3"))
            for k, w in self._felder.items():
                if k in werte:
                    self._setze(w, werte[k])
        finally:
            self._laedt = False
        self._anzeige_aktualisieren()

    def werte_zuruecksetzen(self):
        std = self.v.standard_werte()
        self.v.werte = std if std is not None else {}
        self._variante_speichern()
        self._werte_setzen(self._anzeige_werte())
        self._log(f"Einstellungen der Variante „{self.v.name}“ zurückgesetzt.")

    def _feld_geaendert(self, *_):
        if self._laedt or self.v is None:
            return
        self.v.werte = self.werte()
        self._variante_speichern()
        self._anzeige_aktualisieren()

    def _anzeige_aktualisieren(self):
        if self.v is None:
            return
        w = self.werte()
        plat = w["platine"]
        for k, feld in self._felder.items():
            an = True
            if k in ABHAENGIG:
                an = bool(w.get(ABHAENGIG[k]))
            if k in NUR_CLASSIC_EVERY and plat not in ("TonUINO_Classic", "TonUINO_Every", "TonUINO_Every_4808"):
                an = False
            if k in NUR_CLASSIC and plat != "TonUINO_Classic":
                an = False
            feld.setEnabled(an)
        try:
            env = optionen.umgebung(plat, w["tasten"])
            self.env_lab.setText(f"PlatformIO-Umgebung: {env}"
                                 + ("" if plat == "TonUINO_Classic" else
                                    "  –  Aufspielen kann die Werkstatt nur auf den Arduino Nano (Classic)."))
        except optionen.OptionFehler as e:
            self.env_lab.setText(str(e))
        warn = optionen.pruefen(w)
        if self._patch_aus_aber_da():
            warn.append(self.PATCH_AUS_WARNUNG)
        if self.v.eingebaut == varianten.SCHRIIMOBOX and self.v.patch_aktiv() and plat != "TonUINO_Classic":
            warn.append("Der Schriimobox-Patch ist für TonUINO_Classic – für andere Platinen eine eigene Variante "
                        "(z. B. „TNG Standard“ duplizieren) verwenden.")
        self.warn_lab.setText("\n".join("⚠ " + x for x in warn))
        self.warn_lab.setVisible(bool(warn))

    # ------------------------------------------------------------------ Arbeitskopie / Diff
    PATCH_AUS_WARNUNG = ("Patch vorhanden, aber abgeschaltet – gebaut wird OHNE die Anpassungen dieser Variante "
                         "(Tab Quelle).")

    def _patch_aus_aber_da(self) -> bool:
        p = self.v.patch_datei() if self.v else None
        return self.v is not None and not self.v.patch_aktiv() and p is not None and p.is_file()

    def _vorbereiten(self) -> quelle.Vorbereitung:
        if self._patch_aus_aber_da():
            self._log("WARNUNG: " + self.PATCH_AUS_WARNUNG)
            self._status(self.PATCH_AUS_WARNUNG)
        patch = self.v.patch_zum_bauen()
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            v = quelle.arbeitskopie_bereiten(quelle.klon_pfad(self.v.git_url), self.v.commit_oder_standard,
                                             self.werte(), patch)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._log(f"Arbeitskopie für Variante „{self.v.name}“ bereit: {v.ordner}")
        if patch:
            self._log(f"  Patch {patch.name}: " + ("eingespielt" if v.patch == quelle.EINSPIELBAR else "war schon drin"))
        self._log("  geänderte Einstellungen: " + (", ".join(v.geaendert) if v.geaendert else "keine"))
        for w in v.warnungen:
            self._log("  WARNUNG: " + w)
        return v

    def diff_zeigen(self):
        try:
            self._vorbereiten()
            text = quelle.unterschiede()
        except (quelle.QuellFehler, OSError) as e:
            fehler(self, str(e)); return
        dlg = QDialog(self); dlg.setWindowTitle("Änderungen gegenüber TonUINO-TNG"); dlg.resize(980, 700)
        v = QVBoxLayout(dlg)
        v.addWidget(_hinweis("Zeilen mit „-“ werden entfernt, mit „+“ hinzugefügt. Das ist genau das, "
                             "was gebaut wird."))
        p = Protokoll(); p.setPlainText(text or "(keine Änderungen – Original-TNG)")
        v.addWidget(p, 1)
        k = QDialogButtonBox(QDialogButtonBox.Close)
        speich = k.addButton("Als Patch speichern …", QDialogButtonBox.ActionRole)
        speich.clicked.connect(lambda: self._diff_speichern(text))
        k.rejected.connect(dlg.reject)
        v.addWidget(k)
        dlg.exec()

    def _diff_speichern(self, text):
        d, _ = QFileDialog.getSaveFileName(self, "Änderungen als Patch speichern",
                                           str(Path.home() / "schriimobox-einstellungen.patch"), "Patch (*.patch)")
        if d:
            Path(d).write_text(text, encoding="utf-8")
            self._status(f"Gespeichert: {d}")

    # ------------------------------------------------------------------ Tab Bauen
    def _tab_bauen(self):
        w = QWidget(); v = QVBoxLayout(w)
        self.pio_box = QFrame(); self.pio_box.setProperty("rolle", "karte_hinweis")
        pb = QHBoxLayout(self.pio_box)
        self.pio_lab = QLabel(); self.pio_lab.setWordWrap(True)
        pb.addWidget(self.pio_lab, 1)
        self.pio_knopf = _knopf("PlatformIO installieren", self.pio_installieren, "haupt")
        pb.addWidget(self.pio_knopf)
        v.addWidget(self.pio_box)

        h = QHBoxLayout()
        self.b_bauen = _knopf("Nur bauen", self.nur_bauen, tip="Prüft, ob alles passt. Nano nicht nötig.")
        self.b_alles = _knopf("Bauen und aufspielen", self.bauen_und_aufspielen, "haupt")
        self.b_hex = _knopf("Fertige .hex-Datei aufspielen …", self.hex_aufspielen)
        self.b_abbr = _knopf("Abbrechen", self.abbrechen)
        for b in (self.b_bauen, self.b_alles, self.b_hex):
            h.addWidget(b)
        h.addStretch(); h.addWidget(self.b_abbr)
        v.addLayout(h)

        hb = QHBoxLayout()
        hb.addWidget(QLabel("Bootloader:"))
        self.bootloader = QComboBox()
        self.bootloader.addItem("Automatisch (erst neu, dann alt)", "auto")
        self.bootloader.addItem("Neu (115200 Baud)", geraete.BAUD_NEU)
        self.bootloader.addItem("Alt (57600 Baud)", geraete.BAUD_ALT)
        self._setze(self.bootloader, self.fo.get("bootloader", "auto"))
        self.bootloader.currentIndexChanged.connect(
            lambda: (self.fo.__setitem__("bootloader", self.bootloader.currentData()), self._speichern()))
        hb.addWidget(self.bootloader); hb.addStretch()
        v.addLayout(hb)

        self.groesse_lab = QLabel(""); self.groesse_lab.setWordWrap(True)
        v.addWidget(self.groesse_lab)
        self.ergebnis = QLabel(""); self.ergebnis.setWordWrap(True); self.ergebnis.hide()
        v.addWidget(self.ergebnis)

        gefahr = QGroupBox("Speicher der Box löschen"); g = QVBoxLayout(gefahr)
        g.addWidget(_hinweis("Setzt den Speicher (EEPROM) des Nano komplett zurück und spielt danach die Firmware "
                             "neu auf. Die Box vergisst dabei alle Einstellungen aus dem Admin-Menü "
                             "(Lautstärken, Standby, Kurzwahl-Tasten, PIN …). Die Karten selbst bleiben gültig."))
        self.b_eeprom = _knopf("EEPROM löschen …", self.eeprom_loeschen, "gefahr")
        hg = QHBoxLayout(); hg.addWidget(self.b_eeprom); hg.addStretch(); g.addLayout(hg)
        v.addWidget(gefahr)
        v.addStretch()
        return w

    def werkzeuge_aktualisieren(self):
        pio = geraete.pio_finden()
        av, _ = geraete.avrdude_finden()
        teile = []
        if not pio:
            teile.append("<b>PlatformIO fehlt</b> – das Werkzeug, das die Firmware baut.")
            if not geraete.pipx_befehl():
                teile.append("Erst pipx installieren. " + werkzeuge.HINWEISE["pipx"])
        if not av:
            teile.append("<b>avrdude fehlt</b> – zum Aufspielen. " + werkzeuge.HINWEISE["avrdude"])
        self.pio_lab.setText("<br>".join(teile))
        self.pio_knopf.setVisible(not pio)
        self.pio_knopf.setEnabled(bool(geraete.pipx_befehl()))
        self.pio_box.setVisible(bool(teile))

    def pio_installieren(self):
        b = geraete.pipx_befehl()
        if not b:
            fehler(self, "pipx fehlt. " + werkzeuge.HINWEISE["pipx"]); return

        def fertig(code):
            self.werkzeuge_aktualisieren(); self._weiter(code == 0)
        self._starte([lambda: self._prozess_kette([b], fertig)], "PlatformIO installieren")

    # ------------------------------------------------------------------ Abläufe
    def _beschaeftigt(self, ja: bool):
        for b in (self.b_bauen, self.b_alles, self.b_hex, self.b_eeprom, self.k_holen, self.k_fetch, self.pio_knopf,
                  self.b_diff, self.var_wahl, self.b_imp, self.b_umb, self.b_dup):
            b.setEnabled(not ja)
        self.b_abbr.setEnabled(ja)
        self.b_del.setEnabled(not ja and self.v is not None and not self.v.eingebaut)
        if not ja:
            self.pio_knopf.setEnabled(bool(geraete.pipx_befehl()))
            self.k_holen.setEnabled(bool(werkzeuge.finden("git")))

    def _starte(self, schritte, name):
        if self._schritte or self.lauf.laeuft():
            fehler(self, "Es läuft schon etwas. Bitte warten oder abbrechen."); return
        self._name = name
        self._aktiv = True
        self._taetigkeit = f"Firmware: {name} läuft"
        self._nr += 1
        self._schritte = list(schritte)
        self._beschaeftigt(True)
        self._weiter(True)

    def _weiter(self, ok=True):
        if not ok:
            self._ende(False); return
        if not self._schritte:
            self._ende(True); return
        s = self._schritte.pop(0)
        try:
            s()
        except (quelle.QuellFehler, optionen.OptionFehler) as e:
            self._log("FEHLER: " + str(e)); self._ergebnis(False, str(e)); self._ende(False)
        except Exception:
            self._log(traceback.format_exc()); self._ende(False)

    def _ende(self, ok):
        self._aktiv = False
        self._taetigkeit = ""
        self._schritte = []
        self._bei_fertig = None
        self._beschaeftigt(False)
        self._status(f"{self._name}: {'fertig' if ok else 'nicht geklappt'}")
        if self._monitor_wieder:
            self._monitor_wieder = False
            if self.zeitgeber.isActive():          # Seite ist gerade sichtbar
                QTimer.singleShot(1500, self.monitor_start)
            else:                                  # erst beim nächsten Betreten
                self._monitor_beim_verlassen = True

    def abbrechen(self):
        self._nr += 1
        self._schritte = []
        self._bei_fertig = None
        self.lauf.abbrechen()
        self._log("(abgebrochen)")
        self._ende(False)

    def _prozess_kette(self, befehle, fertig, env=None):
        self._gesammelt.clear()
        self._bei_fertig = fertig
        self.lauf.kette(befehle, env=env)

    def _lauf_fertig(self, code):
        f, self._bei_fertig = self._bei_fertig, None
        if f:
            f(code)

    def _ergebnis(self, ok: bool, text: str):
        self.ergebnis.setText(("✔ " if ok else "✘ ") + text)
        self.ergebnis.setStyleSheet(
            f"background:{'#8fc13a' if ok else '#c62828'}; color:{'#16260d' if ok else 'white'};"
            "font-size:16px; font-weight:600; padding:10px; border-radius:6px;")
        self.ergebnis.show()

    # Schritte ---------------------------------------------------------------
    def _s_vorbereiten(self):
        self._vorb = self._vorbereiten()
        self._weiter(True)

    def _s_bauen_firmware(self):
        self._taetigkeit = "Firmware wird gebaut"
        self._log(f"== Firmware bauen ({self._vorb.umgebung}) ==")
        self.groesse_lab.setText("Baue … (beim ersten Mal lädt PlatformIO Bibliotheken, das dauert etwas)")
        self._s_pio(self._vorb.ordner, self._vorb.umgebung, groesse=True)

    def _s_bauen_eeprom(self):
        self._log("== EEPROM-Löscher bauen ==")
        self._eeprom_dir = quelle.eeprom_projekt()
        self._s_pio(self._eeprom_dir, None, groesse=False)

    def _s_pio(self, projekt, env, groesse):
        pio = geraete.pio_finden()
        if not pio:
            raise quelle.QuellFehler("PlatformIO fehlt – oben „PlatformIO installieren“ drücken.")

        def fertig(code):
            if groesse:
                g = geraete.groesse_lesen("\n".join(self._gesammelt))
                t = g.text()
                if g.zu_gross:
                    self.groesse_lab.setText(f"<span style='color:#c62828'><b>Zu groß für den Nano!</b> {t}</span>"
                                             "<br>Weniger Funktionen einschalten oder Meldungen (Log) sparsamer.")
                    self._ergebnis(False, "Firmware ist zu groß für den Nano.")
                    self._weiter(False); return
                self.groesse_lab.setText(("<b>Gebaut.</b> " + t) if t else "")
            if code != 0:
                self._ergebnis(False, "Bauen fehlgeschlagen (Details im Protokoll).")
            self._weiter(code == 0)
        self._prozess_kette([geraete.pio_bau_befehl(pio, projekt, env)], fertig, env=geraete.PIO_ENV)

    def _s_bau_ok(self):
        self._ergebnis(True, f"Gebaut: {quelle.hex_pfad(self._vorb.umgebung)}")
        self._weiter(True)

    def _s_aufspielen(self, hex_fn, was="Firmware"):
        hexdatei = Path(hex_fn())
        if not hexdatei.is_file():
            raise quelle.QuellFehler(f"HEX-Datei fehlt: {hexdatei}")
        port = self._port_bereit()
        avrdude, conf = geraete.avrdude_finden()
        if not avrdude:
            raise quelle.QuellFehler("avrdude fehlt. " + werkzeuge.HINWEISE["avrdude"])
        self._monitor_freigeben(port)
        bauds = geraete.bauds(self.bootloader.currentData(), self.fo.get("baud_gut"))
        self._taetigkeit = f"{was} wird auf den Nano aufgespielt"
        self._log(f"== {was} aufspielen auf {port} ==")

        def versuch():
            baud = bauds.pop(0)

            def fertig(code):
                text = "\n".join(self._gesammelt)
                ok, meldung = geraete.avrdude_deuten(text)
                if code == 0:
                    self.fo["baud_gut"] = baud; self._speichern()
                    self._log(f"(Bootloader-Geschwindigkeit {baud})")
                    self._ergebnis(True, f"{was}: {meldung if ok else 'aufgespielt'}")
                    self._weiter(True); return
                if bauds:
                    self._log(f"-- mit {baud} nicht geklappt, versuche {bauds[0]} --")
                    versuch(); return
                self._ergebnis(False, f"{was}: {meldung}")
                self._weiter(False)
            self._prozess_kette([geraete.avrdude_befehl(avrdude, port, baud, hexdatei, conf)], fertig)
        versuch()

    def _s_warten(self, ms):
        self._log(f"(warte {ms // 1000} s, bis der Nano neu gestartet ist)")
        nr = self._nr
        QTimer.singleShot(ms, lambda: self._weiter(True) if nr == self._nr else None)

    def _port_bereit(self) -> str:
        port = self.port_wahl.currentData() or ""
        if not port:
            raise quelle.QuellFehler("Kein Nano gefunden. USB-Kabel stecken (Datenkabel, kein reines Ladekabel).")
        z = geraete.zugriff_pruefen(port)
        if not z.ok:
            raise quelle.QuellFehler(z.text + (f"\n{z.befehl}" if z.befehl else ""))
        return port

    def _nur_classic(self):
        if self.platine.currentData() != "TonUINO_Classic":
            raise quelle.QuellFehler("Aufspielen geht hier nur für den Arduino Nano (Platine „TonUINO Classic“). "
                                     "Für andere Platinen „Nur bauen“ verwenden.")

    # Knöpfe -----------------------------------------------------------------
    def nur_bauen(self):
        self.ergebnis.hide()
        self._starte([self._s_vorbereiten, self._s_bauen_firmware, self._s_bau_ok], "Bauen")

    def bauen_und_aufspielen(self):
        self.ergebnis.hide()
        try:
            self._nur_classic(); self._port_bereit()
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return
        self._starte([self._s_vorbereiten, self._s_bauen_firmware,
                      lambda: self._s_aufspielen(lambda: quelle.hex_pfad(self._vorb.umgebung))],
                     "Bauen und aufspielen")

    def hex_aufspielen(self):
        try:
            self._port_bereit()
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return
        start = self.fo.get("hex_datei") or str(quelle.bau_ordner())
        d, _ = QFileDialog.getOpenFileName(self, "Fertige Firmware wählen", start, "Intel-HEX (*.hex);;Alle (*)")
        if not d:
            return
        self.fo["hex_datei"] = d; self._speichern()
        self.ergebnis.hide()
        self._starte([lambda: self._s_aufspielen(lambda: d, Path(d).name)], "Aufspielen")

    def eeprom_loeschen(self):
        try:
            self._nur_classic(); self._port_bereit()
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return
        if not frage(self, "EEPROM löschen?",
                     "Der Speicher der Box wird komplett gelöscht.\n\n"
                     "Dabei gehen ALLE Einstellungen aus dem Admin-Menü verloren: Lautstärken, Standby-Zeit, "
                     "Kurzwahl-Tasten, Admin-PIN, angelernte Sonderkarten-Einstellungen.\n"
                     "Die Musikkarten selbst funktionieren danach weiter.\n\n"
                     "Danach wird die Firmware mit den aktuellen Einstellungen neu gebaut und aufgespielt.\n\n"
                     "Wirklich löschen?"):
            return
        self.ergebnis.hide()
        # Erst alles bauen; erst wenn beides gebaut ist, wird der Nano angefasst. Sonst bliebe bei einem
        # Baufehler der Löscher auf dem Nano und die Box wäre ohne Firmware.
        self._starte(self._eeprom_schritte(),
                     "EEPROM löschen")

    def _eeprom_schritte(self):
        return [self._s_vorbereiten, self._s_bauen_firmware, self._s_bauen_eeprom,
                lambda: self._s_aufspielen(lambda: quelle.eeprom_hex(self._eeprom_dir), "EEPROM-Löscher"),
                lambda: self._s_warten(3000),
                lambda: self._s_aufspielen(lambda: quelle.hex_pfad(self._vorb.umgebung))]

    # ------------------------------------------------------------------ für das Hauptfenster
    def beschaeftigt(self) -> str:
        """Leer, wenn nichts läuft – sonst, was gerade passiert (Nachfrage beim Schließen)."""
        if not self._aktiv and not self.lauf.laeuft():
            return ""
        return self._taetigkeit or f"Firmware: {getattr(self, '_name', 'Vorgang')} läuft"

    def abbrechen_fuer_ende(self):
        """Beim Beenden: laufende Programme stoppen, Monitor schließen."""
        self.zeitgeber.stop()
        if self._aktiv or self.lauf.laeuft():
            self.abbrechen()
        self.monitor_stopp()
        self._monitor_beim_verlassen = self._monitor_wieder = False

    # ------------------------------------------------------------------ Monitor
    def _tab_monitor(self):
        w = QWidget(); v = QVBoxLayout(w)
        h = QHBoxLayout()
        self.m_knopf = _knopf("Start", self.monitor_umschalten, "haupt")
        h.addWidget(self.m_knopf)
        h.addWidget(_knopf("Leeren", lambda: self.monitor_text.clear()))
        h.addWidget(QLabel(f"{geraete.MONITOR_BAUD} Baud")); h.addStretch()
        v.addLayout(h)
        v.addWidget(_hinweis("Zeigt, was der Nano über USB meldet (z. B. welche Karte erkannt wurde). "
                             "Beim Öffnen startet der Nano neu. Zum Aufspielen wird der Monitor kurz geschlossen."))
        self.monitor_text = Protokoll()
        v.addWidget(self.monitor_text, 1)
        if QSerialPort is None:
            self.m_knopf.setEnabled(False)
            v.addWidget(_hinweis("QtSerialPort fehlt in dieser PySide6-Installation."))
        return w

    def monitor_laeuft(self) -> bool:
        return self.serial is not None and self.serial.isOpen()

    def monitor_umschalten(self):
        self.monitor_stopp() if self.monitor_laeuft() else self.monitor_start()

    def monitor_start(self):
        if QSerialPort is None or self.monitor_laeuft():
            return
        try:
            port = self._port_bereit()
        except quelle.QuellFehler as e:
            fehler(self, str(e)); return
        s = QSerialPort(self)
        s.setPortName(port)
        s.setBaudRate(geraete.MONITOR_BAUD)
        s.readyRead.connect(self._monitor_lesen)
        if not s.open(QIODevice.ReadWrite):
            self.monitor_text.zeile(f"Port {port} lässt sich nicht öffnen: {s.errorString()}")
            return
        self.serial = s; self._serial_rest = b""
        self.monitor_text.zeile(f"--- verbunden mit {port} ---")
        self.m_knopf.setText("Stopp")

    def monitor_stopp(self):
        if self.serial is not None:
            if self.serial.isOpen():
                self.serial.close()
                self.monitor_text.zeile("--- getrennt ---")
            self.serial.deleteLater()
            self.serial = None
        self.m_knopf.setText("Start")

    def _monitor_freigeben(self, port):
        if self.monitor_laeuft():
            self._log("(serieller Monitor wird fürs Aufspielen geschlossen)")
            self._monitor_wieder = True
            self.monitor_stopp()

    def _monitor_lesen(self):
        daten = self._serial_rest + bytes(self.serial.readAll())
        *zeilen, self._serial_rest = daten.replace(b"\r", b"").split(b"\n")
        for z in zeilen:
            self.monitor_text.zeile(z.decode("utf-8", "replace"))
