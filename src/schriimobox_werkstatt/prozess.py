"""Externe Programme laufen lassen, ohne dass das Fenster einfriert.

    lauf = Lauf(self.protokoll)            # Protokoll-Widget (QPlainTextEdit)
    lauf.fertig.connect(lambda code: ...)
    lauf.start(["ffmpeg", "-i", ...])       # oder lauf.kette([[...], [...]])
"""
from __future__ import annotations
from PySide6.QtCore import QObject, QProcess, Signal, QProcessEnvironment
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QPlainTextEdit


class Protokoll(QPlainTextEdit):
    """Einfaches Ausgabefenster für Befehle."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(20000)
        f = QFont("monospace"); f.setStyleHint(QFont.Monospace); self.setFont(f)

    def zeile(self, text: str):
        self.appendPlainText(text.rstrip("\n"))
        sb = self.verticalScrollBar(); sb.setValue(sb.maximum())


class Lauf(QObject):
    ausgabe = Signal(str)     # jede Zeile
    fertig = Signal(int)      # Rückgabewert (0 = gut) des letzten Befehls

    def __init__(self, protokoll: Protokoll | None = None, parent=None):
        super().__init__(parent)
        self.protokoll = protokoll
        self.p: QProcess | None = None
        self._rest: list[list[str]] = []
        self._cwd = None
        self._env: dict | None = None
        if protokoll is not None:
            self.ausgabe.connect(protokoll.zeile)

    def laeuft(self) -> bool:
        return self.p is not None and self.p.state() != QProcess.NotRunning

    def start(self, befehl: list[str], cwd: str | None = None, env: dict | None = None):
        self.kette([befehl], cwd, env)

    def kette(self, befehle: list[list[str]], cwd: str | None = None, env: dict | None = None):
        """Mehrere Befehle nacheinander; bricht beim ersten Fehler ab."""
        self._rest = list(befehle); self._cwd = cwd; self._env = env
        self._naechster()

    def _naechster(self):
        b = self._rest.pop(0)
        self.ausgabe.emit("$ " + " ".join(b))
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.MergedChannels)
        if self._cwd:
            p.setWorkingDirectory(str(self._cwd))
        if self._env:
            e = QProcessEnvironment.systemEnvironment()
            for k, v in self._env.items():
                e.insert(k, str(v))
            p.setProcessEnvironment(e)
        p.readyReadStandardOutput.connect(lambda: self._lesen(p))
        p.finished.connect(lambda code, _s: self._ende(code))
        p.errorOccurred.connect(lambda err: self._fehler(err, b))
        self.p = p
        p.start(b[0], b[1:])

    def _lesen(self, p):
        roh = bytes(p.readAllStandardOutput()).decode("utf-8", "replace")
        for z in roh.replace("\r", "\n").splitlines():
            if z.strip():
                self.ausgabe.emit(z)

    def _fehler(self, err, b):
        if err == QProcess.FailedToStart:
            self.ausgabe.emit(f"FEHLER: Programm „{b[0]}“ konnte nicht gestartet werden (installiert?).")
            self._rest = []
            self.fertig.emit(-1)

    def _ende(self, code: int):
        if code == 0 and self._rest:
            self._naechster(); return
        if code != 0:
            self.ausgabe.emit(f"(beendet mit Fehlercode {code})")
        self._rest = []
        self.fertig.emit(code)

    def abbrechen(self):
        self._rest = []
        if self.laeuft():
            self.p.kill()
