"""Nano finden, Zugriffsrechte prüfen, avrdude- und PlatformIO-Befehle bauen, Ausgaben deuten."""
from __future__ import annotations
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import werkzeuge

BAUD_NEU, BAUD_ALT = 115200, 57600
AUTO_BAUDS = [BAUD_NEU, BAUD_ALT]          # wie flash.sh: erst neuer, dann alter Bootloader
MONITOR_BAUD = 115200

# Bekannte USB-Seriell-Wandler auf Nanos (VID, PID) -> Name
WANDLER = {
    (0x1A86, 0x7523): "CH340",
    (0x1A86, 0x5523): "CH341",
    (0x1A86, 0x55D4): "CH9102",
    (0x0403, 0x6001): "FTDI FT232",
    (0x2341, 0x0043): "Arduino Uno/Original",
    (0x2341, 0x0058): "Arduino Nano Every",
    (0x10C4, 0xEA60): "CP210x",
}


@dataclass
class Port:
    geraet: str          # /dev/ttyUSB0 bzw. COM3
    beschreibung: str
    wandler: str = ""    # "CH340" usw., leer = unbekannt
    hwid: str = ""

    @property
    def wahrscheinlich_nano(self) -> bool:
        return bool(self.wandler)

    def anzeige(self) -> str:
        teil = f"{self.wandler} – wahrscheinlich der Nano" if self.wandler else self.beschreibung
        return f"{self.geraet}  ({teil})"


def ports(quelle=None) -> list[Port]:
    """Serielle Ports, wahrscheinliche Nanos zuerst. `quelle` ersetzt list_ports.comports (Tests)."""
    if quelle is None:
        from serial.tools import list_ports
        quelle = list_ports.comports
    out = []
    for p in quelle():
        dev = getattr(p, "device", "") or ""
        # Eingebaute serielle Schnittstellen ohne USB ignorieren (Linux /dev/ttyS*)
        if sys.platform != "win32" and re.match(r"^/dev/ttyS\d+$", dev) and not getattr(p, "vid", None):
            continue
        vid, pid = getattr(p, "vid", None), getattr(p, "pid", None)
        beschr = (getattr(p, "description", "") or "").strip()
        wandler = WANDLER.get((vid, pid), "") if vid is not None else ""
        if not wandler and re.search(r"CH34[01]", beschr, re.I):
            wandler = "CH340"
        if not beschr or beschr == "n/a":
            beschr = getattr(p, "product", None) or "unbekanntes Gerät"
        out.append(Port(dev, beschr, wandler, getattr(p, "hwid", "") or ""))
    out.sort(key=lambda x: (not x.wahrscheinlich_nano, x.geraet))
    return out


@dataclass
class Zugriff:
    ok: bool
    text: str = ""
    befehl: str = ""


def zugriff_pruefen(geraet: str) -> Zugriff:
    """Linux: darf der Benutzer den Port öffnen? Sonst Gruppe + Befehl nennen."""
    if sys.platform == "win32" or not geraet.startswith("/dev/"):
        return Zugriff(True)
    if not os.path.exists(geraet):
        return Zugriff(False, f"{geraet} ist nicht (mehr) da. USB-Kabel prüfen.")
    if os.access(geraet, os.R_OK | os.W_OK):
        return Zugriff(True)
    import grp
    import pwd
    try:
        gid = os.stat(geraet).st_gid
        gruppe = grp.getgrgid(gid).gr_name
        mitglieder = grp.getgrgid(gid).gr_mem
    except (KeyError, OSError):
        gid, gruppe, mitglieder = -1, "dialout", []
    nutzer = pwd.getpwuid(os.getuid()).pw_name
    if gid in os.getgroups():
        return Zugriff(False, f"Kein Zugriff auf {geraet}, obwohl du in „{gruppe}“ bist. "
                              "Benutzt ein anderes Programm den Port (Arduino-IDE, Monitor)?")
    in_gruppe_db = nutzer in mitglieder
    befehl = f"sudo usermod -aG {gruppe} {nutzer}"
    if in_gruppe_db:
        text = (f"Du bist schon in der Gruppe „{gruppe}“, aber noch nicht wirksam. "
                "Einmal abmelden und wieder anmelden (oder den Rechner neu starten).")
        return Zugriff(False, text, "")
    text = (f"Kein Zugriff auf {geraet}. Dein Benutzer muss in die Gruppe „{gruppe}“. "
            "Diesen Befehl einmal im Terminal ausführen, danach abmelden und wieder anmelden:")
    return Zugriff(False, text, befehl)


# --------------------------------------------------------------------------
# avrdude
# --------------------------------------------------------------------------
def avrdude_finden() -> tuple[str | None, str | None]:
    """(avrdude, avrdude.conf oder None). Fällt auf das PlatformIO-Paket zurück (Windows)."""
    a = werkzeuge.finden("avrdude")
    if a:
        return a, None
    paket = Path.home() / ".platformio" / "packages" / "tool-avrdude"
    exe = paket / ("avrdude.exe" if sys.platform == "win32" else "avrdude")
    if exe.exists():
        conf = next((c for c in (paket / "avrdude.conf", paket / "etc" / "avrdude.conf") if c.exists()), None)
        return str(exe), (str(conf) if conf else None)
    return None, None


def avrdude_befehl(avrdude: str, port: str, baud: int, hexdatei: str | Path, conf: str | None = None) -> list[str]:
    b = [avrdude]
    if conf:
        b += ["-C", conf]
    hx = str(hexdatei)
    if sys.platform == "win32" and re.match(r"^[A-Za-z]:", hx):
        # avrdude liest "C:..." als Speicherart:Datei – mit Formatangabe ist es eindeutig
        hx = hx.replace("\\", "/")
    b += ["-p", "atmega328p", "-c", "arduino", "-P", port, "-b", str(int(baud)), "-D",
          "-U", f"flash:w:{hx}:i"]
    return b


def bauds(modus: str | int, zuletzt_gut: int | None = None) -> list[int]:
    """'auto' -> [115200, 57600] (zuletzt geklappte zuerst), sonst feste Rate."""
    if str(modus) == "auto":
        r = list(AUTO_BAUDS)
        if zuletzt_gut in r:
            r.remove(zuletzt_gut); r.insert(0, zuletzt_gut)
        return r
    return [int(modus)]


def avrdude_deuten(text: str) -> tuple[bool, str]:
    """Ergebnis eines avrdude-Laufs in einfache Worte fassen."""
    m = re.search(r"(\d+) bytes of flash verified", text)
    if m:
        return True, f"Aufgespielt und geprüft: {int(m.group(1)):,} Byte".replace(",", ".")
    t = text.lower()
    if "permission denied" in t:
        return False, "Kein Zugriff auf den Port (Rechte, siehe Hinweis oben)."
    if "can't open device" in t or "cannot open port" in t or "could not open port" in t or "no such file" in t:
        return False, "Port lässt sich nicht öffnen – belegt (Monitor?) oder Nano abgezogen."
    if "verification error" in t or "content mismatch" in t:
        return False, "Prüfung fehlgeschlagen: Inhalt stimmt nicht. Nochmal versuchen."
    if "not in sync" in t or "not responding" in t or "protocol error" in t or "timeout" in t:
        return False, "Nano antwortet nicht (falsche Bootloader-Geschwindigkeit, Ladekabel ohne Daten?)."
    return False, "Aufspielen fehlgeschlagen (Details im Protokoll)."


# --------------------------------------------------------------------------
# PlatformIO
# --------------------------------------------------------------------------
def pio_finden() -> str | None:
    return werkzeuge.finden("pio") or werkzeuge.finden("platformio")


def pio_bau_befehl(pio: str, projekt: Path, umgebung: str | None = None) -> list[str]:
    b = [pio, "run", "-d", str(projekt)]
    if umgebung:
        b += ["-e", umgebung]
    return b


PIO_ENV = {"PYTHONUNBUFFERED": "1", "PLATFORMIO_DISABLE_PROGRESSBAR": "true"}


@dataclass
class Groesse:
    flash_benutzt: int | None = None
    flash_max: int | None = None
    ram_benutzt: int | None = None
    ram_max: int | None = None
    zu_gross_um: int | None = None   # Byte, falls der Linker abbricht

    def prozent(self, art: str) -> float | None:
        b, m = getattr(self, f"{art}_benutzt"), getattr(self, f"{art}_max")
        return 100.0 * b / m if b is not None and m else None

    @property
    def zu_gross(self) -> bool:
        p = self.prozent("flash")
        return bool(self.zu_gross_um) or (p is not None and p > 100)

    def text(self) -> str:
        teile = []
        for art, name in (("flash", "Programmspeicher"), ("ram", "Arbeitsspeicher")):
            p = self.prozent(art)
            if p is not None:
                teile.append(f"{name}: {getattr(self, art + '_benutzt'):,} von {getattr(self, art + '_max'):,} Byte "
                             f"({p:.1f} %)".replace(",", "."))
        if self.zu_gross_um:
            teile.append(f"ZU GROSS um {self.zu_gross_um} Byte")
        return " · ".join(teile)


def groesse_lesen(ausgabe: str) -> Groesse:
    g = Groesse()
    for art, b, m in re.findall(r"(RAM|Flash):\s*\[[^\]]*\]\s*-?[\d.]+%\s*\(used (\d+) bytes from (\d+) bytes\)", ausgabe):
        k = "ram" if art == "RAM" else "flash"
        setattr(g, f"{k}_benutzt", int(b)); setattr(g, f"{k}_max", int(m))
    m = re.search(r"region [`'\"]?text[`'\"]? overflowed by (\d+) bytes", ausgabe)
    if m:
        g.zu_gross_um = int(m.group(1))
    return g


def pipx_befehl() -> list[str] | None:
    p = werkzeuge.finden("pipx")
    return [p, "install", "platformio"] if p else None
