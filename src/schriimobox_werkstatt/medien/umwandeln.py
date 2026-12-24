"""Zielformat und Aufbereiten (Logik wie sd-karte/werkzeug/aufbereiten.sh).

aufbereiten.sh macht pro Datei:
  1. dekodieren nach 44,1 kHz Stereo, Lautheit (EBU R128, integriert) messen
  2. gain = ZIEL - I, begrenzt auf -20 … +12 dB (bei I <= -60 → 0)
  3. volume=gain + alimiter=limit=0.89 (= -1 dBFS), libmp3lame 128 kbit/s CBR,
     -id3v2_version 0 -write_id3v1 0 -write_xing 0 (keine Tags, kein Cover)
Die Messung erfolgt immer als Stereo, auch wenn das Ziel Mono ist: Auf der Box
klingt eine Mono-Datei dann genauso laut wie eine Stereo-Datei.
"""
from __future__ import annotations
import math
import os
import subprocess
import sys
from dataclasses import dataclass, asdict, fields
from pathlib import Path

from .. import werkzeuge

# Unter Windows kein schwarzes Konsolenfenster pro ffmpeg-Aufruf
KEIN_FENSTER = {"creationflags": 0x08000000} if sys.platform == "win32" else {}

BITRATEN = [64, 96, 112, 128, 160, 192, 256, 320]
ABTASTRATEN = [22050, 32000, 44100, 48000]


@dataclass
class Zielformat:
    bitrate_k: int = 128
    abtastrate: int = 44100
    kanaele: int = 2
    lufs: float = -18.0
    spitze_dbfs: float = -1.0
    tags_entfernen: bool = True
    # Alben: ein gemeinsamer Pegel für den ganzen Ordner (Lieder behalten ihren
    # Lautstärkeunterschied). Hörspiele: jede Folge einzeln angleichen.
    album_gemeinsam: bool = True

    @classmethod
    def aus_dict(cls, d: dict | None) -> "Zielformat":
        z = cls()
        for f in fields(cls):
            if d and f.name in d:
                try:
                    setattr(z, f.name, type(getattr(z, f.name))(d[f.name]))
                except (TypeError, ValueError):
                    pass
        return z

    def als_dict(self) -> dict:
        return asdict(self)

    @property
    def limit_linear(self) -> float:
        """alimiter-Grenze (linear). -1 dBFS → 0,891 (aufbereiten.sh: 0.89)."""
        return round(max(0.0625, min(1.0, 10 ** (self.spitze_dbfs / 20))), 4)

    def beschreibung(self) -> str:
        k = "Stereo" if self.kanaele == 2 else "Mono"
        t = ", ohne Tags/Cover" if self.tags_entfernen else ""
        return (f"MP3 {self.bitrate_k} kbit/s CBR, {self.abtastrate/1000:g} kHz, {k}, "
                f"{self.lufs:g} LUFS, Spitze {self.spitze_dbfs:g} dBFS{t}").replace(".", ",")


def ffmpeg() -> str:
    return werkzeuge.finden("ffmpeg") or "ffmpeg"


def gain_fuer(lufs: float | None, ziel: float) -> float:
    """Wie aufbereiten.sh: round(max(-20, min(12, ziel - I)), 2), bei I <= -60 → 0."""
    if lufs is None or not math.isfinite(lufs) or lufs <= -60:
        return 0.0
    return round(max(-20.0, min(12.0, ziel - lufs)), 2)


def album_lautheit(werte: list[tuple[float | None, float | None]]) -> float | None:
    """Gemeinsame Lautheit mehrerer Dateien [(LUFS, Dauer s)] – energetisch nach Dauer gewichtet."""
    summe = 0.0; dauer = 0.0
    for l, d in werte:
        if l is None or l <= -60 or not math.isfinite(l):
            continue
        d = d if d and d > 0 else 1.0
        summe += d * 10 ** (l / 10); dauer += d
    if dauer <= 0:
        return None
    return round(10 * math.log10(summe / dauer), 2)


def befehl(quelle: Path, ziel: Path, zf: Zielformat, gain: float) -> list[str]:
    layout = "stereo" if zf.kanaele == 2 else "mono"
    filt = (f"aresample={zf.abtastrate},aformat=sample_rates={zf.abtastrate}:channel_layouts={layout},"
            f"volume={gain}dB,alimiter=limit={zf.limit_linear}:level=false:latency=true")
    b = [ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", str(quelle), "-map", "0:a:0"]
    if zf.tags_entfernen:
        b += ["-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    else:
        b += ["-map", "0:v:0?", "-c:v", "copy", "-map_metadata", "0"]
    b += ["-af", filt, "-c:a", "libmp3lame", "-b:a", f"{zf.bitrate_k}k",
          "-ar", str(zf.abtastrate), "-ac", str(zf.kanaele)]
    if zf.tags_entfernen:
        b += ["-id3v2_version", "0", "-write_id3v1", "0"]
    else:
        b += ["-id3v2_version", "3"]
    b += ["-write_xing", "0", "-f", "mp3", str(ziel)]
    return b


@dataclass
class Ergebnis:
    quelle: str
    ziel: str
    ok: bool
    gain: float = 0.0
    lufs_vorher: float | None = None
    meldung: str = ""


def umwandeln(quelle: Path, ziel: Path, zf: Zielformat, lufs: float | None = None,
              gain: float | None = None, abbruch=None) -> Ergebnis:
    """Eine Datei aufbereiten. Schreibt erst eine .tmp-Datei und ersetzt dann `ziel`.
    `quelle` wird nie verändert (außer quelle == ziel, dann wird sie ersetzt)."""
    from .analyse import lautheit
    quelle = Path(quelle); ziel = Path(ziel)
    if gain is None:
        if lufs is None:
            lufs, _ = lautheit(quelle)
        gain = gain_fuer(lufs, zf.lufs)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.stem + ".tmp.mp3")
    try:
        p = subprocess.Popen(befehl(quelle, tmp, zf, gain), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **KEIN_FENSTER)
        while True:
            try:
                _, err = p.communicate(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if abbruch is not None and abbruch.is_set():
                    p.kill(); p.communicate()
                    tmp.unlink(missing_ok=True)
                    return Ergebnis(str(quelle), str(ziel), False, gain, lufs, "abgebrochen")
        if p.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            os.replace(tmp, ziel)
            return Ergebnis(str(quelle), str(ziel), True, gain, lufs, f"OK {gain:+.2f} dB")
        tmp.unlink(missing_ok=True)
        return Ergebnis(str(quelle), str(ziel), False, gain, lufs,
                        (err or b"").decode("utf-8", "replace").strip()[-400:] or "ffmpeg-Fehler")
    except OSError as e:
        tmp.unlink(missing_ok=True)
        return Ergebnis(str(quelle), str(ziel), False, gain, lufs, f"ffmpeg nicht startbar: {e}")


def cover_herausziehen(quelle: Path, ziel_jpg: Path) -> bool:
    """Eingebettetes Cover als JPEG speichern."""
    ziel_jpg = Path(ziel_jpg); ziel_jpg.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([ffmpeg(), "-nostdin", "-v", "error", "-y", "-i", str(quelle), "-an",
                            "-map", "0:v:0", "-frames:v", "1", "-f", "image2", "-c:v", "mjpeg", str(ziel_jpg)],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **KEIN_FENSTER)
    except (OSError, subprocess.TimeoutExpired):
        return False
    if r.returncode == 0 and ziel_jpg.exists() and ziel_jpg.stat().st_size > 0:
        return True
    ziel_jpg.unlink(missing_ok=True)
    return False
