"""Einstellungen der Werkstatt (JSON in ~/.config/schriimobox-werkstatt/einstellungen.json).

Die Werkstatt enthält selbst KEINE privaten Daten. Alles Persönliche (Musik,
Cover, Kartenliste, Platine, Firmware-Anpassungen) liegt im *Projektordner*
des Nutzers, dessen Pfad hier gespeichert wird.
"""
from __future__ import annotations
import json
import os
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path


def konfig_ordner() -> Path:
    if sys.platform == "win32":
        basis = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
    else:
        basis = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    p = basis / "schriimobox-werkstatt"
    p.mkdir(parents=True, exist_ok=True)
    return p


def daten_ordner() -> Path:
    """Ablage für Zwischenspeicher, Firmware-Klon usw."""
    if sys.platform == "win32":
        basis = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        basis = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    p = basis / "schriimobox-werkstatt"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Einstellungen:
    # Wurzel des Projekts (z. B. ~/Schriimobox). Leer = nicht gesetzt.
    projekt: str = ""
    # Ordner, dessen Inhalt 1:1 auf die SD-Karte kommt (mp3/, advert/, 01..99)
    sd_quelle: str = ""          # leer = <projekt>/SDKarte - schlank
    kartenplan: str = ""         # leer = <projekt>/sd-karte/werkzeug/plan.json
    cover: str = ""              # leer = <projekt>/sd-karte/cover
    platine: str = ""            # leer = <projekt>/platine
    firmware: str = ""           # leer = <projekt>/firmware
    anleitung: str = ""          # leer = <projekt>/doku
    sd_name: str = "SCHRIIMOBOX" # Datenträgername beim Formatieren (max. 11 Zeichen)
    widmung: str = ""            # Text unten auf Kartenaufklebern, z. B. "Für unsere Schriimobox"
    # Audio-Ziel (Voreinstellung wie bisher erprobt)
    audio: dict = field(default_factory=lambda: {
        "bitrate_k": 128, "abtastrate": 44100, "kanaele": 2,
        "lufs": -18.0, "spitze_dbfs": -1.0, "tags_entfernen": True,
        "album_gemeinsam": True,
    })
    firmware_optionen: dict = field(default_factory=dict)
    zuletzt_seite: str = ""

    # ---- abgeleitete Pfade -------------------------------------------------
    def _p(self, wert: str, standard: str) -> Path | None:
        if wert:
            return Path(wert).expanduser()
        if self.projekt:
            return Path(self.projekt).expanduser() / standard
        return None

    @property
    def pfad_sd_quelle(self): return self._p(self.sd_quelle, "SDKarte - schlank")
    @property
    def pfad_kartenplan(self): return self._p(self.kartenplan, "sd-karte/werkzeug/plan.json")
    @property
    def pfad_cover(self): return self._p(self.cover, "sd-karte/cover")
    @property
    def pfad_platine(self): return self._p(self.platine, "platine")
    @property
    def pfad_firmware(self): return self._p(self.firmware, "firmware")
    @property
    def pfad_anleitung(self): return self._p(self.anleitung, "doku")
    @property
    def pfad_zwischenspeicher(self) -> Path:
        """Neue Audiodateien landen erst hier (pro Projekt), bevor sie einsortiert werden.

        Wirft OSError, wenn der Projektordner gesetzt, aber nicht erreichbar ist
        (z. B. Laufwerk nicht eingehängt, Tippfehler) – dann wird NICHTS angelegt."""
        if self.projekt:
            proj = Path(self.projekt).expanduser()
            if not proj.is_dir():
                raise OSError(f"Projektordner nicht gefunden: {proj}")
            p = proj / "werkstatt-zwischenspeicher"
        else:
            p = daten_ordner() / "zwischenspeicher"
        p.mkdir(exist_ok=True)
        return p


_DATEI = None
_AKTUELL: Einstellungen | None = None


def datei() -> Path:
    return Path(os.environ.get("SCHRIIMOBOX_WERKSTATT_KONFIG", konfig_ordner() / "einstellungen.json"))


def laden() -> Einstellungen:
    """Liest die Einstellungen. Eine kaputte Datei wird beiseitegelegt
    (einstellungen.json.kaputt-…) statt still überschrieben."""
    global _AKTUELL
    e = Einstellungen()
    d = datei()
    try:
        text = d.read_text(encoding="utf-8")
    except OSError:
        text = None
    if text is not None:
        try:
            roh = json.loads(text)
            if not isinstance(roh, dict):
                raise ValueError("keine JSON-Tabelle")
        except ValueError:
            import time
            try:
                d.replace(d.with_name(d.name + ".kaputt-" + time.strftime("%Y%m%d-%H%M%S")))
            except OSError:
                pass
            roh = {}
        standard = Einstellungen()
        for k, v in roh.items():
            if not hasattr(e, k):
                continue
            alt = getattr(standard, k)
            if isinstance(alt, dict):
                if isinstance(v, dict):
                    # Typen der bekannten Schlüssel erhalten (z. B. bitrate_k bleibt Zahl)
                    for kk, vv in v.items():
                        if kk in alt and not isinstance(vv, type(alt[kk])) and not (
                                isinstance(alt[kk], float) and isinstance(vv, int) and not isinstance(vv, bool)):
                            continue
                        getattr(e, k)[kk] = vv
            elif isinstance(v, type(alt)):
                setattr(e, k, v)
    _AKTUELL = e
    return e


def aktuell() -> Einstellungen:
    return _AKTUELL or laden()


def speichern(e: Einstellungen | None = None) -> None:
    e = e or aktuell()
    d = datei()
    tmp = d.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(e), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(d)
