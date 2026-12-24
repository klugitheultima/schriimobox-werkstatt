"""Firmware-Quelle: TonUINO-TNG-Klon, Projekt-Patch und Arbeitskopie zum Bauen.

Der git-Klon wird nie verändert. Gebaut wird in einer Arbeitskopie
(<daten>/bau/TonUINO-TNG), die bei jeder Vorbereitung frisch aus dem
gewählten Commit entsteht (git archive), dann kommen Patch und Optionen
hinein. Der PlatformIO-Ordner `.pio` bleibt dabei erhalten (schnelleres Bauen).
"""
from __future__ import annotations
import difflib
import io
import os
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from .. import config, werkzeuge
from . import optionen

TNG_URL = "https://github.com/tonuino/TonUINO-TNG"
TNG_COMMIT = "d527ca5"
PATCH_NAME = "schriimobox.patch"
MARKE = "Schriimobox"
# Diese Teile des TNG-Repos braucht der Bau nicht (MP3s, Bilder, Tests).
_WEGLASSEN = ("sd-card", ".github", "test", "tools", "TonUINO_Circuit_Diagram.png")

_KEIN_FENSTER = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


class QuellFehler(Exception):
    pass


def _git() -> str:
    g = werkzeuge.finden("git")
    if not g:
        raise QuellFehler("git fehlt. " + werkzeuge.HINWEISE["git"])
    return g


def _lauf(befehl, cwd=None, eingabe: bytes | None = None, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(befehl, cwd=cwd, input=eingabe, capture_output=True, env=env, **_KEIN_FENSTER)


def _env_ohne_elternrepo(ordner: Path) -> dict:
    """Damit `git apply` in einem Ordner ohne .git nicht ein übergeordnetes Repo benutzt."""
    e = dict(os.environ)
    e["GIT_CEILING_DIRECTORIES"] = str(Path(ordner).resolve().parent)
    return e


# --------------------------------------------------------------------------
# Orte
# --------------------------------------------------------------------------
def fo() -> dict:
    """Gespeicherte Firmware-Einstellungen (config.firmware_optionen)."""
    return config.aktuell().firmware_optionen


def ist_klon(p: Path | None) -> bool:
    return bool(p) and (Path(p) / ".git").exists() and (Path(p) / "platformio.ini").exists()


def klon_vorschlaege() -> list[Path]:
    e = config.aktuell()
    v = []
    if fo().get("klon"):
        v.append(Path(fo()["klon"]).expanduser())
    if e.pfad_firmware:
        v.append(e.pfad_firmware / "TonUINO-TNG")
    v.append(config.daten_ordner() / "TonUINO-TNG")
    return v


def _kurz(text: str) -> str:
    import re
    return re.sub(r"[^\w.-]+", "-", text).strip("-.")[:60] or "quelle"


def klon_pfad(url: str | None = None) -> Path:
    """Vorhandenen Klon nehmen, sonst Zielort für einen neuen.
    Andere git-Quellen (Varianten aus anderen Projekten) bekommen einen eigenen Ordner."""
    if url and url.rstrip("/").removesuffix(".git") != TNG_URL:
        return config.daten_ordner() / "quellen" / _kurz(url.rstrip("/").removesuffix(".git").split("://")[-1])
    for p in klon_vorschlaege():
        if ist_klon(p):
            return p
    return config.daten_ordner() / "TonUINO-TNG"


def patch_pfad() -> Path | None:
    if fo().get("patch_datei"):
        return Path(fo()["patch_datei"]).expanduser()
    e = config.aktuell()
    if e.pfad_firmware and (e.pfad_firmware / PATCH_NAME).is_file():
        return e.pfad_firmware / PATCH_NAME
    return None


def bau_ordner() -> Path:
    p = config.daten_ordner() / "bau"
    p.mkdir(parents=True, exist_ok=True)
    return p


def arbeit_ordner() -> Path:
    return bau_ordner() / "TonUINO-TNG"


def original_ordner() -> Path:
    return bau_ordner() / "original"


def klon_befehle(ziel: Path, commit: str, url: str | None = None) -> list[list[str]]:
    g = _git()
    return [[g, "clone", url or TNG_URL, str(ziel)], [g, "-C", str(ziel), "checkout", "--quiet", commit]]


def hole_befehl(klon: Path) -> list[str]:
    return [_git(), "-C", str(klon), "fetch", "--tags", "origin"]


def commit_info(klon: Path, commit: str) -> str | None:
    """'d527ca5 Merge … (2026-09-18)' oder None, wenn unbekannt."""
    r = _lauf([_git(), "-C", str(klon), "log", "-1", "--format=%h %s (%cs)", commit + "^{commit}", "--"])
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def klon_lokal_geaendert(klon: Path) -> list[str]:
    r = _lauf([_git(), "-C", str(klon), "status", "--porcelain", "--untracked-files=no"])
    return [z[3:] for z in r.stdout.decode("utf-8", "replace").splitlines() if z.strip()]


# --------------------------------------------------------------------------
# Patch
# --------------------------------------------------------------------------
EINSPIELBAR, EINGESPIELT, PASST_NICHT = "einspielbar", "eingespielt", "passt nicht"


def patch_zustand(ordner: Path, patch: Path) -> str:
    """Ob der Patch in `ordner` schon drin ist, eingespielt werden kann oder nicht passt."""
    ordner, patch = Path(ordner), Path(patch).resolve()
    env = _env_ohne_elternrepo(ordner)
    g = _git()
    if _lauf([g, "apply", "--check", str(patch)], cwd=ordner, env=env).returncode == 0:
        return EINSPIELBAR
    if _lauf([g, "apply", "--reverse", "--check", str(patch)], cwd=ordner, env=env).returncode == 0:
        return EINGESPIELT
    return PASST_NICHT


def patch_einspielen(ordner: Path, patch: Path) -> str:
    """Spielt den Patch ein, falls nötig. Gibt den Zustand vorher zurück."""
    z = patch_zustand(ordner, patch)
    if z == EINSPIELBAR:
        r = _lauf([_git(), "apply", str(Path(patch).resolve())], cwd=ordner, env=_env_ohne_elternrepo(ordner))
        if r.returncode != 0:
            raise QuellFehler("Patch ließ sich nicht einspielen:\n" + r.stderr.decode("utf-8", "replace"))
    elif z == PASST_NICHT:
        raise QuellFehler(f"Der Patch {Path(patch).name} passt nicht zu dieser TNG-Version. "
                          "Anderen Commit wählen oder Patch abschalten.")
    return z


def patch_dateien(patch: Path) -> list[str]:
    out = []
    for z in Path(patch).read_text(encoding="utf-8", errors="replace").splitlines():
        if z.startswith("+++ b/"):
            out.append(z[6:])
    return out


# --------------------------------------------------------------------------
# Arbeitskopie
# --------------------------------------------------------------------------
def _auspacken(klon: Path, commit: str, ziel: Path, behalten=(".pio",)):
    g = _git()
    r = _lauf([g, "-C", str(klon), "ls-tree", "--name-only", commit])
    if r.returncode != 0:
        raise QuellFehler(f"Commit „{commit}“ ist im Klon {klon} unbekannt. "
                          "Erst „Neueste Version holen“ drücken oder Commit prüfen.")
    teile = [n for n in r.stdout.decode().splitlines() if n and not n.startswith(_WEGLASSEN)]
    r = _lauf([g, "-C", str(klon), "archive", "--format=tar", commit, "--", *teile])
    if r.returncode != 0:
        raise QuellFehler("git archive fehlgeschlagen:\n" + r.stderr.decode("utf-8", "replace"))
    ziel.mkdir(parents=True, exist_ok=True)
    for kind in ziel.iterdir():
        if kind.name in behalten:
            continue
        shutil.rmtree(kind) if kind.is_dir() and not kind.is_symlink() else kind.unlink()
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tar:
        if sys.version_info >= (3, 12):
            tar.extractall(ziel, filter="data")
        else:  # pragma: no cover
            tar.extractall(ziel)


@dataclass
class Vorbereitung:
    ordner: Path
    umgebung: str
    patch: str            # "aus", EINSPIELBAR (= jetzt eingespielt), EINGESPIELT (war schon drin)
    geaendert: list[str]  # geänderte Optionen
    warnungen: list[str]


def arbeitskopie_bereiten(klon: Path, commit: str, werte: dict, patch: Path | None,
                          ziel: Path | None = None, original: Path | None = None) -> Vorbereitung:
    """Frische Arbeitskopie: Commit auspacken, Patch einspielen, Optionen setzen."""
    klon = Path(klon)
    ziel = Path(ziel) if ziel else arbeit_ordner()
    original = Path(original) if original else original_ordner()
    if not ist_klon(klon):
        raise QuellFehler(f"Kein TonUINO-TNG-Klon in {klon}. Erst „Herunterladen“.")
    _auspacken(klon, commit, original, behalten=())
    _auspacken(klon, commit, ziel)
    pz = "aus"
    if patch:
        if not Path(patch).is_file():
            raise QuellFehler(f"Patch-Datei fehlt: {patch}")
        pz = patch_einspielen(ziel, patch)
    env = optionen.umgebung(werte.get("platine", "TonUINO_Classic"), werte.get("tasten", "3"))
    vorhanden = optionen.umgebungen_in((ziel / "platformio.ini").read_text(encoding="utf-8"))
    if env not in vorhanden:
        raise QuellFehler(f"Diese Kombination gibt es in TNG nicht: {env}")
    try:
        geaendert = optionen.anwenden(ziel, werte)
    except optionen.OptionFehler as e:
        raise QuellFehler(str(e)) from e
    warn = optionen.pruefen(werte)
    if patch and werte.get("platine", "TonUINO_Classic") != "TonUINO_Classic":
        warn.append("Der Projekt-Patch ist für TonUINO_Classic gemacht – mit anderer Platine abschalten.")
    return Vorbereitung(ziel, env, pz, geaendert, warn)


def patch_pruefen(klon: Path, commit: str, patch: Path) -> tuple[str, str]:
    """Prüft einen Patch mit `git apply --check` gegen den unveränderten Commit.
    Gibt (Zustand, Erklärung) zurück; die Erklärung enthält bei Fehlern die git-Meldung."""
    import tempfile
    if not ist_klon(Path(klon)):
        return "", "Nicht prüfbar: TonUINO-TNG ist noch nicht heruntergeladen (Tab Quelle)."
    with tempfile.TemporaryDirectory(prefix="sbw-patch-") as tmp:
        ziel = Path(tmp) / "tng"
        _auspacken(Path(klon), commit, ziel, behalten=())
        z = patch_zustand(ziel, patch)
        if z == EINSPIELBAR:
            return z, f"Patch passt zu TonUINO-TNG {commit}."
        if z == EINGESPIELT:
            return z, f"Diese Änderungen sind in TonUINO-TNG {commit} schon enthalten."
        r = _lauf([_git(), "apply", "--check", str(Path(patch).resolve())], cwd=ziel, env=_env_ohne_elternrepo(ziel))
        meldung = r.stderr.decode("utf-8", "replace").strip()
        return z, f"Patch passt NICHT zu TonUINO-TNG {commit}.\n{meldung}"


def werte_aus_quelle(klon: Path, commit: str, patch: Path | None) -> dict:
    """Optionswerte, die sich aus Commit + Patch ergeben (ohne eigene Änderungen)."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="sbw-werte-") as tmp:
        ziel = Path(tmp) / "tng"
        _auspacken(Path(klon), commit, ziel, behalten=())
        if patch:
            patch_einspielen(ziel, patch)
        return optionen.lesen(ziel)


def unterschiede(original: Path | None = None, arbeit: Path | None = None) -> str:
    """Unified diff Original-Commit -> Arbeitskopie (nur Quelltexte)."""
    original = Path(original) if original else original_ordner()
    arbeit = Path(arbeit) if arbeit else arbeit_ordner()
    namen = set()
    for basis in (original, arbeit):
        if basis.is_dir():
            for p in basis.rglob("*"):
                rel = p.relative_to(basis)
                if p.is_file() and rel.parts[0] != ".pio":
                    namen.add(rel.as_posix())
    teile = []
    for n in sorted(namen):
        a, b = original / n, arbeit / n
        ta = a.read_text(encoding="utf-8", errors="replace").splitlines(True) if a.exists() else []
        tb = b.read_text(encoding="utf-8", errors="replace").splitlines(True) if b.exists() else []
        if ta != tb:
            teile.extend(difflib.unified_diff(ta, tb, f"a/{n}", f"b/{n}"))
    return "".join(teile)


def hex_pfad(umgebung: str, arbeit: Path | None = None) -> Path:
    return (Path(arbeit) if arbeit else arbeit_ordner()) / ".pio" / "build" / umgebung / "firmware.hex"


# --------------------------------------------------------------------------
# EEPROM-Löscher (Paketdaten -> beschreibbarer Bauordner)
# --------------------------------------------------------------------------
def eeprom_projekt() -> Path:
    ziel = bau_ordner() / "eeprom-loeschen"
    quelle = resources.files("schriimobox_werkstatt") / "daten" / "eeprom-loeschen"
    for rel in ("platformio.ini", "src/main.cpp"):
        inhalt = (quelle / rel).read_bytes()
        d = ziel / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        if not d.exists() or d.read_bytes() != inhalt:
            d.write_bytes(inhalt)
    return ziel


def eeprom_hex(projekt: Path | None = None) -> Path:
    return (projekt or bau_ordner() / "eeprom-loeschen") / ".pio" / "build" / "nano" / "firmware.hex"
