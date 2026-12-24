"""SD-Karte finden, formatieren und in fester Reihenfolge beschreiben (wie auf_sd_kopieren.sh).

Warum die Reihenfolge wichtig ist: Der DFPlayer findet Dateien teils in der
Reihenfolge, in der sie auf die Karte GESCHRIEBEN wurden, nicht nach Namen.
Darum: frisch formatierte Karte, zuerst alle Ordner anlegen (mp3, advert,
01 … höchster, auch leere/fehlende), dann Datei für Datei in Namensreihenfolge
kopieren: mp3/, advert/, 01, 02, … Auf der Karte heißen die Dateien kurz
(001.MP3), am PC behalten sie ihren langen Namen.
"""
from __future__ import annotations
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .. import werkzeuge
from .plan import GRENZE_32GB, ORDNER_RE

MAX_GROESSE = 64_000_000_000
SYSTEM_MOUNTS = re.compile(r"^(/|/boot.*|/efi.*|/home.*|/usr.*|/var.*|/opt.*|/srv.*|/cdrom.*|/run/live.*|\[SWAP\])$")
KURZ_RE = re.compile(r"^([0-9]{3,4})([^0-9].*)?\.[mM][pP]3$")
GERAET_RE = re.compile(r"^/dev/(sd[a-z]{1,2}|mmcblk[0-9]{1,2})$")
LABEL_RE = re.compile(r"^[A-Z0-9_\-]{1,11}$")
LSBLK = ["lsblk", "-J", "-b", "-o", "NAME,PATH,SIZE,RM,HOTPLUG,TRAN,TYPE,VENDOR,MODEL,FSTYPE,LABEL,MOUNTPOINT"]
IGNORIERT_AUF_KARTE = ("System Volume Information",)
EXTRA_DATEIEN = ("LIESMICH.txt", "Kartenliste.txt")


# ------------------------------------------------------------------ Geräte erkennen
def _wahr(v) -> bool:
    return v in (True, 1, "1", "true", "True")


def _mounts(knoten: dict) -> list[str]:
    erg = []
    for k in ("mountpoint", "mountpoints"):
        v = knoten.get(k)
        if isinstance(v, str) and v:
            erg.append(v)
        elif isinstance(v, list):
            erg += [x for x in v if x]
    for c in knoten.get("children", []) or []:
        erg += _mounts(c)
    return erg


@dataclass
class Geraet:
    pfad: str
    groesse: int
    modell: str
    tran: str
    partitionen: list = field(default_factory=list)   # [{pfad, groesse, fstype, label, mountpoint}]

    @property
    def mountpoints(self) -> list[str]:
        return [p["mountpoint"] for p in self.partitionen if p.get("mountpoint")]

    @property
    def ueber_32gb(self) -> bool:
        return self.groesse > GRENZE_32GB

    def text(self) -> str:
        from .plan import lesbar_groesse
        teile = [f"{self.pfad}", lesbar_groesse(self.groesse), self.modell or "(unbekanntes Modell)"]
        for p in self.partitionen:
            s = p["pfad"]
            if p.get("label"):
                s += f" „{p['label']}“"
            if p.get("fstype"):
                s += f" {p['fstype']}"
            if p.get("mountpoint"):
                s += f" → {p['mountpoint']}"
            teile.append(s)
        return "   ".join(teile)


def kandidaten_aus_lsblk(daten: dict) -> list[Geraet]:
    """Wie auf_sd_kopieren.sh: Datenträger (disk), 0 < Größe ≤ 64 GB, Wechselmedium oder
    Hotplug, über USB oder Kartenleser (mmc), nicht als System eingehängt."""
    erg = []
    for d in daten.get("blockdevices", []) or []:
        if d.get("type") != "disk":
            continue
        try:
            groesse = int(d.get("size") or 0)
        except (TypeError, ValueError):
            continue
        if not 0 < groesse <= MAX_GROESSE:
            continue
        if not (_wahr(d.get("rm")) or _wahr(d.get("hotplug"))):
            continue
        pfad = d.get("path") or ("/dev/" + d.get("name", ""))
        tran = d.get("tran") or ""
        if not (tran in ("usb", "mmc") or pfad.startswith("/dev/mmcblk")):
            continue
        if any(SYSTEM_MOUNTS.match(m) for m in _mounts(d)):
            continue
        parts = []
        for c in d.get("children", []) or []:
            mp = _mounts({k: c.get(k) for k in ("mountpoint", "mountpoints")})
            parts.append({"pfad": c.get("path") or "/dev/" + c.get("name", ""), "groesse": int(c.get("size") or 0),
                          "fstype": c.get("fstype") or "", "label": c.get("label") or "",
                          "mountpoint": mp[0] if mp else ""})
        modell = " ".join(x.strip() for x in (d.get("vendor") or "", d.get("model") or "") if x and x.strip())
        erg.append(Geraet(pfad, groesse, modell, tran, parts))
    return erg


def lsblk_lesen() -> dict:
    exe = werkzeuge.finden("lsblk") or "lsblk"
    r = subprocess.run([exe] + LSBLK[1:], capture_output=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip() or "lsblk-Fehler")
    return json.loads(r.stdout.decode("utf-8", "replace"))


def kandidaten() -> list[Geraet]:
    if not sys.platform.startswith("linux"):
        return []
    return kandidaten_aus_lsblk(lsblk_lesen())


def inhalt_kurz(mountpoint: str, n: int = 8) -> str:
    try:
        namen = sorted(os.listdir(mountpoint))[:n]
    except OSError:
        return ""
    return " ".join(namen)


def geraet_zu_mountpoint(ziel: Path, geraete: list[Geraet] | None = None) -> tuple[Geraet, dict] | None:
    ziel = str(Path(ziel).resolve())
    for g in geraete if geraete is not None else kandidaten():
        for p in g.partitionen:
            if p.get("mountpoint") and str(Path(p["mountpoint"]).resolve()) == ziel:
                return g, p
    return None


# ------------------------------------------------------------------ Formatieren
def partition_von(dev: str) -> str:
    return dev + ("p1" if dev[-1].isdigit() else "1")


def label_pruefen(name: str) -> str:
    n = (name or "").upper().strip()
    n = re.sub(r"[^A-Z0-9_\-]", "_", n)[:11]
    if not LABEL_RE.match(n):
        raise ValueError("Ungültiger Kartenname")
    return n


FORMATIER_SKRIPT = r"""
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
dev="$1"; name="$2"; erwartet="$3"
# --- Sicherheitsprüfungen (als root, unmittelbar vor dem Löschen) ---
case "$dev" in /dev/sd[a-z]|/dev/sd[a-z][a-z]|/dev/mmcblk[0-9]|/dev/mmcblk[0-9][0-9]) ;; *) echo "Unerlaubtes Gerät $dev"; exit 2;; esac
case "$erwartet" in ''|*[!0-9]*) echo "Erwartete Größe fehlt"; exit 2;; esac
[ -b "$dev" ] || { echo "$dev ist kein Blockgerät"; exit 2; }
groesse=$(blockdev --getsize64 "$dev") || { echo "Größe von $dev nicht lesbar"; exit 2; }
[ "$groesse" = "$erwartet" ] || { echo "Größe von $dev ($groesse) passt nicht zur gewählten Karte ($erwartet) – abgebrochen"; exit 2; }
[ "$groesse" -gt 0 ] && [ "$groesse" -le 64000000000 ] || { echo "$dev ist größer als 64 GB – keine SD-Karte, abgebrochen"; exit 2; }
k="${dev#/dev/}"
rm=$(cat "/sys/block/$k/removable" 2>/dev/null || echo 0)
hp=$(lsblk -dno HOTPLUG "$dev" 2>/dev/null | tr -d ' ')
[ "$rm" = 1 ] || [ "$hp" = 1 ] || { echo "$dev ist kein Wechseldatenträger – abgebrochen"; exit 2; }
if lsblk -nlo MOUNTPOINT "$dev" | grep -qE '^(/|/boot.*|/efi.*|/home.*|/usr.*|/var.*|/opt.*|/srv.*|/cdrom.*|/run/live.*|\[SWAP\])$'; then
  echo "$dev wird vom System benutzt – abgebrochen"; exit 2
fi
# --- ab hier wird gelöscht ---
for p in $(lsblk -nlpo NAME "$dev" | tail -n +2); do umount "$p" 2>/dev/null || true; done
echo "Lösche alte Partitionen auf $dev ..."
wipefs -a -q "$dev"
echo 'type=c' | sfdisk -q "$dev" >/dev/null
partprobe "$dev" 2>/dev/null || true
udevadm settle 2>/dev/null || sleep 2
case "$dev" in *[0-9]) p="${dev}p1" ;; *) p="${dev}1" ;; esac
for i in 1 2 3 4 5 6 7 8; do [ -b "$p" ] && break; sleep 1; done
[ -b "$p" ] || { echo "Partition $p erscheint nicht. Karte neu einstecken und nochmal versuchen."; exit 3; }
umount "$p" 2>/dev/null || true
echo "Formatiere $p als FAT32 \"$name\" ..."
mkfs.vfat -F 32 -n "$name" "$p" >/dev/null
udevadm settle 2>/dev/null || sleep 2
echo "PARTITION=$p"
"""


def formatier_befehl(dev: str, name: str, groesse: int) -> list[str]:
    """Befehl für pkexec (fragt nach dem Anmelde-Passwort). Gerät wird hier UND im Root-Skript
    streng geprüft (Name, erwartete Größe, Wechseldatenträger, nicht vom System benutzt)."""
    if not GERAET_RE.match(dev or ""):
        raise ValueError(f"Gerät {dev!r} sieht nicht wie eine SD-Karte aus")
    if not isinstance(groesse, int) or isinstance(groesse, bool) or not 0 < groesse <= MAX_GROESSE:
        raise ValueError(f"Größe {groesse!r} passt nicht zu einer SD-Karte")
    name = label_pruefen(name)
    pk = werkzeuge.finden("pkexec") or "pkexec"
    return [pk, "/bin/sh", "-c", FORMATIER_SKRIPT, "formatieren", dev, name, str(groesse)]


def nochmal_pruefen(g: Geraet) -> None:
    """Direkt vor dem Formatieren: ist dasselbe Gerät (Pfad, Größe, Modell) noch eine gültige Karte?"""
    jetzt = {x.pfad: x for x in kandidaten()}
    x = jetzt.get(g.pfad)
    if x is None or x.groesse != g.groesse or x.modell != g.modell:
        raise RuntimeError(f"{g.pfad} ist nicht mehr die gewählte SD-Karte (herausgezogen oder getauscht?).")


def udisks(*args: str, timeout: int = 60) -> tuple[int, str]:
    exe = werkzeuge.finden("udisksctl") or "udisksctl"
    try:
        r = subprocess.run([exe, *args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace").strip()


def aushaengen_alle(g: Geraet, melde=print):
    for p in g.partitionen:
        if p.get("mountpoint"):
            code, txt = udisks("unmount", "-b", p["pfad"])
            melde(f"Aushängen {p['pfad']}: {'OK' if code == 0 else txt}")


def einhaengen(part: str, versuche: int = 6) -> str | None:
    for _ in range(versuche):
        try:
            for g in kandidaten():
                for p in g.partitionen:
                    if p["pfad"] == part and p.get("mountpoint"):
                        return p["mountpoint"]
        except Exception:   # noqa: BLE001
            pass
        code, txt = udisks("mount", "-b", part)
        m = re.search(r" at (.+?)\.?$", txt)
        if code == 0 and m and Path(m.group(1)).is_dir():
            return m.group(1)
        time.sleep(1)
    return None


# ------------------------------------------------------------------ Kopieren
def kurzname(name: str) -> str:
    """'001 - Titel.mp3' → '001.MP3' (wie auf_sd_kopieren.sh); andere Namen bleiben."""
    m = KURZ_RE.match(name)
    return f"{m.group(1)}.MP3" if m else name


@dataclass
class KopierDatei:
    ordner: str
    quelle: Path
    zielname: str
    groesse: int


def kopierliste(quelle: Path) -> tuple[list[KopierDatei], int]:
    """Alle Dateien in Kopierreihenfolge + höchste Ordnernummer.
    mp3/, advert/, dann 01..99 aufsteigend; je Ordner nur direkte Dateien ohne ._/versteckte,
    sortiert nach Bytefolge des Namens (LC_ALL=C sort)."""
    q = Path(quelle)
    nummern = sorted(p.name for p in q.iterdir() if p.is_dir() and ORDNER_RE.match(p.name))
    liste = []
    for d in ["mp3", "advert"] + nummern:
        o = q / d
        if not o.is_dir():
            continue
        fs = sorted((f for f in o.iterdir() if f.is_file() and not f.name.startswith(".")),
                    key=lambda f: f.name.encode("utf-8", "surrogateescape"))
        liste += [KopierDatei(d, f, kurzname(f.name), f.stat().st_size) for f in fs]
    return liste, int(nummern[-1]) if nummern else 0


def doppelte_kurznamen(liste: list[KopierDatei]) -> list[str]:
    gesehen = {}; doppelt = []
    for k in liste:
        key = (k.ordner, k.zielname.upper())
        if key in gesehen:
            doppelt.append(f"{k.ordner}/{k.quelle.name}  (wie {gesehen[key]})")
        else:
            gesehen[key] = k.quelle.name
    return doppelt


def ziel_rest(ziel: Path) -> list[str]:
    """Was liegt schon im Ziel? (System Volume Information / .Trash zählen nicht)"""
    try:
        return sorted(n for n in os.listdir(ziel)
                      if n not in IGNORIERT_AUF_KARTE and not n.startswith(".Trash"))
    except OSError:
        return []


@dataclass
class Stand:
    fertig: int
    gesamt: int
    nr: int
    anzahl: int
    ordner: str
    sekunden: float

    @property
    def prozent(self) -> int:
        return int(self.fertig * 100 / self.gesamt) if self.gesamt else 100

    @property
    def rest_s(self) -> float | None:
        if self.sekunden < 3 or self.fertig <= 0:
            return None
        return self.sekunden * (self.gesamt - self.fertig) / self.fertig


def _kopiere(src: Path, ziel: Path, abbruch=None, puffer: int = 1 << 20):
    with open(src, "rb") as a, open(ziel, "xb") as b:
        while True:
            if abbruch is not None and abbruch.is_set():
                raise InterruptedError("abgebrochen")
            blk = a.read(puffer)
            if not blk:
                break
            b.write(blk)
        b.flush()
        os.fsync(b.fileno())


def auf_karte_kopieren(quelle: Path, ziel: Path, fortschritt=None, abbruch=None, melde=None) -> int:
    """Kopiert die SD-Quelle auf die (leere) Karte. Gibt die Anzahl Dateien zurück.
    Wirft RuntimeError bei Problemen, bevor etwas geschrieben wird."""
    q = Path(quelle); z = Path(ziel)
    melde = melde or (lambda t: None)
    if not (q / "mp3").is_dir():
        raise RuntimeError(f"In {q} fehlt mp3/ – falscher Quellordner?")
    if not z.is_dir():
        raise RuntimeError(f"Ziel {z} nicht gefunden")
    if q.resolve() == z.resolve() or z.resolve() in q.resolve().parents or q.resolve() in z.resolve().parents:
        raise RuntimeError("Quelle und Ziel überschneiden sich")
    rest = ziel_rest(z)
    if rest:
        raise RuntimeError(f"Das Ziel {z} ist nicht leer ({', '.join(rest[:6])}). Bitte erst mit FAT32 formatieren.")
    liste, hoechster = kopierliste(q)
    doppelt = doppelte_kurznamen(liste)
    if doppelt:
        raise RuntimeError("Nummer doppelt vorhanden:\n" + "\n".join(doppelt[:10]))
    gesamt = sum(k.groesse for k in liste)
    if not liste or gesamt <= 0:
        raise RuntimeError("Keine Dateien gefunden.")
    try:
        frei = os.statvfs(z).f_bavail * os.statvfs(z).f_frsize
    except (AttributeError, OSError):
        import shutil
        frei = shutil.disk_usage(z).free
    if gesamt > frei:
        raise RuntimeError(f"Zu wenig Platz: {gesamt // 1_000_000} MB nötig, {frei // 1_000_000} MB frei.")

    # Zuerst alle Ordner der Reihe nach anlegen, auch leere und fehlende (Lücken)
    (z / "mp3").mkdir()
    if (q / "advert").is_dir():
        (z / "advert").mkdir()
    for i in range(1, hoechster + 1):
        (z / f"{i:02d}").mkdir()
    melde(f"Kopiere {len(liste)} Dateien ({gesamt // 1_000_000} MB) nach {z}")
    start = time.monotonic(); fertig = 0
    for n, k in enumerate(liste, 1):
        (z / k.ordner).mkdir(exist_ok=True)
        if fortschritt:
            fortschritt(Stand(fertig, gesamt, n, len(liste), k.ordner, time.monotonic() - start))
        ziel_datei = z / k.ordner / k.zielname
        try:
            _kopiere(k.quelle, ziel_datei, abbruch)
        except FileExistsError:
            raise RuntimeError(f"Nummer doppelt vorhanden: {k.ordner}/{k.quelle.name}")
        except InterruptedError:
            ziel_datei.unlink(missing_ok=True)
            raise
        fertig += k.groesse
    if fortschritt:
        fortschritt(Stand(fertig, gesamt, len(liste), len(liste), "", time.monotonic() - start))
    for f in EXTRA_DATEIEN:
        if (q / f).is_file():
            _kopiere(q / f, z / f)
    melde("Letzte Daten werden geschrieben, bitte warten …")
    if hasattr(os, "sync"):
        os.sync()
    return len(liste)
