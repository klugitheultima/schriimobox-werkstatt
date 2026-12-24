"""Seite Einstellungen: Projektordner, Pfade, Audio-Ziel, Werkzeug-Status."""
from __future__ import annotations
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget, QComboBox)

from .. import config, werkzeuge
from ..stil import titel

# (Feldname in config.Einstellungen, Beschriftung, Name der abgeleiteten Eigenschaft, Standard-Unterordner)
PFADE = [
    ("projekt", "Projektordner", None, ""),
    ("sd_quelle", "SD-Karten-Inhalt", "pfad_sd_quelle", "SDKarte - schlank"),
    ("kartenplan", "Kartenplan (plan.json)", "pfad_kartenplan", "sd-karte/werkzeug/plan.json"),
    ("cover", "Cover-Bilder", "pfad_cover", "sd-karte/cover"),
    ("platine", "Platine", "pfad_platine", "platine"),
    ("firmware", "Firmware", "pfad_firmware", "firmware"),
    ("anleitung", "Anleitung / Handbuch (PDF)", "pfad_anleitung", "doku"),
]


class PfadFeld(QWidget):
    """Eingabezeile + Auswahlknopf + grau der abgeleitete Pfad."""
    def __init__(self, name, beschriftung, eigenschaft, standard, ist_datei=False, holen=None):
        super().__init__()
        self.name, self.eigenschaft, self.standard = name, eigenschaft, standard
        self.ist_datei, self.holen = ist_datei, holen
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(2)
        z = QHBoxLayout()
        self.eingabe = QLineEdit()
        self.eingabe.setPlaceholderText("leer = Standard aus dem Projektordner" if eigenschaft else
                                        "noch nicht gesetzt")
        self.knopf = QPushButton("Auswählen …")
        self.knopf.clicked.connect(self._waehlen)
        z.addWidget(self.eingabe, 1); z.addWidget(self.knopf)
        l.addLayout(z)
        self.info = QLabel(); self.info.setProperty("rolle", "hinweis"); self.info.setWordWrap(True)
        l.addWidget(self.info)
        self.eingabe.textChanged.connect(lambda _t: self.aktualisieren())

    def _waehlen(self):
        start = self.eingabe.text() or (self.holen() if self.holen else "") or str(Path.home())
        if self.ist_datei:
            p, _ = QFileDialog.getOpenFileName(self, "Datei wählen", start, "plan.json (*.json);;Alle (*)")
        else:
            p = QFileDialog.getExistingDirectory(self, "Ordner wählen", start)
        if p:
            self.eingabe.setText(p)

    def aktualisieren(self, projekt: str | None = None):
        t = self.eingabe.text().strip()
        if t:
            pfad = Path(t).expanduser()
            kopf = ""
        elif self.eigenschaft:
            proj = (projekt if projekt is not None else self.holen()) if self.holen else ""
            pfad = Path(proj).expanduser() / self.standard if proj else None
            kopf = "Standard: "
        else:
            pfad, kopf = None, ""
        if pfad is None:
            self.info.setText("Kein Pfad (Projektordner fehlt)" if self.eigenschaft else "Noch kein Projektordner gewählt.")
            return
        da = pfad.exists()
        self.info.setText(f"{kopf}{pfad}  -  {'vorhanden' if da else 'nicht gefunden'}")
        self.info.setStyleSheet("color: #2e8540;" if da else "color: #b7791f;")


class Seite(QWidget):
    TITEL = "Einstellungen"
    SYMBOL = "einstellungen"
    KURZ = "Projektordner, Pfade, Werkzeuge"

    def __init__(self, fenster):
        super().__init__()
        self.fenster = fenster
        aussen = QVBoxLayout(self)
        aussen.addWidget(titel("Einstellungen",
            "Die Werkstatt enthält keine privaten Daten. Alles Persönliche liegt im Projektordner."))
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setFrameShape(QScrollArea.NoFrame)
        inhalt = QWidget(); sa.setWidget(inhalt)
        v = QVBoxLayout(inhalt)
        aussen.addWidget(sa, 1)

        gp = QGroupBox("Ordner")
        f = QFormLayout(gp)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.felder: dict[str, PfadFeld] = {}
        for name, text, eig, std in PFADE:
            pf = PfadFeld(name, text, eig, std, ist_datei=(name == "kartenplan"),
                          holen=None if name == "projekt" else (lambda: self.felder["projekt"].eingabe.text().strip()))
            self.felder[name] = pf
            f.addRow(text + ":", pf)
        self.felder["projekt"].eingabe.textChanged.connect(self._projekt_geaendert)
        v.addWidget(gp)

        gs = QGroupBox("SD-Karte und Aufkleber")
        f2 = QFormLayout(gs)
        self.sd_name = QLineEdit(); self.sd_name.setMaxLength(11)
        self.sd_name.setToolTip("Datenträgername beim Formatieren, höchstens 11 Zeichen (FAT32)")
        # Widmung wird nur an einer Stelle eingestellt: Seite „Karten & Aufkleber“
        self.widmung = QLabel(); self.widmung.setWordWrap(True)
        wz = QWidget(); wl = QHBoxLayout(wz); wl.setContentsMargins(0, 0, 0, 0)
        wl.addWidget(self.widmung, 1)
        wb = QPushButton("→ einstellen unter „Karten && Aufkleber“")
        wb.clicked.connect(lambda: self.fenster.gehe_zu("karten") if hasattr(self.fenster, "gehe_zu") else None)
        wl.addWidget(wb)
        f2.addRow("Name der SD-Karte:", self.sd_name)
        f2.addRow("Widmung auf Aufklebern:", wz)
        v.addWidget(gs)

        ga = QGroupBox("Audio-Ziel (so wird Musik umgewandelt)")
        f3 = QFormLayout(ga)
        self.bitrate = QSpinBox(); self.bitrate.setRange(32, 320); self.bitrate.setSuffix(" kbit/s")
        self.abtast = QComboBox(); [self.abtast.addItem(f"{x} Hz", x) for x in (22050, 32000, 44100, 48000)]
        self.kanaele = QComboBox(); self.kanaele.addItem("Mono", 1); self.kanaele.addItem("Stereo", 2)
        self.lufs = QDoubleSpinBox(); self.lufs.setRange(-40, -5); self.lufs.setSingleStep(0.5); self.lufs.setSuffix(" LUFS")
        self.spitze = QDoubleSpinBox(); self.spitze.setRange(-10, 0); self.spitze.setSingleStep(0.5); self.spitze.setSuffix(" dBFS")
        self.tags = QCheckBox("Tags und eingebettete Cover entfernen")
        for t, w in (("Bitrate:", self.bitrate), ("Abtastrate:", self.abtast), ("Kanäle:", self.kanaele),
                     ("Ziel-Lautheit:", self.lufs), ("Spitzenpegel:", self.spitze), ("", self.tags)):
            f3.addRow(t, w)
        v.addWidget(ga)

        gw = QGroupBox("Werkzeuge")
        lw = QVBoxLayout(gw)
        self.tabelle = QTableWidget(0, 3)
        self.tabelle.setHorizontalHeaderLabels(["Programm", "Gefunden", "Wofür / Installation"])
        self.tabelle.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.tabelle.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tabelle.verticalHeader().setVisible(False)
        self.tabelle.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tabelle.setSelectionMode(QTableWidget.NoSelection)
        lw.addWidget(self.tabelle)
        neu = QPushButton("Neu suchen"); neu.clicked.connect(self._werkzeuge)
        lw.addWidget(neu, 0, Qt.AlignLeft)
        v.addWidget(gw)
        v.addStretch()

        z = QHBoxLayout()
        self.meldung = QLabel(); self.meldung.setProperty("rolle", "hinweis")
        sp = QPushButton("Speichern"); sp.setProperty("rolle", "haupt"); sp.clicked.connect(self.speichern)
        rs = QPushButton("Zurücksetzen"); rs.clicked.connect(self.laden)
        z.addWidget(self.meldung, 1); z.addWidget(rs); z.addWidget(sp)
        aussen.addLayout(z)
        self.laden()
        self._werkzeuge()

    # ---- Daten <-> Felder ----------------------------------------------------
    def _projekt_geaendert(self, _t=None):
        for n, pf in self.felder.items():
            if n != "projekt":
                pf.aktualisieren()

    def laden(self):
        e = config.aktuell()
        for n, pf in self.felder.items():
            pf.eingabe.setText(getattr(e, n))
        self.sd_name.setText(e.sd_name); self.widmung.setText(f"„{e.widmung}“" if e.widmung else "(keine)")
        a = e.audio
        self.bitrate.setValue(int(a.get("bitrate_k", 128)))
        for box, schl, std in ((self.abtast, "abtastrate", 44100), (self.kanaele, "kanaele", 2)):
            i = box.findData(int(a.get(schl, std))); box.setCurrentIndex(max(i, 0))
        self.lufs.setValue(float(a.get("lufs", -18.0))); self.spitze.setValue(float(a.get("spitze_dbfs", -1.0)))
        self.tags.setChecked(bool(a.get("tags_entfernen", True)))
        self._projekt_geaendert()
        for pf in self.felder.values():
            pf.aktualisieren()
        self.meldung.setText("")

    def speichern(self):
        e = config.aktuell()
        for n, pf in self.felder.items():
            setattr(e, n, pf.eingabe.text().strip())
        e.sd_name = self.sd_name.text().strip().upper() or "SCHRIIMOBOX"
        e.audio.update({"bitrate_k": self.bitrate.value(), "abtastrate": self.abtast.currentData(),
                        "kanaele": self.kanaele.currentData(), "lufs": self.lufs.value(),
                        "spitze_dbfs": self.spitze.value(), "tags_entfernen": self.tags.isChecked()})
        try:
            config.speichern(e)
        except OSError as ex:
            self.meldung.setText(f"Speichern fehlgeschlagen: {ex}")
            return
        self.meldung.setText("Gespeichert.")
        self.fenster.status("Einstellungen gespeichert")
        self.laden_nur_anzeige()

    def laden_nur_anzeige(self):
        self.sd_name.setText(config.aktuell().sd_name)
        for pf in self.felder.values():
            pf.aktualisieren()

    def _werkzeuge(self):
        st = werkzeuge.status()
        self.tabelle.setRowCount(len(st))
        for i, (n, pfad) in enumerate(st.items()):
            self.tabelle.setItem(i, 0, QTableWidgetItem(n))
            ok = QTableWidgetItem("ja" if pfad else "nein")
            ok.setForeground(Qt.darkGreen if pfad else Qt.red)
            self.tabelle.setItem(i, 1, ok)
            self.tabelle.setItem(i, 2, QTableWidgetItem(pfad or werkzeuge.HINWEISE[n]))
            if pfad:
                self.tabelle.item(i, 2).setToolTip(werkzeuge.HINWEISE[n])
        self.tabelle.resizeRowsToContents()
        self.tabelle.setMinimumHeight(30 + 28 * len(st))

    def betreten(self):
        # andere Seiten (z. B. SD-Karte → Zielformat) können Werte geändert haben
        config.laden()
        self.laden()
        self._werkzeuge()
