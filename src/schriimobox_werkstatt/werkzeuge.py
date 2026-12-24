"""Externe Programme finden (ffmpeg, avrdude, PlatformIO, kicad-cli ...)."""
from __future__ import annotations
import shutil
import sys
from pathlib import Path

HINWEISE = {
    "ffmpeg":    "Audio umwandeln.  Linux: sudo apt install ffmpeg",
    "ffprobe":   "Audio untersuchen (gehört zu ffmpeg).  Linux: sudo apt install ffmpeg",
    "avrdude":   "Firmware auf den Nano spielen.  Linux: sudo apt install avrdude",
    "pio":       "Firmware bauen (PlatformIO).  Linux: pipx install platformio",
    "pipx":      "Python-Programme installieren (für PlatformIO).  Linux: sudo apt install pipx",
    "git":       "Firmware-Quellen holen.  Linux: sudo apt install git",
    "pkexec":    "Rechte zum Formatieren der SD-Karte.  Linux: sudo apt install pkexec (bzw. policykit-1)",
    "lsblk":     "SD-Karten erkennen.  Linux: sudo apt install util-linux",
    "kicad-cli": "Netzliste aus dem Schaltplan lesen (optional, KiCad 8/9).",
    "udisksctl": "SD-Karte einhängen/formatieren.  Linux: sudo apt install udisks2",
    "mkfs.vfat": "SD-Karte als FAT32 formatieren.  Linux: sudo apt install dosfstools",
}

if sys.platform == "win32":
    _EXTRA = [Path.home() / ".platformio/penv/Scripts", Path.home() / ".local/bin"]
else:
    _EXTRA = [Path.home() / ".local/bin", Path.home() / ".platformio/penv/bin", Path("/usr/sbin"), Path("/sbin")]


def finden(name: str) -> str | None:
    p = shutil.which(name)
    if p:
        return p
    endung = ".exe" if sys.platform == "win32" else ""
    for d in _EXTRA:
        k = d / (name + endung)
        if k.exists():
            return str(k)
    return None


def status() -> dict[str, str | None]:
    return {n: finden(n) for n in HINWEISE}
