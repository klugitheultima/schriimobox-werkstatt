"""Karten der Schriimobox: Datenmodell, karten.json, Vorschläge aus plan.json.

karten.json liegt neben plan.json und enthält
    {"version": 1, "layout": {...}, "karten": [{...}, ...]}
"""
from __future__ import annotations
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

# TonUINO-TNG (chip_card.hpp, pmode_t). Benutzt werden v. a. 2, 3, 4, 8.
MODI = {
    1: "Hörspiel",
    2: "Album",
    3: "Party",
    4: "Einzel",
    5: "Hörbuch",
    7: "Hörspiel von–bis",
    8: "Album von–bis",
    9: "Party von–bis",
    10: "Hörbuch einzeln",
    16: "Hörbuch von–bis",
}
MODI_EINE_DATEI = {4}             # Datei = von
MODI_VON_BIS = {7, 8, 9, 16}      # Start- und Enddatei

# Spezialkarten (werden im Admin-Menü erstellt, kein Ordner)
SPEZIAL = {
    "admin": ("Admin-Karte", "Admin-Menü → Admin-Karte erstellen"),
    "schlummer": ("Schlummer", "Admin-Menü → Modifikationskarte → Schlummermodus"),
    "stopptanz": ("Stopptanz", "Admin-Menü → Modifikationskarte → Stopptanz"),
    "feuerwasserluft": ("Feuer-Wasser-Luft", "Admin-Menü → Modifikationskarte → Feuer-Wasser-Luft"),
    "kita": ("Kita-Modus", "Admin-Menü → Modifikationskarte → Kita-Modus"),
    "sperre": ("Tastensperre", "Admin-Menü → Modifikationskarte → Tastensperre"),
    "wiederholen": ("Titel wiederholen", "Admin-Menü → Modifikationskarte → Titel wiederholen"),
}

FARBEN = ["#b3261e", "#d18b00", "#3d5a9e", "#1f6fb2", "#c0392b", "#2e8b57", "#c2562b",
          "#7048e8", "#0c8599", "#d6336c", "#444444", "#e07b39", "#2b3a67", "#8a2b2b"]


@dataclass
class Karte:
    id: str = ""
    ordner: int = 0                 # 1..99, 0 bei Spezialkarten
    modus: int = 4                  # siehe MODI
    von: int = 1
    bis: int = 1
    spezial: str = ""               # Schlüssel aus SPEZIAL, sonst ""
    oberzeile: str = ""
    titel: str = ""
    cover: str = ""                 # Dateiname im Cover-Ordner oder absoluter Pfad
    symbol: str = ""                # Schlüssel aus grafiken.BILDER (wenn kein Cover)
    farbe: str = "#1f6fb2"
    zusatz: str = ""
    hinweis: str = ""               # eigener Anlern-Hinweis; leer = automatisch
    gedruckt: bool = False
    angelernt: bool = False

    @classmethod
    def aus_dict(cls, d: dict) -> "Karte":
        namen = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in namen})

    # ---- abgeleitete Texte --------------------------------------------------
    @property
    def modus_name(self) -> str:
        if self.spezial:
            return "Spezialkarte"
        return MODI.get(self.modus, f"Modus {self.modus}")

    def dateien_text(self) -> str:
        if self.spezial:
            return ""
        if self.modus in MODI_EINE_DATEI:
            return f"{self.von}"
        if self.modus in MODI_VON_BIS:
            return f"{self.von} – {self.bis}"
        return "alle"

    def anlern_hinweis(self) -> str:
        """Kurzer grauer Hinweis unten auf dem Aufkleber."""
        if self.hinweis:
            return self.hinweis
        if self.spezial:
            return SPEZIAL.get(self.spezial, ("", "Admin-Menü"))[1]
        m = MODI.get(self.modus, "")
        kurz = "von–bis" if self.modus == 8 else m
        teile = [f"Modus {self.modus} {kurz}".strip()]
        if self.modus == 3 and self.ordner:
            teile = ["Modus 3 Party (oder 2 Album)"]
        teile.append(f"Ordner {self.ordner:02d}")
        if self.modus in MODI_EINE_DATEI:
            teile.append(f"Datei {self.von}")
        elif self.modus in MODI_VON_BIS:
            teile.append(f"Datei {self.von} – {self.bis}")
        return " · ".join(teile)

    def tastenweg(self) -> str:
        """Ausführlicher Weg zum Anlernen für die Kartenliste."""
        if self.spezial:
            weg = SPEZIAL.get(self.spezial, ("", "Admin-Menü"))[1]
            return weg.replace("Admin-Menü", "Admin-Menü (alle drei Tasten lange drücken)", 1)
        w = [f"Modus {self.modus}: {zaehlen(self.modus)}", f"Ordner {self.ordner}: {zaehlen(self.ordner)}"]
        if self.modus in MODI_EINE_DATEI:
            w.append(f"Datei {self.von}: {zaehlen(self.von)}")
        elif self.modus in MODI_VON_BIS:
            w.append(f"Start {self.von}: {zaehlen(self.von)}")
            w.append(f"Ende {self.bis}: {zaehlen(self.bis)}")
        return " → ".join(x + ", Pause" for x in w)

    def anzeige(self) -> str:
        return f"{self.oberzeile} – {self.titel}".strip(" –").replace("\u00ad", "")


def zaehlen(n: int) -> str:
    """Wie oft „lauter“ drücken: lange drücken springt 10 weiter."""
    if n < 10:
        return f"{n}× lauter"
    z, e = divmod(n, 10)
    s = f"{z}× lang"
    return s + (f" + {e}× kurz" if e else "")


# ---------------------------------------------------------------- Layout
@dataclass
class Layout:
    breite: float = 85.0            # mm (Karte 85,6 x 54, Aufkleber etwas kleiner)
    hoehe: float = 53.5
    spalten: int = 2
    zeilen: int = 5
    luecke_x: float = 3.0           # mm zwischen den Aufklebern
    luecke_y: float = 3.0
    zentriert: bool = True          # Ränder automatisch, Raster mittig auf A4
    rand_links: float = 18.5
    rand_oben: float = 8.75
    ecken: float = 3.2              # Eckenradius mm
    schnittlinie: bool = True       # gestrichelte Linie um jeden Aufkleber
    widmung_zeigen: bool = True

    @classmethod
    def aus_dict(cls, d: dict | None) -> "Layout":
        namen = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in (d or {}).items() if k in namen})

    @property
    def pro_seite(self) -> int:
        return max(1, self.spalten * self.zeilen)

    def ursprung(self, seite_b: float = 210.0, seite_h: float = 297.0) -> tuple[float, float]:
        if self.zentriert:
            gb = self.spalten * self.breite + (self.spalten - 1) * self.luecke_x
            gh = self.zeilen * self.hoehe + (self.zeilen - 1) * self.luecke_y
            return (seite_b - gb) / 2, (seite_h - gh) / 2
        return self.rand_links, self.rand_oben

    def platz(self, i: int) -> tuple[float, float]:
        """Linke obere Ecke (mm) des i-ten Platzes (0-basiert) auf der Seite."""
        x0, y0 = self.ursprung()
        s, z = i % self.spalten, i // self.spalten
        return x0 + s * (self.breite + self.luecke_x), y0 + z * (self.hoehe + self.luecke_y)


# ---------------------------------------------------------------- Datei
@dataclass
class Kartenbestand:
    karten: list[Karte] = field(default_factory=list)
    layout: Layout = field(default_factory=Layout)

    def neue_id(self) -> str:
        n = 1 + max((int(k.id[1:]) for k in self.karten if re.fullmatch(r"k\d+", k.id)), default=0)
        return f"k{n}"


def kartendatei(plan: Path | None) -> Path | None:
    return Path(plan).parent / "karten.json" if plan else None


class KartendateiKaputt(Exception):
    """karten.json ließ sich nicht lesen. `sicherung` = Pfad der Sicherungskopie (oder None)."""
    def __init__(self, pfad: Path, grund: Exception, sicherung: Path | None):
        super().__init__(f"{pfad}: {grund}")
        self.pfad, self.grund, self.sicherung = pfad, grund, sicherung


def laden(pfad: Path) -> Kartenbestand:
    """karten.json lesen. Wirft ValueError, wenn der Inhalt nicht passt."""
    roh = json.loads(Path(pfad).read_text(encoding="utf-8"))
    if not isinstance(roh, dict) or not isinstance(roh.get("karten", []), list):
        raise ValueError("unerwarteter Aufbau (keine Kartenliste)")
    try:
        return Kartenbestand([Karte.aus_dict(k) for k in roh.get("karten", [])], Layout.aus_dict(roh.get("layout")))
    except (TypeError, AttributeError) as ex:
        raise ValueError(f"unerwarteter Aufbau ({ex})") from ex


def sichern_kaputt(pfad: Path) -> Path | None:
    """Unlesbare Datei als karten.json.kaputt-JJJJMMTT-HHMMSS daneben kopieren."""
    import shutil
    from datetime import datetime
    pfad = Path(pfad)
    ziel = pfad.with_name(f"{pfad.name}.kaputt-{datetime.now():%Y%m%d-%H%M%S}")
    try:
        shutil.copy2(pfad, ziel)
        return ziel
    except OSError:
        return None


def speichern(pfad: Path, bestand: Kartenbestand) -> None:
    pfad = Path(pfad)
    daten = {"version": 1, "layout": asdict(bestand.layout), "karten": [asdict(k) for k in bestand.karten]}
    # atomar: erst vollständig in eine Nebendatei schreiben, dann in einem Schritt ersetzen
    tmp = pfad.with_name(pfad.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(daten, ensure_ascii=False, indent=1))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, pfad)


# ---------------------------------------------------------------- Vorschläge aus plan.json
def _strich(t: str) -> str:
    return t.replace(" - ", " – ")


def _farbe(serie: str, nr: int) -> str:
    """Stabile Farbe je Serienname (gleiche Serie = gleiche Farbe), sonst nach Ordnernummer."""
    name = serie.strip().lower()
    if not name:
        return FARBEN[nr % len(FARBEN)]
    h = int(hashlib.md5(name.encode("utf-8")).hexdigest(), 16)
    return FARBEN[h % len(FARBEN)]


def cover_finden(cover_ordner: Path | None, ordner: int, datei: int) -> str:
    """Sucht „NN-DDD Titel.jpg“ im Cover-Ordner, gibt den Dateinamen zurück (oder "")."""
    if not cover_ordner or not Path(cover_ordner).is_dir():
        return ""
    vorne = f"{ordner:02d}-{datei:03d} "
    for p in sorted(Path(cover_ordner).iterdir()):
        if p.name.startswith(vorne) and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            return p.name
    return ""


def _kurz_serie(serie: str) -> str:
    s = serie.replace(" – Gute-Nacht-Geschichten", " · Gute-Nacht")
    return s


def spezialkarten() -> list[Karte]:
    return [
        Karte(spezial="schlummer", modus=0, oberzeile="Spezialkarte", titel="Schlummer\u00adkarte",
              symbol="schlummer", farbe="#2b3a67", zusatz="Gute Nacht! Musik geht nach einer Weile leise aus."),
        Karte(spezial="admin", modus=0, oberzeile="Spezialkarte", titel="Admin\u00adkarte",
              symbol="admin", farbe="#8a2b2b", zusatz="Nur für Eltern: öffnet das Einstellungs-Menü."),
    ]


def vorschlaege(plan: list[dict], cover_ordner: Path | None = None, fertig: bool = False) -> list[Karte]:
    """Karten-Vorschläge: Spezialkarten + jede Folge mit auf_karte + jedes Album/Tauschordner.
    fertig=True: alle als gedruckt und angelernt markieren (die Karten gibt es schon)."""
    karten = spezialkarten()
    for o in plan:
        nr, art, serie = int(o["nr"]), o.get("art", "serie"), o.get("serie", "")
        drauf = [e for e in o.get("episoden", []) if e.get("auf_karte", True)]
        if art == "tausch":
            slot = o.get("slot") or (drauf[0]["titel"][-1:] if drauf else "")
            titel = drauf[0]["titel"] if drauf else re.sub(r"\s*\(.*\)$", "", serie)
            sym = f"musik{slot}" if f"musik{slot}" in ("musik1", "musik2", "musik3") else "musik1"
            karten.append(Karte(ordner=nr, modus=3, oberzeile="Musik-Mix", titel=titel, symbol=sym,
                                farbe={"musik1": "#d6336c", "musik2": "#7048e8", "musik3": "#0c8599"}[sym],
                                zusatz="Wechselnde Musik – Überraschung!"))
            continue
        if art == "album":
            if not drauf:
                continue
            m = re.match(r"^(.*?)\s*-\s*(\d{4})$", serie)
            titel, jahr = (m.group(1), m.group(2)) if m else (serie, "")
            titel = re.sub(r"\s*\((.*?)\)$", "", titel)
            cov = cover_finden(cover_ordner, nr, 1)
            k = Karte(ordner=nr, modus=2, oberzeile="Album" + (f" · {jahr}" if jahr else ""), titel=_strich(titel),
                      cover=cov, farbe=_farbe(serie, nr))
            if not cov:
                k.symbol = "kinderlieder"
            karten.append(k)
            continue
        for e in drauf:
            von, bis = int(e.get("von", 1)), int(e.get("bis", 1))
            cov = cover_finden(cover_ordner, nr, von)
            k = Karte(ordner=nr, modus=4 if von == bis else 8, von=von, bis=bis,
                      oberzeile=_kurz_serie(serie), titel=_strich(e.get("titel", "")),
                      cover=cov, farbe=_farbe(serie, nr))
            if not cov:
                k.symbol = "kinderlieder"
            karten.append(k)
    for i, k in enumerate(karten, 1):
        k.id = f"k{i}"
        k.gedruckt = k.angelernt = fertig
    return karten


def bestand_fuer_plan(plan_pfad: Path | None, cover_ordner: Path | None,
                      fertig: bool = True) -> tuple[Kartenbestand, bool]:
    """karten.json laden oder (beim ersten Mal) aus plan.json vorschlagen. 2. Wert: neu erzeugt?

    Beim ersten Mal gilt „auf_karte“ im Plan als „Karte existiert schon“: fertig=True markiert
    die Vorschläge als gedruckt + angelernt."""
    kd = kartendatei(plan_pfad)
    if kd and kd.is_file():
        try:
            return laden(kd), False
        except (OSError, ValueError) as ex:
            raise KartendateiKaputt(kd, ex, sichern_kaputt(kd)) from ex
    plan = []
    if plan_pfad and Path(plan_pfad).is_file():
        plan = json.loads(Path(plan_pfad).read_text(encoding="utf-8"))
    return Kartenbestand(vorschlaege(plan, cover_ordner, fertig=fertig)), True


def fehlende_vorschlaege(bestand: Kartenbestand, plan: list[dict], cover_ordner: Path | None) -> list[Karte]:
    """Vorschläge, die es im Bestand noch nicht gibt (gleiche Ordner/Modus/Datei bzw. Spezial)."""
    def schluessel(k: Karte):
        return ("s", k.spezial) if k.spezial else (k.ordner, k.von if k.modus in MODI_EINE_DATEI | MODI_VON_BIS else 0)
    da = {schluessel(k) for k in bestand.karten}
    # neue Karten sind noch nicht gedruckt/angelernt; vorhandene werden nicht angefasst
    neu = [k for k in vorschlaege(plan, cover_ordner, fertig=False) if schluessel(k) not in da]
    for k in neu:
        k.id = bestand.neue_id()
        bestand.karten.append(k)
    return neu
