"""Zwischenspeicher: neue Inhalte sammeln, prüfen, aufbereiten und dann in die SD-Quelle übernehmen.

Jeder Eintrag ist ein Ordner  <zwischenspeicher>/<id>/  mit
    eintrag.json   Name, Art, Ziel (neu / anhängen / tausch / aufbereiten), Dateiliste in Reihenfolge
    original/      KOPIEN der hinzugefügten Dateien (die echten Originale werden nie angefasst)
    fertig/        aufbereitete MP3s
    cover/         gefundene Cover-Bilder

Modi:
    neu          → nächster freier Ordner HINTER allen vorhandenen (Lücken bleiben Lücken)
    anhaengen    → hinten an einen bestehenden Ordner (Nummern ab der höchsten +1)
    tausch       → Inhalt eines Tauschordners ersetzen (alte MP3s werden gesichert, nicht gelöscht)
    aufbereiten  → bestehenden Ordner neu aufbereiten, Dateinamen und Nummern bleiben GLEICH
"""
from __future__ import annotations
import json
import os
import re
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import plan as planmod
from .analyse import Analyse, analysieren, bewerten, cover_im_ordner, ist_audio
from .umwandeln import Zielformat, album_lautheit, cover_herausziehen, gain_fuer, umwandeln

MODI = {"neu": "Neuer Ordner", "anhaengen": "An Ordner anhängen", "tausch": "Tauschordner ersetzen",
        "aufbereiten": "Ordner neu aufbereiten"}
ARTEN = {"album": "Album / Musik", "serie": "Hörspielserie"}
SICHERUNG = "_sicherung"


def jetzt() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def titel_aus_name(name: str) -> str:
    stem = Path(name).stem if "." in name else name
    return re.sub(r"\s*\[[^\]]{6,}\]$", "", stem).strip() or stem


def zielname(nummer: int, titel: str) -> str:
    """'NNN - Titel.mp3' wie hinzufuegen.py (unerlaubte Zeichen → _, höchstens 120 Zeichen + .mp3)."""
    if not 1 <= nummer <= planmod.MAX_DATEIEN:
        raise ValueError(f"Dateinummer {nummer} außerhalb 1–255")
    return planmod.dateiname_saeubern(f"{nummer:03d} - {titel}")[:120].rstrip(" .") + ".mp3"


# ------------------------------------------------------------------ Eintrag
class Eintrag:
    def __init__(self, pfad: Path, daten: dict):
        self.pfad = Path(pfad)
        self.daten = daten

    # --- Laden / Speichern
    @classmethod
    def laden(cls, pfad: Path) -> "Eintrag":
        d = json.loads((Path(pfad) / "eintrag.json").read_text(encoding="utf-8"))
        return cls(pfad, d)

    def speichern(self):
        tmp = self.pfad / "eintrag.json.tmp"
        tmp.write_text(json.dumps(self.daten, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.pfad / "eintrag.json")

    # --- Eigenschaften
    @property
    def id(self) -> str: return self.pfad.name
    @property
    def name(self) -> str: return self.daten.get("name", "")
    @property
    def art(self) -> str: return self.daten.get("art", "album")
    @property
    def modus(self) -> str: return self.daten.get("modus", "neu")
    @property
    def nr(self) -> int | None: return self.daten.get("nr")
    @property
    def dateien(self) -> list[dict]: return self.daten.setdefault("dateien", [])
    @property
    def pegel(self) -> str: return self.daten.get("pegel", "einzeln")
    @property
    def folgen_je(self) -> str: return self.daten.get("folgen_je", "ordner")

    @property
    def gesperrt(self) -> bool:
        """Schon in die SD-Quelle übernommen → nicht mehr veränderbar."""
        return bool(self.daten.get("uebernommen"))

    def pruefe_offen(self):
        if self.gesperrt:
            raise ValueError("Dieser Eintrag ist schon übernommen und kann nicht mehr geändert werden.")

    def datei(self, did: str) -> dict | None:
        return next((d for d in self.dateien if d["id"] == did), None)

    def p(self, rel: str | None) -> Path | None:
        return self.pfad / rel if rel else None

    def beschreibung(self) -> str:
        z = MODI.get(self.modus, self.modus)
        if self.nr:
            z += f" {self.nr:02d}"
        return f"{self.name or '(ohne Name)'}  –  {z}, {len(self.dateien)} Dateien"


def eintraege(basis: Path) -> list[Eintrag]:
    erg = []
    basis = Path(basis)
    if not basis.is_dir():
        return erg
    for p in sorted(basis.iterdir()):
        if p.is_dir() and not p.name.startswith(("_", ".")) and (p / "eintrag.json").is_file():
            try:
                erg.append(Eintrag.laden(p))
            except (OSError, ValueError):
                pass
    erg.sort(key=lambda e: e.daten.get("erstellt", ""))
    return erg


def neu(basis: Path, name: str, art: str = "album", modus: str = "neu", nr: int | None = None,
        pegel: str | None = None) -> Eintrag:
    if modus not in MODI:
        raise ValueError(modus)
    if modus != "neu" and not nr:
        raise ValueError("Für diesen Modus braucht es eine Ordnernummer")
    eid = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    p = Path(basis) / eid
    for u in ("original", "fertig", "cover"):
        (p / u).mkdir(parents=True, exist_ok=True)
    e = Eintrag(p, {"name": name, "art": art, "modus": modus, "nr": nr, "erstellt": jetzt(),
                    "pegel": pegel or ("gemeinsam" if art == "album" else "einzeln"),
                    "folgen_je": "ordner", "dateien": [], "cover": None})
    e.speichern()
    return e


def loeschen(e: Eintrag):
    """Nur Zwischenspeicher-Kopien löschen (nichts in der SD-Quelle)."""
    if (e.pfad / "eintrag.json").is_file():
        shutil.rmtree(e.pfad)


# ------------------------------------------------------------------ Dateien sammeln / kopieren
def sammeln(pfade: list[Path]) -> list[tuple[Path, str | None, Path | None]]:
    """Audiodateien aus Dateien/Ordnern einsammeln (Ordner rekursiv, alphabetisch wie hinzufuegen.py).
    Ergebnis: (Datei, Gruppe = Ordnername relativ zum gezogenen Ordner, Cover-Datei im selben Ordner)."""
    erg = []
    for p in pfade:
        p = Path(p)
        if p.is_file() and ist_audio(p):
            erg.append((p, None, cover_im_ordner(p.parent)))
        elif p.is_dir():
            blaetter = []
            for r, ds, fs in os.walk(p):
                ds[:] = sorted(d for d in ds if not d.startswith("."))
                aud = sorted(f for f in fs if ist_audio(Path(f)))
                if aud:
                    blaetter.append((Path(r), aud))
            blaetter.sort(key=lambda x: str(x[0]))
            for r, aud in blaetter:
                gruppe = str(Path(p.name) / r.relative_to(p)) if r != p else p.name
                cov = cover_im_ordner(r)
                erg += [(r / f, gruppe, cov) for f in aud]
    return erg


def hinzufuegen(e: Eintrag, pfade: list[Path], fortschritt=None, abbruch=None) -> int:
    """Kopiert Dateien in den Eintrag (original/). Gibt die Anzahl zurück."""
    e.pruefe_offen()
    liste = sammeln(pfade)
    cover_kopien: dict[str, str] = {}
    n = 0
    for i, (q, gruppe, cov) in enumerate(liste):
        if abbruch is not None and abbruch.is_set():
            break
        if fortschritt:
            fortschritt(i, len(liste), q.name)
        did = uuid.uuid4().hex[:10]
        rel = f"original/{did}{q.suffix.lower()}"
        shutil.copy2(q, e.pfad / rel)
        cov_rel = None
        if cov is not None:
            key = str(cov)
            if key not in cover_kopien:
                cr = f"cover/{did}{cov.suffix.lower()}"
                shutil.copy2(cov, e.pfad / cr)
                cover_kopien[key] = cr
            cov_rel = cover_kopien[key]
            if not e.daten.get("cover"):
                e.daten["cover"] = cov_rel
        e.dateien.append({"id": did, "original": rel, "quelle": str(q), "titel": titel_aus_name(q.name),
                          "gruppe": gruppe, "cover": cov_rel, "fertig": None, "analyse": None,
                          "analyse_fertig": None})
        n += 1
    if fortschritt:
        fortschritt(len(liste), len(liste), "")
    if not e.name and liste:
        e.daten["name"] = (liste[0][1] or titel_aus_name(liste[0][0].name)).split("/")[0]
    e.speichern()
    return n


def aus_ordner_aufbereiten(basis: Path, sd_quelle: Path, nr: int, plan: list[dict],
                           fortschritt=None, abbruch=None) -> Eintrag:
    """Eintrag zum Neu-Aufbereiten eines bestehenden Ordners. Die Dateien werden zuerst KOPIERT,
    beim Übernehmen behalten sie genau ihren Namen (also ihre Nummer)."""
    ordner = Path(sd_quelle) / planmod.ordner_sicher(nr)
    o = planmod.ordner_im_plan(plan, nr)
    art = (o or {}).get("art", "album")
    e = neu(basis, planmod.anzeigename(o) or f"Ordner {nr:02d}", art if art in ARTEN else "album",
            "aufbereiten", nr)
    mp3s = planmod.mp3_dateien(ordner)
    for i, q in enumerate(mp3s):
        if abbruch is not None and abbruch.is_set():
            break
        if fortschritt:
            fortschritt(i, len(mp3s), q.name)
        did = uuid.uuid4().hex[:10]
        rel = f"original/{did}.mp3"
        shutil.copy2(q, e.pfad / rel)
        e.dateien.append({"id": did, "original": rel, "quelle": str(q), "titel": titel_aus_name(q.name),
                          "alt_name": q.name, "gruppe": None, "cover": None, "fertig": None,
                          "analyse": None, "analyse_fertig": None})
    e.speichern()
    return e


def entfernen(e: Eintrag, ids: list[str]):
    e.pruefe_offen()
    for did in ids:
        d = e.datei(did)
        if not d:
            continue
        for k in ("original", "fertig"):
            if d.get(k):
                (e.pfad / d[k]).unlink(missing_ok=True)
        e.dateien.remove(d)
    e.speichern()


def reihenfolge(e: Eintrag, ids: list[str]):
    e.pruefe_offen()
    pos = {i: n for n, i in enumerate(ids)}
    e.dateien.sort(key=lambda d: pos.get(d["id"], 10**6))
    e.speichern()


# ------------------------------------------------------------------ Analyse / Umwandeln
def _schluessel(p: Path) -> str:
    s = p.stat()
    return f"{s.st_size}:{int(s.st_mtime)}"


def analyse_von(e: Eintrag, d: dict, fertig: bool = False) -> Analyse | None:
    roh = d.get("analyse_fertig" if fertig else "analyse")
    return Analyse.aus_dict(roh) if roh else None


def pruefziel(e: Eintrag, zf: Zielformat) -> tuple[float, float]:
    """LUFS-Ziel und erlaubte Abweichung für die Bewertung einzelner Dateien."""
    from .analyse import ALBUM_TOLERANZ, LUFS_TOLERANZ
    return zf.lufs, (ALBUM_TOLERANZ if e.pegel == "gemeinsam" else LUFS_TOLERANZ)


def bewerte_eintrag(e: Eintrag, zf: Zielformat):
    for d in e.dateien:
        for k in ("analyse", "analyse_fertig"):
            if d.get(k):
                a = Analyse.aus_dict(d[k])
                a.ampel, a.gruende = bewerten(a, zf, *pruefziel(e, zf))
                neu_d = a.als_dict()
                if d[k].get("schluessel"):
                    neu_d["schluessel"] = d[k]["schluessel"]
                d[k] = neu_d


def alle_analysieren(e: Eintrag, zf: Zielformat, fortschritt=None, abbruch=None, parallel: int | None = None,
                     auch_fertige: bool = True, neu_messen: bool = False) -> int:
    """Analysiert alle Dateien (Original und ggf. fertige Fassung). Ergebnis wird im Eintrag gespeichert."""
    auftraege = []
    for d in e.dateien:
        for k, rel in (("analyse", d.get("original")), ("analyse_fertig", d.get("fertig") if auch_fertige else None)):
            if not rel:
                continue
            p = e.pfad / rel
            if not p.exists():
                continue
            alt = d.get(k) or {}
            if not neu_messen and alt.get("schluessel") == _schluessel(p):
                continue
            auftraege.append((d, k, p))
    fertig_n = 0

    def eins(job):
        d, k, p = job
        if abbruch is not None and abbruch.is_set():
            return job, None
        return job, analysieren(p, True, abbruch)

    with ThreadPoolExecutor(max_workers=parallel or max(1, os.cpu_count() or 2)) as ex:
        for (d, k, p), a in ex.map(eins, auftraege):
            fertig_n += 1
            if a is not None:
                dd = a.als_dict(); dd["schluessel"] = _schluessel(p)
                d[k] = dd
            if fortschritt:
                fortschritt(fertig_n, len(auftraege), p.name)
    bewerte_eintrag(e, zf)
    e.speichern()
    return len(auftraege)


def alle_umwandeln(e: Eintrag, zf: Zielformat, fortschritt=None, abbruch=None, parallel: int | None = None,
                   nur_ids: list[str] | None = None) -> list:
    """Wandelt alle (oder die gewählten) Dateien nach fertig/ um. Originale bleiben unverändert."""
    e.pruefe_offen()
    dateien = [d for d in e.dateien if nur_ids is None or d["id"] in nur_ids]
    # Lautheit der Originale (aus der Analyse, sonst messen lassen)
    lufs = {}
    for d in dateien:
        a = analyse_von(e, d)
        lufs[d["id"]] = (a.lufs if a else None, a.dauer_s if a else None)
    gemeinsam_gain = None
    if e.pegel == "gemeinsam":
        if any(v[0] is None for v in lufs.values()):
            alle_analysieren(e, zf, None, abbruch, parallel, auch_fertige=False)
            for d in dateien:
                a = analyse_von(e, d)
                lufs[d["id"]] = (a.lufs if a else None, a.dauer_s if a else None)
        # immer über den GANZEN Eintrag, damit Teilumwandlungen zum Rest passen
        alle = [(analyse_von(e, d).lufs, analyse_von(e, d).dauer_s) for d in e.dateien if analyse_von(e, d)]
        gemeinsam_gain = gain_fuer(album_lautheit(alle), zf.lufs)

    def eins(d):
        if abbruch is not None and abbruch.is_set():
            return d, None
        q = e.pfad / d["original"]
        z = e.pfad / f"fertig/{d['id']}.mp3"
        l = lufs[d["id"]][0]
        return d, umwandeln(q, z, zf, lufs=l, gain=gemeinsam_gain, abbruch=abbruch)

    erg = []
    with ThreadPoolExecutor(max_workers=parallel or max(1, os.cpu_count() or 2)) as ex:
        for n, (d, r) in enumerate(ex.map(eins, dateien), 1):
            if r is not None:
                erg.append(r)
                if r.ok:
                    d["fertig"] = f"fertig/{d['id']}.mp3"
                    d["umgewandelt"] = True
                    d["gain"] = r.gain
                    d["analyse_fertig"] = None
            if fortschritt:
                fortschritt(n, len(dateien), d.get("titel", ""))
    e.daten["zielformat"] = zf.als_dict()
    e.speichern()
    return erg


def quelle_fuer_uebernahme(e: Eintrag, d: dict) -> Path | None:
    """Fertige Fassung; das Original nur, wenn die Datei nie umgewandelt wurde und schon MP3 ist."""
    if d.get("fertig") or d.get("umgewandelt"):
        f = e.pfad / d["fertig"] if d.get("fertig") else None
        return f if f is not None and f.is_file() else None
    o = e.pfad / d["original"]
    if o.suffix.lower() == ".mp3" and o.exists():
        return o
    return None


# ------------------------------------------------------------------ Übernehmen
@dataclass
class Vorschau:
    nr: int | None
    start: int = 1
    zuordnung: list = field(default_factory=list)   # (dict datei, Quelle Path|None, Zielname)
    fehler: list = field(default_factory=list)
    hinweise: list = field(default_factory=list)
    alte_dateien: list = field(default_factory=list)  # werden bei tausch/aufbereiten gesichert

    @property
    def ok(self) -> bool:
        return not self.fehler


def vorschau(e: Eintrag, sd_quelle: Path, plan: list[dict]) -> Vorschau:
    q = Path(sd_quelle)
    v = Vorschau(None)
    if not q.is_dir():
        v.fehler.append(f"SD-Quelle {q} nicht gefunden"); return v
    if not e.dateien:
        v.fehler.append("Keine Dateien im Eintrag"); return v
    if e.gesperrt:
        v.fehler.append("Dieser Eintrag ist schon übernommen."); return v
    if e.modus == "neu":
        v.nr = planmod.naechster_freier_ordner(q, plan)
        if v.nr is None:
            v.fehler.append("Alle 99 Ordner sind belegt"); return v
        if (q / f"{v.nr:02d}").exists():
            v.fehler.append(f"Ordner {v.nr:02d} gibt es schon"); return v
        v.start = 1
    else:
        v.nr = e.nr
        try:
            ordner = q / planmod.ordner_sicher(v.nr or 0)
        except ValueError as ex:
            v.fehler.append(str(ex)); return v
        o = planmod.ordner_im_plan(plan, v.nr)
        if not ordner.is_dir():
            v.fehler.append(f"Ordner {v.nr:02d} gibt es in der SD-Quelle nicht"); return v
        if e.modus == "anhaengen":
            v.start = planmod.naechste_dateinummer(ordner, o)
        elif e.modus == "tausch":
            v.start = 1
            v.alte_dateien = planmod.dateien_zum_ersetzen(ordner)
            if not planmod.ist_tauschordner(o):
                v.hinweise.append(f"Ordner {v.nr:02d} ist im Kartenplan NICHT als Tauschordner markiert. "
                                  "Karten mit Einzel/Von-bis auf diesen Ordner spielen danach etwas anderes!")
        elif e.modus == "aufbereiten":
            for d in e.dateien:
                n = (d.get("alt_name") or "").strip()
                if not n or "/" in n or "\\" in n or n in (".", ".."):
                    v.fehler.append(f"„{d.get('titel')}“: ursprünglicher Dateiname fehlt oder ist ungültig")
                elif d.get("fertig") and not (ordner / n).is_file():
                    v.fehler.append(f"{n} gibt es in Ordner {v.nr:02d} nicht mehr")
            if v.fehler:
                return v
            v.alte_dateien = [ordner / d["alt_name"] for d in e.dateien if d.get("fertig")]
    ende = v.start + len(e.dateien) - 1
    if ende > planmod.MAX_DATEIEN:
        v.fehler.append(f"Zu viele Dateien: Nummer {ende} > 255 (höchstens 255 pro Ordner)")
    namen = set()
    for i, d in enumerate(e.dateien):
        src = quelle_fuer_uebernahme(e, d)
        if e.modus == "aufbereiten":
            name = d.get("alt_name") or ""
            if not d.get("fertig"):
                src = None   # unveränderte Dateien bleiben einfach liegen
            elif src is None:
                v.fehler.append(f"„{d.get('titel')}“: umgewandelte Datei fehlt – bitte neu umwandeln")
        else:
            name = zielname(v.start + i, d.get("titel") or "Titel") if v.start + i <= 255 else ""
            if src is None and d.get("umgewandelt"):
                v.fehler.append(f"„{d.get('titel')}“: umgewandelte Datei fehlt – bitte neu umwandeln")
            elif src is None:
                v.fehler.append(f"„{d.get('titel')}“ ist kein MP3 und noch nicht umgewandelt")
        if name.lower() in namen:
            v.fehler.append(f"Name doppelt: {name}")
        namen.add(name.lower())
        v.zuordnung.append((d, src, name))
        a = analyse_von(e, d, fertig=bool(d.get("fertig"))) or analyse_von(e, d)
        if src is not None and (a is None or a.ampel != "gruen") and e.modus != "aufbereiten":
            v.hinweise.append(f"„{d.get('titel')}“: " + (", ".join(a.gruende) if a else "nicht geprüft"))
    if e.modus == "aufbereiten" and not any(s for _, s, _ in v.zuordnung):
        v.fehler.append("Noch keine Datei umgewandelt")
    return v


def _cover_sichern(e: Eintrag, d: dict, ziel_ordner: Path, nr: int, dateinr: int, name: str,
                   neu_erstellt: list) -> str | None:
    if not ziel_ordner:
        return None
    ziel = Path(ziel_ordner) / planmod.dateiname_saeubern(f"{nr:02d}-{dateinr:03d} {name}")[:150]
    rel = d.get("cover") or e.daten.get("cover")
    if rel and (e.pfad / rel).exists():
        src = e.pfad / rel
        z = ziel.with_name(ziel.name + (src.suffix.lower() if src.suffix.lower() != ".jpeg" else ".jpg"))
        if not z.exists():
            Path(ziel_ordner).mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, z)
            neu_erstellt.append(z)
        return str(z)
    a = analyse_von(e, d)
    if a and a.cover:
        z = ziel.with_name(ziel.name + ".jpg")
        if z.exists():
            return str(z)
        if cover_herausziehen(e.pfad / d["original"], z):
            neu_erstellt.append(z)
            return str(z)
    return None


def _sicherungsordner(basis: Path, nr: int, was: str) -> Path:
    p = Path(basis) / SICHERUNG / f"{nr:02d}-{was}-{datetime.now():%Y%m%d-%H%M%S}"
    p.mkdir(parents=True, exist_ok=False)
    return p


@dataclass
class Bericht:
    nr: int
    dateien: list = field(default_factory=list)
    cover: list = field(default_factory=list)
    plan_sicherung: str | None = None
    alt_gesichert: str | None = None


def _plan_sicher_laden(plan_pfad: Path, sd_quelle: Path) -> list[dict]:
    """Plan für das Schreiben laden. Nie einen Plan schreiben, der nur den neuen Ordner enthält,
    wenn es in der SD-Quelle schon Nummernordner gibt (dann fehlt/ist kaputt etwas)."""
    plan = planmod.laden(plan_pfad)          # wirft PlanFehler bei kaputter Datei
    if not plan and planmod.nummern_ordner(sd_quelle):
        if Path(plan_pfad).is_file():
            raise planmod.PlanFehler("plan.json ist leer, aber die SD-Quelle hat schon Ordner – abgebrochen, "
                                     "damit der Kartenplan nicht überschrieben wird.")
        raise planmod.PlanFehler(f"Kartenplan {plan_pfad} nicht gefunden, aber die SD-Quelle hat schon Ordner – "
                                 "bitte den Pfad in den Einstellungen prüfen.")
    return plan


def _teilname(name: str) -> str:
    # versteckt (Punkt vorne), damit halbe Dateien nie auf die Karte kopiert werden
    return f".{name}.teil"


def uebernehmen(e: Eintrag, sd_quelle: Path, plan_pfad: Path, cover_ordner: Path | None,
                fortschritt=None) -> Bericht:
    """Kopiert die Dateien des Eintrags in die SD-Quelle und ergänzt plan.json – ganz oder gar nicht:
    1. alles als versteckte .teil-Dateien in den Zielordner kopieren
    2. alte Dateien (tausch/aufbereiten) in die Sicherung verschieben
    3. .teil-Dateien umbenennen   4. plan.json schreiben
    Geht unterwegs etwas schief, wird alles zurückgerollt. Bestehende Nummern werden nie verändert.
    Wirft ValueError (bzw. PlanFehler), wenn etwas nicht passt."""
    e.pruefe_offen()
    q = Path(sd_quelle)
    plan = _plan_sicher_laden(plan_pfad, q) if e.modus != "aufbereiten" else planmod.laden(plan_pfad)
    v = vorschau(e, q, plan)
    if not v.ok:
        raise ValueError("\n".join(v.fehler))
    nr = v.nr
    ordner = q / f"{nr:02d}"
    basis = e.pfad.parent
    b = Bericht(nr)
    aufgaben = [(d, src, name) for d, src, name in v.zuordnung if src is not None]
    for _, _, name in aufgaben:
        if e.modus != "aufbereiten" and (ordner / name).exists():
            raise ValueError(f"{ordner / name} gibt es schon – abgebrochen (nichts verändert)")

    ordner_neu = False
    teile: list[Path] = []          # geschriebene .teil-Dateien
    gesichert: list[tuple[Path, Path]] = []   # (alt, in Sicherung)
    fertige: list[Path] = []        # umbenannte Zieldateien
    covers: list[Path] = []
    sich: Path | None = None
    try:
        # 0. Cover sichern + Folgen bestimmen
        episoden = []
        if e.modus != "aufbereiten":
            if e.art == "serie":
                gruppen: list[tuple[str, list]] = []
                for i, (d, src, name) in enumerate(v.zuordnung):
                    nummer = v.start + i
                    g = d.get("gruppe") if e.folgen_je == "ordner" else None
                    if g and gruppen and gruppen[-1][0] == g:
                        gruppen[-1][1].append((d, nummer))
                    else:
                        gruppen.append((g or f"#{d['id']}", [(d, nummer)]))
                for g, teil in gruppen:
                    d0, n0 = teil[0]
                    titel = g.split("/")[-1] if not g.startswith("#") else (d0.get("titel") or "")
                    cov = _cover_sichern(e, d0, cover_ordner, nr, n0, titel, covers) if cover_ordner else None
                    episoden.append({"titel": titel, "von": n0, "bis": teil[-1][1], "cover": cov, "auf_karte": True})
            else:
                d0 = v.zuordnung[0][0]
                cov = _cover_sichern(e, d0, cover_ordner, nr, v.start, e.name, covers) if cover_ordner else None
                episoden.append({"titel": e.name, "von": v.start, "bis": v.start + len(v.zuordnung) - 1,
                                 "cover": cov, "auf_karte": True})

        # 1. alles als .teil kopieren
        if e.modus == "neu":
            ordner.mkdir(); ordner_neu = True
        for i, (d, src, name) in enumerate(aufgaben):
            if fortschritt:
                fortschritt(i, len(aufgaben), name)
            t = ordner / _teilname(name)
            teile.append(t)
            shutil.copyfile(src, t)
            with open(t, "rb+") as fh:
                os.fsync(fh.fileno())

        # 2. alte Dateien sichern (verschieben, nicht löschen)
        zu_sichern = [p for p in v.alte_dateien if p.is_file()] if e.modus in ("tausch", "aufbereiten") else []
        if zu_sichern:
            sich = _sicherungsordner(basis, nr, e.modus)
            for p in zu_sichern:
                z = sich / p.name
                shutil.move(str(p), z)
                gesichert.append((p, z))
            b.alt_gesichert = str(sich)

        # 3. umbenennen
        for (d, src, name), t in zip(aufgaben, teile):
            ziel = ordner / name
            if ziel.exists():
                raise ValueError(f"{ziel} gibt es schon – abgebrochen")
            os.rename(t, ziel)
            fertige.append(ziel)

        # 4. Plan ergänzen
        if e.modus != "aufbereiten":
            o = planmod.ordner_im_plan(plan, nr)
            if e.modus == "neu" or o is None:
                o = {"nr": nr, "serie": e.name, "art": e.art, "episoden": []}
                plan.append(o)
            if e.modus == "tausch" and not planmod.ist_tauschordner(o):
                # Nutzer hat bewusst einen normalen Ordner ausgetauscht
                o.update({"serie": e.name, "art": e.art, "episoden": episoden})
                o.pop("teil", None)
            elif e.modus == "tausch":
                o["inhalt"] = e.name
                if o.get("episoden"):
                    o["episoden"][0]["bis"] = len(v.zuordnung)
                    o["episoden"] = o["episoden"][:1]
                else:
                    o["episoden"] = [{"titel": o.get("serie", e.name), "von": 1, "bis": len(v.zuordnung),
                                      "cover": None, "auf_karte": True}]
            else:
                o.setdefault("episoden", []).extend(episoden)
            b.plan_sicherung = str(planmod.speichern(plan_pfad, plan) or "") or None
    except BaseException:
        _zurueckrollen(teile, fertige, gesichert, covers, ordner if ordner_neu else None, sich)
        raise

    b.dateien = [str(p) for p in fertige]
    b.cover = [ep["cover"] for ep in episoden if ep.get("cover")] if e.modus != "aufbereiten" else []
    e.daten["uebernommen"] = {"zeit": jetzt(), "nr": nr, "dateien": len(b.dateien)}
    e.speichern()
    return b


def _zurueckrollen(teile, fertige, gesichert, covers, neuer_ordner, sich):
    """Alles wie vorher: neue Dateien weg, gesicherte zurück."""
    for p in list(fertige) + list(teile):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    for alt, z in reversed(gesichert):
        try:
            if z.exists() and not alt.exists():
                shutil.move(str(z), alt)
        except OSError:
            pass
    for c in covers:
        try:
            c.unlink(missing_ok=True)
        except OSError:
            pass
    for o in (sich, neuer_ordner):
        try:
            if o is not None and o.is_dir() and not any(o.iterdir()):
                o.rmdir()
        except OSError:
            pass
