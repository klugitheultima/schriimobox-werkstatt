"""Bestückungsliste: erzeugen, mit vorhandenen Dateien vergleichen, Lötliste merken (ohne Qt)."""
from __future__ import annotations
import csv
import html
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .modell import Bauteil, Platine, natuerlich

# Montageart -> Text für die Oberfläche
MONTAGE_TEXT = {
    "SMD": "SMD – bestückt JLCPCB",
    "THT": "THT – von Hand löten",
    "Lötbrücke": "Lötbrücke – nur bei Bedarf mit Zinn schließen",
    "Bohrloch": "Bohrloch – nichts zu löten",
    "": "—",
}


def montage(b: Bauteil) -> str:
    """'SMD', 'THT', 'Lötbrücke', 'Bohrloch' oder ''."""
    if b.art in ("SMD", "THT") and b.im_bom:
        return b.art
    if not b.pads or all(p.art == "np_thru_hole" for p in b.pads):
        return "Bohrloch"
    if b.ref.startswith("JP") or "jumper" in b.footprint.lower():
        return "Lötbrücke"
    return b.art


@dataclass
class Position:
    """Eine Zeile der Bestückungsliste: gleiche Teile zusammengefasst."""
    refs: list[str]
    wert: str
    footprint: str
    lcsc: str = ""
    montage: str = ""
    seite: str = "oben"
    gruppe: str = ""

    @property
    def menge(self) -> int:
        return len(self.refs)

    @property
    def refs_text(self) -> str:
        return refs_zusammenfassen(self.refs)


def refs_zusammenfassen(refs: list[str]) -> str:
    """['C1','C2','C16','C17','C18'] -> 'C1,C2,C16-C18' (wie KiCad: ab 3 in Folge ein Bereich)."""
    teile = []
    gruppen: list[list[tuple[str, int, str]]] = []
    for r in sorted(refs, key=natuerlich):
        m = re.match(r"^([A-Za-z#_]+)(\d+)$", r)
        if not m:
            gruppen.append([(r, -1, r)])
            continue
        vor, n = m.group(1), int(m.group(2))
        if gruppen and gruppen[-1][-1][1] >= 0 and gruppen[-1][-1][0] == vor and gruppen[-1][-1][1] == n - 1:
            gruppen[-1].append((vor, n, r))
        else:
            gruppen.append([(vor, n, r)])
    for g in gruppen:
        if len(g) >= 3:
            teile.append(f"{g[0][2]}-{g[-1][2]}")
        else:
            teile += [x[2] for x in g]
    return ",".join(teile)


def refs_aufloesen(text: str) -> list[str]:
    """'C1,C2,C16-C18' -> ['C1','C2','C16','C17','C18']."""
    aus = []
    for t in re.split(r"[,\s]+", text.strip()):
        if not t:
            continue
        m = re.match(r"^([A-Za-z#_]+)(\d+)-([A-Za-z#_]*)(\d+)$", t)
        if m:
            vor = m.group(1)
            aus += [f"{vor}{i}" for i in range(int(m.group(2)), int(m.group(4)) + 1)]
        else:
            aus.append(t)
    return aus


def positionen(pl: Platine) -> list[Position]:
    """Gruppiert nach Wert + Footprint, sortiert wie Stueckliste.csv (nach erster Referenz)."""
    gr: dict[tuple, Position] = {}
    for ref in pl.refs():
        b = pl.bauteile[ref]
        schl = (b.wert, b.footprint)
        p = gr.get(schl)
        if p is None:
            p = gr[schl] = Position([], b.wert, b.footprint, montage=montage(b), seite=b.seite, gruppe=b.gruppe)
        p.refs.append(ref)
        if b.lcsc and not p.lcsc:
            p.lcsc = b.lcsc
    return sorted(gr.values(), key=lambda p: natuerlich(p.refs[0]))


def filtern(pos: list[Position], art: str) -> list[Position]:
    """art: 'alle', 'hand' (THT + Lötbrücken), 'smd'."""
    if art == "hand":
        return [p for p in pos if p.montage in ("THT", "Lötbrücke")]
    if art == "smd":
        return [p for p in pos if p.montage == "SMD"]
    return list(pos)


# --------------------------------------------------------------------------- Export
SPALTEN = ["Menge", "Referenzen", "Wert", "Footprint", "LCSC", "Art"]


def als_csv(pos: list[Position], geloetet: set[str] | None = None) -> str:
    f = io.StringIO()
    w = csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n")
    kopf = SPALTEN + (["Gelötet"] if geloetet is not None else [])
    w.writerow(kopf)
    for p in pos:
        z = [p.menge, p.refs_text, p.wert, p.footprint, p.lcsc, p.montage]
        if geloetet is not None:
            z.append("ja" if all(r in geloetet for r in p.refs) else "")
        w.writerow(z)
    return f.getvalue()


def als_html(pos: list[Position], titel: str, geloetet: set[str] | None = None, untertitel: str = "") -> str:
    """HTML für den PDF-Export (QTextDocument)."""
    e = html.escape
    z = [f"<h2>{e(titel)}</h2>"]
    if untertitel:
        z.append(f"<p>{e(untertitel)}</p>")
    z.append('<table border="1" cellspacing="0" cellpadding="3" width="100%">')
    z.append("<tr>" + "".join(f"<th align='left'>{e(s)}</th>" for s in ["✓"] + SPALTEN) + "</tr>")
    for p in pos:
        fertig = geloetet is not None and all(r in geloetet for r in p.refs)
        z.append("<tr>" + "".join(f"<td>{e(str(s))}</td>" for s in [
            "☑" if fertig else "☐", p.menge, p.refs_text, p.wert, p.footprint.split(":", 1)[-1], p.lcsc, p.montage]) + "</tr>")
    z.append("</table>")
    n = sum(p.menge for p in pos)
    z.append(f"<p>{len(pos)} Positionen, {n} Bauteile.</p>")
    return "\n".join(z)


# --------------------------------------------------------------------------- Lötliste
class Loetliste:
    """Häkchen 'schon geloetet' pro Platine (Schlüssel: Pfad der .kicad_pcb)."""

    def __init__(self, datei: Path, platine_schluessel: str):
        self.datei = Path(datei)
        self.schluessel = platine_schluessel
        self.geloetet: set[str] = set()
        try:
            roh = json.loads(self.datei.read_text(encoding="utf-8"))
            self.geloetet = set(roh.get(self.schluessel, {}).get("geloetet", []))
        except (OSError, ValueError, AttributeError):
            pass

    def setzen(self, refs, an: bool):
        for r in refs:
            (self.geloetet.add if an else self.geloetet.discard)(r)
        self.speichern()

    def speichern(self):
        try:
            roh = json.loads(self.datei.read_text(encoding="utf-8"))
            if not isinstance(roh, dict):
                roh = {}
        except (OSError, ValueError):
            roh = {}
        roh[self.schluessel] = {"geloetet": sorted(self.geloetet, key=natuerlich)}
        self.datei.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.datei.with_suffix(".tmp")
        tmp.write_text(json.dumps(roh, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.datei)


# --------------------------------------------------------------------------- Vergleich
@dataclass
class Zeile:
    """Eine Zeile einer vorhandenen Datei + Ergebnis des Vergleichs."""
    werte: list[str]
    status: str = "gleich"            # gleich / anders / fehlt
    hinweis: str = ""


@dataclass
class Vergleich:
    datei: Path
    spalten: list[str] = field(default_factory=list)
    zeilen: list[Zeile] = field(default_factory=list)
    nur_platine: list[str] = field(default_factory=list)   # Refs, die in der Datei fehlen
    fehler: str = ""

    @property
    def unterschiede(self) -> int:
        return sum(1 for z in self.zeilen if z.status != "gleich") + (1 if self.nur_platine else 0)


def _lies_csv(pfad: Path) -> tuple[list[str], list[list[str]]]:
    with open(pfad, newline="", encoding="utf-8-sig") as f:
        r = list(csv.reader(f))
    return (r[0], r[1:]) if r else ([], [])


def vergleiche_stueckliste(pl: Platine, pfad: Path) -> Vergleich:
    """Stueckliste.csv (Referenz, Wert, Footprint) gegen die Platine."""
    v = Vergleich(Path(pfad))
    try:
        v.spalten, roh = _lies_csv(pfad)
    except OSError as e:
        v.fehler = str(e)
        return v
    idx = {s.lower(): i for i, s in enumerate(v.spalten)}
    ir = idx.get("referenz", idx.get("reference", idx.get("refs", 0)))
    iw = idx.get("wert", idx.get("value", 1))
    iff = idx.get("footprint", 2)
    gesehen = set()
    for z in roh:
        if not z:
            continue
        refs = refs_aufloesen(z[ir]) if len(z) > ir else []
        wert = z[iw] if len(z) > iw else ""
        fp = z[iff] if len(z) > iff else ""
        zeile = Zeile(z)
        probleme = []
        for r in refs:
            gesehen.add(r)
            b = pl.bauteile.get(r)
            if b is None:
                probleme.append(f"{r} gibt es auf der Platine nicht")
                continue
            if b.wert != wert:
                probleme.append(f"{r}: Wert auf der Platine „{b.wert}“")
            if fp and b.footprint != fp and b.footprint_kurz != fp.split(":", 1)[-1]:
                probleme.append(f"{r}: Footprint auf der Platine „{b.footprint}“")
        if probleme:
            zeile.status = "fehlt" if all("nicht" in p for p in probleme) else "anders"
            zeile.hinweis = "; ".join(probleme)
        v.zeilen.append(zeile)
    v.nur_platine = [r for r in pl.refs() if r not in gesehen]
    return v


def vergleiche_jlcpcb_bom(pl: Platine, pfad: Path) -> Vergleich:
    """BOM_JLCPCB.csv (Comment, Designator, Footprint, LCSC Part #) gegen die Platine."""
    v = Vergleich(Path(pfad))
    try:
        v.spalten, roh = _lies_csv(pfad)
    except OSError as e:
        v.fehler = str(e)
        return v
    idx = {s.lower(): i for i, s in enumerate(v.spalten)}
    ic, ide, iff = idx.get("comment", 0), idx.get("designator", 1), idx.get("footprint", 2)
    gesehen = set()
    for z in roh:
        if not z:
            continue
        zeile = Zeile(z)
        probleme = []
        for r in refs_aufloesen(z[ide] if len(z) > ide else ""):
            gesehen.add(r)
            b = pl.bauteile.get(r)
            if b is None:
                probleme.append(f"{r} gibt es auf der Platine nicht")
                continue
            if montage(b) != "SMD":
                probleme.append(f"{r} ist kein SMD-Teil")
            if b.seite != "oben":
                probleme.append(f"{r} liegt unten")
            kommentar = z[ic] if len(z) > ic else ""
            if b.wert and not kommentar.startswith(b.wert):
                probleme.append(f"{r}: Wert auf der Platine „{b.wert}“")
            fp = z[iff] if len(z) > iff else ""
            if fp and fp != b.footprint_kurz:
                probleme.append(f"{r}: Footprint auf der Platine „{b.footprint_kurz}“")
        if probleme:
            zeile.status = "fehlt" if all("nicht" in p and "kein" not in p for p in probleme) else "anders"
            zeile.hinweis = "; ".join(probleme)
        v.zeilen.append(zeile)
    v.nur_platine = [r for r in pl.refs() if montage(pl.bauteile[r]) == "SMD" and r not in gesehen]
    return v


def _mm(s: str) -> float | None:
    try:
        return float(s.strip().removesuffix("mm"))
    except (ValueError, AttributeError):
        return None


def vergleiche_jlcpcb_cpl(pl: Platine, pfad: Path, toleranz: float = 0.05) -> Vergleich:
    """CPL_JLCPCB.csv (Designator, Mid X, Mid Y, Layer, Rotation) gegen Lage auf der Platine.

    KiCad schreibt Y nach oben (negativ). Die Drehung weicht absichtlich ab
    (JLCPCB-Korrekturen), sie wird nur angezeigt, nicht bewertet.
    """
    v = Vergleich(Path(pfad))
    try:
        v.spalten, roh = _lies_csv(pfad)
    except OSError as e:
        v.fehler = str(e)
        return v
    idx = {s.lower(): i for i, s in enumerate(v.spalten)}
    ide, ix, iy, il = idx.get("designator", 0), idx.get("mid x", 1), idx.get("mid y", 2), idx.get("layer", 3)
    gesehen = set()
    for z in roh:
        if not z:
            continue
        zeile = Zeile(z)
        r = z[ide] if len(z) > ide else ""
        gesehen.add(r)
        b = pl.bauteile.get(r)
        if b is None:
            zeile.status, zeile.hinweis = "fehlt", f"{r} gibt es auf der Platine nicht"
        else:
            x, y = _mm(z[ix]) if len(z) > ix else None, _mm(z[iy]) if len(z) > iy else None
            probleme = []
            if x is None or y is None or abs(x - b.x) > toleranz or abs(-y - b.y) > toleranz:
                probleme.append(f"Lage auf der Platine: {b.x:.3f} / {-b.y:.3f} mm")
            lage = (z[il] if len(z) > il else "").lower()
            if (lage == "top") != (b.seite == "oben"):
                probleme.append(f"Seite auf der Platine: {b.seite}")
            if probleme:
                zeile.status, zeile.hinweis = "anders", "; ".join(probleme)
        v.zeilen.append(zeile)
    v.nur_platine = [r for r in pl.refs() if montage(pl.bauteile[r]) == "SMD" and r not in gesehen]
    return v
