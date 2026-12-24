"""plan.json (Kartenplan) und Inhalt der SD-Quelle.

plan.json ist eine Liste von Ordnern:
    {nr, serie, teil?, art: "serie"|"album"|"tausch", inhalt?, slot?,
     episoden: [{titel, von, bis, cover, auf_karte}]}
"""
from __future__ import annotations
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

ORDNER_RE = re.compile(r"^[0-9]{2}$")
NUMMER_RE = re.compile(r"^([0-9]{3,4})")
MAX_DATEIEN = 255
MAX_ORDNER = 99
GRENZE_32GB = 34_400_000_000      # wie auf_sd_kopieren.sh
VIELE_DATEIEN = 1500              # ab hier startet der DFPlayer merklich langsam


# ---------------------------------------------------------------- plan.json
class PlanFehler(ValueError):
    """plan.json ist kaputt oder hat einen unerwarteten Aufbau."""


def _ganzzahl(wert, was: str) -> int:
    if isinstance(wert, bool):
        raise PlanFehler(f"{was}: {wert!r} ist keine Zahl")
    if isinstance(wert, int):
        return wert
    if isinstance(wert, float) and wert.is_integer():
        return int(wert)
    if isinstance(wert, str) and wert.strip().isdigit():
        return int(wert.strip())
    raise PlanFehler(f"{was}: {wert!r} ist keine ganze Zahl")


def normalisieren(daten) -> list[dict]:
    """Prüft den Aufbau und vereinheitlicht Zahlen. Wirft PlanFehler mit verständlichem Text."""
    if not isinstance(daten, list):
        raise PlanFehler("plan.json enthält keine Liste von Ordnern")
    erg, gesehen = [], set()
    for i, o in enumerate(daten, 1):
        if not isinstance(o, dict):
            raise PlanFehler(f"Eintrag {i} in plan.json ist kein Ordner-Objekt")
        o = dict(o)
        nr = _ganzzahl(o.get("nr"), f"Eintrag {i}, Feld „nr“")
        if not 1 <= nr <= MAX_ORDNER:
            raise PlanFehler(f"Eintrag {i}: Ordnernummer {nr} außerhalb 1–99")
        if nr in gesehen:
            raise PlanFehler(f"Ordner {nr:02d} steht doppelt in plan.json")
        gesehen.add(nr)
        o["nr"] = nr
        o["serie"] = str(o.get("serie") or "")
        o["art"] = str(o.get("art") or "")
        eps = o.get("episoden", [])
        if eps is None:
            eps = []
        if not isinstance(eps, list):
            raise PlanFehler(f"Ordner {nr:02d}: „episoden“ ist keine Liste")
        neu = []
        for j, ep in enumerate(eps, 1):
            if not isinstance(ep, dict):
                raise PlanFehler(f"Ordner {nr:02d}, Folge {j}: kein Objekt")
            ep = dict(ep)
            for k in ("von", "bis"):
                ep[k] = _ganzzahl(ep.get(k), f"Ordner {nr:02d}, Folge {j}, Feld „{k}“")
            neu.append(ep)
        o["episoden"] = neu
        erg.append(o)
    return erg


def laden(pfad: Path | None) -> list[dict]:
    """Plan lesen. Fehlt die Datei → []. Kaputte Datei → PlanFehler (nie stillschweigend leer)."""
    if not pfad or not Path(pfad).is_file():
        return []
    try:
        daten = json.loads(Path(pfad).read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise PlanFehler(f"plan.json ist nicht lesbar: {e}") from e
    return normalisieren(daten)


def sichern(pfad: Path) -> Path | None:
    """Sicherungskopie plan.json.bak-JJJJMMTT-HHMMSS anlegen."""
    pfad = Path(pfad)
    if not pfad.is_file():
        return None
    ziel = pfad.with_name(f"{pfad.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
    n = 1
    while ziel.exists():
        ziel = pfad.with_name(f"{pfad.name}.bak-{datetime.now():%Y%m%d-%H%M%S}-{n}"); n += 1
    shutil.copy2(pfad, ziel)
    return ziel


def speichern(pfad: Path, plan: list[dict], sicherung: bool = True) -> Path | None:
    """Speichert plan.json (vorher Sicherungskopie). Gibt den Pfad der Sicherung zurück."""
    pfad = Path(pfad)
    bak = sichern(pfad) if sicherung else None
    pfad.parent.mkdir(parents=True, exist_ok=True)
    plan = sorted(plan, key=lambda o: o.get("nr", 0))
    tmp = pfad.with_name(pfad.name + ".tmp")
    tmp.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(pfad)
    return bak


def ordner_im_plan(plan: list[dict], nr: int) -> dict | None:
    return next((o for o in plan if o.get("nr") == nr), None)


def anzeigename(o: dict | None, plan: list[dict] | None = None) -> str:
    if not o:
        return ""
    name = o.get("serie", "")
    if o.get("art") == "tausch" and o.get("inhalt"):
        return f"{name} – jetzt: {o['inhalt']}"
    if o.get("teil") and plan is not None:
        n = sum(1 for x in plan if x.get("serie") == name)
        if n > 1:
            return f"{name} (Teil {o['teil']}/{n})"
    return name


def ist_tauschordner(o: dict | None) -> bool:
    return bool(o) and o.get("art") == "tausch"


ART_TEXT = {"serie": "Hörspielserie", "album": "Album", "tausch": "Tauschordner"}


# ---------------------------------------------------------------- SD-Quelle
def dateinummer(name: str) -> int | None:
    m = NUMMER_RE.match(name)
    return int(m.group(1)) if m else None


def sichtbare_dateien(ordner: Path) -> list[Path]:
    """Dateien direkt im Ordner, ohne versteckte (._ macOS), nach Name sortiert."""
    try:
        return sorted((p for p in Path(ordner).iterdir() if p.is_file() and not p.name.startswith(".")),
                      key=lambda p: p.name)
    except OSError:
        return []


def mp3_dateien(ordner: Path) -> list[Path]:
    return [p for p in sichtbare_dateien(ordner) if p.suffix.lower() == ".mp3"]


def hoechste_dateinummer(ordner: Path) -> int:
    nrn = [dateinummer(p.name) for p in mp3_dateien(ordner)]
    return max([n for n in nrn if n is not None], default=0)


def nummern_ordner(quelle: Path) -> list[int]:
    try:
        return sorted(int(p.name) for p in Path(quelle).iterdir() if p.is_dir() and ORDNER_RE.match(p.name))
    except OSError:
        return []


def naechster_freier_ordner(quelle: Path, plan: list[dict]) -> int | None:
    """Nächste Nummer HINTER allem Vorhandenen (Lücken werden nie aufgefüllt)."""
    hoechste = max([o.get("nr", 0) for o in plan] + nummern_ordner(quelle) + [0])
    return hoechste + 1 if hoechste < MAX_ORDNER else None


def naechste_dateinummer(ordner: Path, plan_ordner: dict | None) -> int:
    """Erste freie Nummer zum Anhängen: hinter den Dateien auf der Platte UND hinter
    allem, was laut Plan in den Ordner gehört (die schlanke Karte enthält evtl. nicht alle Folgen)."""
    plan_max = max([e.get("bis", 0) or 0 for e in (plan_ordner or {}).get("episoden", [])] + [0])
    return max(hoechste_dateinummer(ordner), plan_max) + 1


@dataclass
class OrdnerInfo:
    nr: int | None              # None für mp3/ und advert/
    name: str                   # Ordnername auf der Platte ("01", "mp3")
    titel: str                  # Anzeigename aus dem Plan
    art: str                    # serie / album / tausch / system / ""
    vorhanden: bool
    dateien: int = 0
    groesse: int = 0
    episoden: list = field(default_factory=list)
    plan: dict | None = None

    @property
    def episoden_auf_karte(self) -> int:
        return sum(1 for e in self.episoden if e.get("auf_karte", True))


def uebersicht(quelle: Path | None, plan: list[dict]) -> list[OrdnerInfo]:
    """Alle Ordner: mp3/, advert/, dann 01..99 aus Plan und Platte."""
    erg: list[OrdnerInfo] = []
    q = Path(quelle) if quelle else None

    def zaehlen(p: Path):
        fs = sichtbare_dateien(p)
        g = 0
        for f in fs:
            try:
                g += f.stat().st_size
            except OSError:
                pass
        return len(fs), g

    for sys_name, titel in (("mp3", "Ansagen der Box (nicht verändern)"), ("advert", "Kurzansagen (nicht verändern)")):
        p = q / sys_name if q else None
        da = bool(p and p.is_dir())
        n, g = zaehlen(p) if da else (0, 0)
        erg.append(OrdnerInfo(None, sys_name, titel, "system", da, n, g))
    nrn = sorted(set([o.get("nr") for o in plan if isinstance(o.get("nr"), int)] + (nummern_ordner(q) if q else [])))
    for nr in nrn:
        o = ordner_im_plan(plan, nr)
        p = q / f"{nr:02d}" if q else None
        da = bool(p and p.is_dir())
        n, g = zaehlen(p) if da else (0, 0)
        erg.append(OrdnerInfo(nr, f"{nr:02d}", anzeigename(o, plan) or "(nicht im Plan)",
                              (o or {}).get("art", ""), da, n, g, list((o or {}).get("episoden", [])), o))
    return erg


def gesamt(infos: list[OrdnerInfo]) -> tuple[int, int]:
    return sum(i.dateien for i in infos), sum(i.groesse for i in infos)


def lesbar_groesse(b: float) -> str:
    for einheit in ("B", "kB", "MB", "GB", "TB"):
        if abs(b) < 1000 or einheit == "TB":
            return (f"{b:.0f} {einheit}" if einheit in ("B", "kB") else f"{b:.1f} {einheit}").replace(".", ",")
        b /= 1000
    return str(b)


def speicherplatz(pfad: Path) -> tuple[int, int] | None:
    """(frei, gesamt) in Byte für das Dateisystem von pfad."""
    try:
        u = shutil.disk_usage(pfad)
        return u.free, u.total
    except OSError:
        return None


def dateiname_saeubern(text: str) -> str:
    """Zeichen ersetzen, die FAT32/Windows nicht erlaubt."""
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip().rstrip(".")
    return t or "Titel"


def ordner_sicher(nr: int) -> str:
    if not (1 <= nr <= MAX_ORDNER):
        raise ValueError(f"Ordnernummer {nr} außerhalb 1–99")
    return f"{nr:02d}"


def dateien_zum_ersetzen(ordner: Path) -> list[Path]:
    """Nur MP3s (für Tauschordner)."""
    return mp3_dateien(ordner)


def existiert_nicht_leer(p: Path) -> bool:
    return p.is_dir() and any(not x.name.startswith(".") for x in p.iterdir())

