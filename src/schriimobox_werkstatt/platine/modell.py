"""Datenmodell der Platine und Einlesen aus den KiCad-Dateien (ohne Qt).

Quellen, alle nur gelesen:
  * .kicad_pcb  – Bauteile, Lötflächen (Pads) mit Netz, Leiterbahnen, Vias,
                  Masseflächen, Umriss. Wird immer selbst gelesen (kein KiCad nötig).
  * Netzliste   – über `kicad-cli sch export netlist` (falls KiCad installiert),
                  zwischengespeichert als JSON. Liefert Pin-Namen und -Arten.
  * .kicad_sch  – Ersatz ohne kicad-cli: Pin-Namen aus den eingebetteten Symbolen.
  * jlcpcb/BOM_JLCPCB.csv – LCSC-Nummern.
  * tools/gen_sch.py      – (falls vorhanden) Funktionsblöcke und Kommentare zu Netzen.
"""
from __future__ import annotations
import csv
import hashlib
import json
import math
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import sexp
from .sexp import kind, kinder, wert, zahl

Punkt = tuple[float, float]


# --------------------------------------------------------------------------- Hilfen
_KICAD_ESC = {"slash": "/", "backslash": "\\", "lt": "<", "gt": ">", "colon": ":",
              "dblquote": '"', "quote": "'", "space": " ", "tab": "\t", "return": "\n",
              "brace": "{", "pipe": "|", "comma": ","}


def kicad_text(s: str) -> str:
    """Löst KiCad-Escapes wie {slash} auf."""
    if "{" not in s:
        return s
    return re.sub(r"\{(\w+)\}", lambda m: _KICAD_ESC.get(m.group(1), m.group(0)), s)


def lesbarer_pinname(name: str) -> str:
    """'~{RESET}' -> 'RESET (low)', '~' -> ''."""
    if not name or name == "~" or re.fullmatch(r"Pin_\d+", name):
        return ""
    name = kicad_text(name)
    name = re.sub(r"~\{([^}]*)\}", r"\1 (low)", name)
    return name


def ist_frei(netz: str) -> bool:
    """Netz eines nicht angeschlossenen Pins (KiCad: 'unconnected-(...)' oder leer)."""
    return not netz or netz.startswith("unconnected-") or netz.startswith("/unconnected-")


def natuerlich(s: str):
    """Sortierschlüssel: R2 < R10, Pin 2 < Pin 10."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.findall(r"\d+|\D+", str(s))]


PINTYP = {
    "input": "Eingang", "output": "Ausgang", "bidirectional": "Ein-/Ausgang",
    "tri_state": "Ausgang (abschaltbar)", "passive": "passiv", "free": "frei",
    "unspecified": "", "power_in": "Versorgung (Eingang)", "power_out": "Versorgung (Ausgang)",
    "open_collector": "Open Collector", "open_emitter": "Open Emitter", "no_connect": "nicht beschaltet",
}


def _drehe(x: float, y: float, winkel: float) -> Punkt:
    """KiCad-Drehung (Grad, gegen den Uhrzeigersinn bei y nach unten)."""
    if not winkel:
        return x, y
    a = math.radians(winkel)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def _bogen(p1: Punkt, pm: Punkt, p2: Punkt, n: int = 24) -> list[Punkt]:
    """Kreisbogen durch drei Punkte als Linienzug."""
    (ax, ay), (bx, by), (cx, cy) = p1, pm, p2
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return [p1, p2]
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d
    r = math.hypot(ax - ux, ay - uy)
    a1 = math.atan2(ay - uy, ax - ux)
    am = math.atan2(by - uy, bx - ux)
    a2 = math.atan2(cy - uy, cx - ux)

    def norm(w):
        while w < 0:
            w += 2 * math.pi
        return w
    # Richtung so wählen, dass der Mittelpunkt auf dem Bogen liegt
    gesamt = norm(a2 - a1)
    if norm(am - a1) > gesamt:
        gesamt = gesamt - 2 * math.pi
    return [(ux + r * math.cos(a1 + gesamt * i / n), uy + r * math.sin(a1 + gesamt * i / n)) for i in range(n + 1)]


def _kreis(mx: float, my: float, r: float, n: int = 32) -> list[Punkt]:
    return [(mx + r * math.cos(2 * math.pi * i / n), my + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


# --------------------------------------------------------------------------- Datenklassen
@dataclass
class Pad:
    ref: str
    nummer: str
    netz: str
    x: float
    y: float
    breite: float
    hoehe: float
    winkel: float          # absolute Drehung (Grad, KiCad-Sinn)
    form: str              # rect, roundrect, circle, oval, trapezoid, custom
    art: str               # smd, thru_hole, np_thru_hole, connect
    lagen: list[str]
    bohrung: float = 0.0
    rratio: float = 0.0
    name: str = ""         # Pin-Name aus dem Schaltplan (z. B. "D5")
    typ: str = ""          # Pin-Art (input, power_in, ...)

    @property
    def oben(self) -> bool:
        return any(l in ("F.Cu", "*.Cu") for l in self.lagen)

    @property
    def unten(self) -> bool:
        return any(l in ("B.Cu", "*.Cu") for l in self.lagen)

    @property
    def frei(self) -> bool:
        return ist_frei(self.netz)


@dataclass
class Grafik:
    lage: str
    punkte: list[Punkt]
    breite: float = 0.1
    geschlossen: bool = False
    gefuellt: bool = False


@dataclass
class Bauteil:
    ref: str
    wert: str
    footprint: str            # mit Bibliothek, falls bekannt ("Package_SO:SOIC-8...")
    x: float
    y: float
    winkel: float
    seite: str                # "oben" / "unten"
    art: str                  # "SMD", "THT" oder "" (z. B. Bohrloch)
    im_bom: bool = True
    pads: list[Pad] = field(default_factory=list)
    grafik: list[Grafik] = field(default_factory=list)
    rahmen: tuple[float, float, float, float] = (0, 0, 0, 0)   # x0, y0, x1, y1
    beschreibung: str = ""
    lib_id: str = ""
    lcsc: str = ""
    gruppe: str = ""          # Funktionsblock (aus gen_sch.py)
    felder: dict = field(default_factory=dict)

    @property
    def footprint_kurz(self) -> str:
        return self.footprint.split(":", 1)[-1]

    def pad(self, nummer: str) -> Pad | None:
        for p in self.pads:
            if p.nummer == nummer:
                return p
        return None

    def pins(self) -> list[Pad]:
        """Pads mit Nummer, sortiert, ohne doppelte (z. B. Wärmefläche aus mehreren Pads)."""
        gesehen, aus = set(), []
        for p in sorted(self.pads, key=lambda p: natuerlich(p.nummer)):
            if p.nummer and p.nummer not in gesehen:
                gesehen.add(p.nummer)
                aus.append(p)
        return aus


@dataclass
class Bahn:
    x1: float
    y1: float
    x2: float
    y2: float
    breite: float
    lage: str
    netz: str

    @property
    def laenge(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


@dataclass
class Via:
    x: float
    y: float
    durchmesser: float
    bohrung: float
    netz: str


@dataclass
class Flaeche:
    netz: str
    lage: str
    punkte: list[Punkt]


@dataclass
class Platine:
    ordner: Path
    pcb_datei: Path
    sch_datei: Path | None
    bauteile: dict[str, Bauteil]
    bahnen: list[Bahn]
    vias: list[Via]
    flaechen: list[Flaeche]
    umriss: list[list[Punkt]]
    netze: dict[str, list[tuple[str, str]]]            # aus der Platine
    pin_quelle: str = ""                               # "kicad-cli", "Schaltplan", ""
    sch_netze: dict[str, list[tuple[str, str]]] | None = None
    hinweise: list[str] = field(default_factory=list)
    netz_erklaerung: dict[str, str] = field(default_factory=dict)
    gruppen: dict[str, list[str]] = field(default_factory=dict)

    # ---- Abfragen ------------------------------------------------------------
    @property
    def grenzen(self) -> tuple[float, float, float, float]:
        pts = [p for linie in self.umriss for p in linie]
        if not pts:
            pts = [(b.rahmen[0], b.rahmen[1]) for b in self.bauteile.values()] + \
                  [(b.rahmen[2], b.rahmen[3]) for b in self.bauteile.values()]
        if not pts:
            return 0, 0, 100, 100
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def masse(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.grenzen
        return x1 - x0, y1 - y0

    def refs(self) -> list[str]:
        return sorted(self.bauteile, key=natuerlich)

    def pad(self, ref: str, pin: str) -> Pad | None:
        b = self.bauteile.get(ref)
        return b.pad(pin) if b else None

    def netz_von(self, ref: str, pin: str) -> str:
        p = self.pad(ref, pin)
        return p.netz if p else ""

    def pins(self, netz: str) -> list[tuple[str, str]]:
        return self.netze.get(netz, [])

    def verbunden_mit(self, ref: str, pin: str) -> list[tuple[str, str]]:
        netz = self.netz_von(ref, pin)
        if ist_frei(netz):
            return []
        return [rp for rp in self.pins(netz) if rp != (ref, pin)]

    def netznamen(self, freie: bool = False) -> list[str]:
        return sorted((n for n in self.netze if freie or not ist_frei(n)), key=natuerlich)

    def bahnlaenge(self, netz: str) -> float:
        return sum(b.laenge for b in self.bahnen if b.netz == netz)

    def pin_text(self, ref: str, pin: str) -> str:
        """'A1 Pin 8 (D5)'."""
        p = self.pad(ref, pin)
        name = lesbarer_pinname(p.name) if p else ""
        if name and name != pin:
            return f"{ref} Pin {pin} ({name})"
        return f"{ref} Pin {pin}"


# --------------------------------------------------------------------------- .kicad_pcb
def _grafik(knoten: list, trafo) -> Grafik | None:
    """fp_line / gr_line / fp_rect / ... -> Grafik in Platinenkoordinaten."""
    kopf = knoten[0]
    art = kopf.split("_", 1)[-1]
    lage = wert(knoten, "layer", "")
    st = kind(knoten, "stroke")
    breite = zahl(wert(st, "width") if st else wert(knoten, "width"), 0.1)
    fill = wert(knoten, "fill", "no")
    gefuellt = fill in ("yes", "solid")

    def p(name):
        k = kind(knoten, name)
        return (zahl(k[1]), zahl(k[2])) if k else (0.0, 0.0)
    if art == "line":
        pts = [p("start"), p("end")]
        g = False
    elif art == "rect":
        (x0, y0), (x1, y1) = p("start"), p("end")
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
        g = True
    elif art == "circle":
        (mx, my), (ex, ey) = p("center"), p("end")
        pts = _kreis(mx, my, math.hypot(ex - mx, ey - my))
        g = True
    elif art == "arc":
        if kind(knoten, "mid") is not None:
            pts = _bogen(p("start"), p("mid"), p("end"))
        else:
            pts = [p("start"), p("end")]
        g = False
    elif art == "poly":
        k = kind(knoten, "pts")
        pts = [(zahl(x[1]), zahl(x[2])) for x in kinder(k, "xy")] if k else []
        if pts:
            pts.append(pts[0])
        g = True
    else:
        return None
    return Grafik(lage, [trafo(x, y) for x, y in pts], breite, g, gefuellt)


def _netz_aus(knoten: list, nummern: dict[str, str]) -> str:
    k = kind(knoten, "net")
    if k is None:
        return ""
    if len(k) >= 3:                      # (net 19 "BTN1")
        return kicad_text(str(k[2]))
    if len(k) == 2:                      # (net 19) oder KiCad 10: (net "BTN1")
        v = str(k[1])
        if isinstance(k[1], sexp.Text):
            return kicad_text(v)
        return nummern.get(v, v)
    return ""


def lies_pcb(pfad: Path) -> dict:
    """Liest die Platinendatei. Ergebnis: dict mit bauteile, bahnen, vias, flaechen, umriss."""
    baum = sexp.parse(Path(pfad).read_text(encoding="utf-8"))
    nummern = {str(k[1]): kicad_text(str(k[2])) for k in kinder(baum, "net") if len(k) >= 3}
    bauteile: dict[str, Bauteil] = {}
    bahnen, vias, flaechen, umriss = [], [], [], []

    for fp in kinder(baum, "footprint"):
        name = str(fp[1]) if len(fp) > 1 else ""
        lage = wert(fp, "layer", "F.Cu")
        fx, fy, fw = sexp.xy(fp)
        props = {str(k[1]): str(k[2]) for k in kinder(fp, "property") if len(k) >= 3}
        ref = props.get("Reference", "")
        if not ref:   # KiCad 5: fp_text reference
            for t in kinder(fp, "fp_text"):
                if len(t) > 2 and t[1] == "reference":
                    ref = str(t[2])
        attr = kind(fp, "attr")
        attrs = [str(a) for a in attr[1:]] if attr else []
        art = "SMD" if "smd" in attrs else "THT" if "through_hole" in attrs else ""
        trafo = (lambda x, y, fx=fx, fy=fy, fw=fw: (lambda d: (fx + d[0], fy + d[1]))(_drehe(x, y, fw)))
        b = Bauteil(ref=ref, wert=props.get("Value", ""), footprint=name, x=fx, y=fy, winkel=fw,
                    seite="unten" if lage == "B.Cu" else "oben", art=art,
                    im_bom="exclude_from_bom" not in attrs,
                    felder={k: v for k, v in props.items() if k not in ("Reference", "Value", "Footprint") and v})
        b.beschreibung = props.get("Description", "")
        for k in fp[1:]:
            if isinstance(k, list) and k and k[0] in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly"):
                g = _grafik(k, trafo)
                if g:
                    b.grafik.append(g)
        for pk in kinder(fp, "pad"):
            nummer = str(pk[1]) if len(pk) > 1 else ""
            part = str(pk[2]) if len(pk) > 2 else ""
            form = str(pk[3]) if len(pk) > 3 else "rect"
            px, py, pw = sexp.xy(pk)
            dx, dy = _drehe(px, py, fw)
            gr = kind(pk, "size")
            lg = kind(pk, "layers")
            dr = kind(pk, "drill")
            bohr = 0.0
            if dr is not None:
                zahlen = [zahl(x) for x in dr[1:] if not isinstance(x, list) and x != "oval"]
                bohr = zahlen[0] if zahlen else 0.0
            pad = Pad(ref=ref, nummer=nummer, netz=_netz_aus(pk, nummern),
                      x=fx + dx, y=fy + dy,
                      breite=zahl(gr[1]) if gr else 1, hoehe=zahl(gr[2]) if gr and len(gr) > 2 else 1,
                      winkel=pw, form=form, art=part, lagen=[str(x) for x in lg[1:]] if lg else [],
                      bohrung=bohr, rratio=zahl(wert(pk, "roundrect_rratio"), 0.25))
            pf = wert(pk, "pinfunction")
            if pf:
                pad.name = str(pf)
            pt = wert(pk, "pintype")
            if pt:
                pad.typ = str(pt)
            b.pads.append(pad)
        # Rahmen: Bestückungsgrenze (Courtyard), sonst alles
        hof = [p for g in b.grafik if g.lage.endswith("CrtYd") for p in g.punkte]
        if not hof:
            hof = [p for g in b.grafik if g.lage.endswith(("Fab", "SilkS")) for p in g.punkte]
            for pad in b.pads:
                r = max(pad.breite, pad.hoehe) / 2
                hof += [(pad.x - r, pad.y - r), (pad.x + r, pad.y + r)]
        if hof:
            xs, ys = [p[0] for p in hof], [p[1] for p in hof]
            b.rahmen = (min(xs), min(ys), max(xs), max(ys))
        else:
            b.rahmen = (fx - 1, fy - 1, fx + 1, fy + 1)
        if ref:
            bauteile[ref] = b

    for k in baum[1:]:
        if not isinstance(k, list) or not k:
            continue
        kopf = k[0]
        if kopf == "segment":
            s, e = kind(k, "start"), kind(k, "end")
            bahnen.append(Bahn(zahl(s[1]), zahl(s[2]), zahl(e[1]), zahl(e[2]),
                               zahl(wert(k, "width"), 0.25), str(wert(k, "layer", "")), _netz_aus(k, nummern)))
        elif kopf == "arc":
            s, m, e = kind(k, "start"), kind(k, "mid"), kind(k, "end")
            pts = _bogen((zahl(s[1]), zahl(s[2])), (zahl(m[1]), zahl(m[2])), (zahl(e[1]), zahl(e[2])), 12)
            n = _netz_aus(k, nummern)
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                bahnen.append(Bahn(x1, y1, x2, y2, zahl(wert(k, "width"), 0.25), str(wert(k, "layer", "")), n))
        elif kopf == "via":
            x, y, _ = sexp.xy(k)
            vias.append(Via(x, y, zahl(wert(k, "size"), 0.8), zahl(wert(k, "drill"), 0.4), _netz_aus(k, nummern)))
        elif kopf == "zone":
            n = wert(k, "net_name")
            n = kicad_text(str(n)) if n is not None else _netz_aus(k, nummern)
            for fpoly in kinder(k, "filled_polygon"):
                pts = kind(fpoly, "pts")
                if pts:
                    flaechen.append(Flaeche(n, str(wert(fpoly, "layer", "")),
                                            [(zahl(x[1]), zahl(x[2])) for x in kinder(pts, "xy")]))
        elif kopf in ("gr_line", "gr_rect", "gr_circle", "gr_arc", "gr_poly") and wert(k, "layer") == "Edge.Cuts":
            g = _grafik(k, lambda x, y: (x, y))
            if g:
                umriss.append(g.punkte)
    return dict(bauteile=bauteile, bahnen=bahnen, vias=vias, flaechen=flaechen, umriss=umriss)


# --------------------------------------------------------------------------- Schaltplan (Ersatz)
def lies_schaltplan(pfad: Path) -> dict:
    """Bauteil-Infos und Pin-Namen direkt aus der .kicad_sch (ohne KiCad).

    Ergebnis wie `lies_netzliste_xml`, aber ohne "netze".
    """
    baum = sexp.parse(Path(pfad).read_text(encoding="utf-8"))
    libs: dict[str, list] = {}
    ls = kind(baum, "lib_symbols")
    if ls is not None:
        for s in kinder(ls, "symbol"):
            libs[str(s[1])] = s

    def pins_von(lib_id: str, tiefe=0) -> dict[str, list[str]]:
        s = libs.get(lib_id)
        if s is None or tiefe > 5:
            return {}
        aus: dict[str, list[str]] = {}
        ext = wert(s, "extends")
        if ext:
            bib = lib_id.split(":", 1)[0] + ":" if ":" in lib_id else ""
            aus.update(pins_von(bib + str(ext), tiefe + 1))

        def suche(k):
            for x in k[1:]:
                if isinstance(x, list) and x:
                    if x[0] == "pin":
                        num = wert(x, "number", "")
                        aus[str(num)] = [str(wert(x, "name", "")), str(x[1]) if len(x) > 1 else ""]
                    elif x[0] == "symbol":
                        suche(x)
        suche(s)
        return aus

    def lib_prop(lib_id, name):
        s = libs.get(lib_id)
        if s is None:
            return ""
        for p in kinder(s, "property"):
            if len(p) > 2 and p[1] == name:
                return str(p[2])
        return ""

    bauteile: dict[str, dict] = {}
    for s in kinder(baum, "symbol"):
        lib_id = str(wert(s, "lib_id", ""))
        props = {str(p[1]): str(p[2]) for p in kinder(s, "property") if len(p) > 2}
        ref = props.get("Reference", "")
        # KiCad 7+: Referenz kann in (instances ...) stehen
        inst = kind(s, "instances")
        if inst is not None:
            for proj in kinder(inst, "project"):
                for pfadk in kinder(proj, "path"):
                    r = wert(pfadk, "reference")
                    if r:
                        ref = str(r)
        if not ref or ref.startswith("#") or wert(s, "on_board", "yes") == "no":
            continue
        e = bauteile.setdefault(ref, {"wert": "", "footprint": "", "lib_id": lib_id,
                                      "beschreibung": "", "felder": {}, "pins": {}})
        e["wert"] = props.get("Value", e["wert"])
        e["footprint"] = props.get("Footprint", e["footprint"])
        e["beschreibung"] = props.get("Description") or lib_prop(lib_id, "Description") or e["beschreibung"]
        for k, v in props.items():
            if k not in ("Reference", "Value", "Footprint", "Datasheet", "Description") and v and not k.startswith("ki_"):
                e["felder"][k] = v
        e["pins"].update(pins_von(lib_id))
    return {"bauteile": bauteile}


# --------------------------------------------------------------------------- Netzliste (kicad-cli)
def lies_netzliste_xml(pfad: Path) -> dict:
    """Liest eine KiCad-XML-Netzliste (kicadxml)."""
    wurzel = ET.parse(pfad).getroot()
    libpins: dict[tuple[str, str], dict[str, list[str]]] = {}
    libbeschr: dict[tuple[str, str], str] = {}
    for lp in wurzel.iter("libpart"):
        schl = (lp.get("lib", ""), lp.get("part", ""))
        d = lp.find("description")
        libbeschr[schl] = d.text if d is not None and d.text else ""
        libpins[schl] = {p.get("num", ""): [p.get("name", ""), p.get("type", "")] for p in lp.iter("pin")}
    bauteile: dict[str, dict] = {}
    for c in wurzel.iter("comp"):
        ref = c.get("ref", "")
        ls = c.find("libsource")
        schl = (ls.get("lib", ""), ls.get("part", "")) if ls is not None else ("", "")
        felder = {}
        fs = c.find("fields")
        if fs is not None:
            for f in fs.iter("field"):
                n = f.get("name", "")
                if n not in ("Footprint", "Datasheet", "Description") and f.text:
                    felder[n] = f.text
        beschr = (ls.get("description", "") if ls is not None else "") or libbeschr.get(schl, "")
        bauteile[ref] = {"wert": c.findtext("value", ""), "footprint": c.findtext("footprint", ""),
                         "lib_id": ":".join(schl).strip(":"), "beschreibung": beschr,
                         "felder": felder, "pins": dict(libpins.get(schl, {}))}
    netze: dict[str, list[list[str]]] = {}
    for n in wurzel.iter("net"):
        name = n.get("name", "")
        if name.startswith("/"):
            name = name[1:]
        knoten = []
        for k in n.iter("node"):
            ref, pin = k.get("ref", ""), k.get("pin", "")
            fn, typ = k.get("pinfunction", ""), k.get("pintype", "")
            knoten.append([ref, pin, fn, typ])
            if ref in bauteile:
                alt = bauteile[ref]["pins"].get(pin, ["", ""])
                bauteile[ref]["pins"][pin] = [fn or alt[0], (typ or alt[1]).split("+")[0]]
        netze[name] = knoten
    return {"bauteile": bauteile, "netze": netze}


def cache_ordner_standard() -> Path:
    from .. import config
    p = config.daten_ordner() / "platine-cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def netzliste_kicad(sch: Path, kicad_cli: str, cache: Path) -> dict:
    """Netzliste per kicad-cli, zwischengespeichert (gebunden an Änderungszeit/Größe der .kicad_sch)."""
    sch = Path(sch).resolve()
    st = sch.stat()
    marke = {"datei": str(sch), "mtime_ns": st.st_mtime_ns, "groesse": st.st_size, "format": 1}
    cache.mkdir(parents=True, exist_ok=True)
    cdatei = cache / (hashlib.sha1(str(sch).encode()).hexdigest()[:16] + "-netzliste.json")
    try:
        roh = json.loads(cdatei.read_text(encoding="utf-8"))
        if roh.get("marke") == marke:
            return roh["daten"]
    except (OSError, ValueError, KeyError):
        pass
    with tempfile.TemporaryDirectory() as td:
        ziel = Path(td) / "netz.xml"
        r = subprocess.run([kicad_cli, "sch", "export", "netlist", "--format", "kicadxml",
                            "-o", str(ziel), str(sch)], capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not ziel.exists():
            raise RuntimeError((r.stderr or r.stdout or "kicad-cli: unbekannter Fehler").strip())
        daten = lies_netzliste_xml(ziel)
    tmp = cdatei.with_suffix(".tmp")
    tmp.write_text(json.dumps({"marke": marke, "daten": daten}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cdatei)
    return daten


# --------------------------------------------------------------------------- Zusatzinfos
_REF = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")


def _code_und_kommentar(z: str) -> tuple[str, str]:
    """Trennt einen Python-Zeilenkommentar ab (achtet auf '#' in Zeichenketten)."""
    q = ""
    for i, ch in enumerate(z):
        if q:
            if ch == q:
                q = ""
        elif ch in "'\"":
            q = ch
        elif ch == "#":
            return z[:i], z[i + 1:].strip()
    return z, ""


def lies_gen_sch(pfad: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Funktionsblöcke (Kommentar '# --- Name ---' vor add(...)) und Kommentare zu Netzen.

    Rein heuristisch; fehlt die Datei oder passt das Format nicht, kommt einfach weniger heraus.
    """
    gruppen: dict[str, list[str]] = {}
    erkl: dict[str, str] = {}
    try:
        zeilen = Path(pfad).read_text(encoding="utf-8").splitlines()
    except OSError:
        return gruppen, erkl
    abschnitt = "bauteile"
    gruppe = ""
    kopf_text: list[str] = []     # Abschnitt ("# --- ... ---" und Folgezeilen)
    notiz: list[str] = []         # einfacher Kommentar, gilt für die nächste Anweisung
    block: list[str] | None = None
    notiz_aktiv = notiz_benutzt = False
    for z in zeilen:
        s = z.strip()
        if s.startswith("#") and "Netzliste" in s and "---" in s:
            abschnitt = "netze"; continue
        if s.startswith("# -*-"):
            continue
        if s.startswith("#"):
            text = s.lstrip("#").strip()
            kopf = re.match(r"^-{2,}\s*(.*?)\s*(-{2,})?$", text)
            if abschnitt == "bauteile":
                if kopf and kopf.group(1) and kopf.group(2) and "Bauteile" not in kopf.group(1):
                    gruppe = kopf.group(1)
                continue
            if kopf:
                kopf_text = []; block = kopf_text; notiz = []
                text = kopf.group(1)
            elif block is None:
                notiz = []; block = notiz
            text = re.sub(r"\s*-{2,}\s*$", "", text)
            if text:
                block.append(text)
            continue
        if block is notiz and notiz:
            notiz_aktiv = True; notiz_benutzt = False
        block = None
        if abschnitt == "bauteile":
            if gruppe and s and not s.startswith(("def ", "TITLES", "C = [", "return")):
                for r in re.findall(r"'([^']*)'", z):
                    if _REF.match(r):
                        gruppen.setdefault(gruppe, [])
                        if r not in gruppen[gruppe]:
                            gruppen[gruppe].append(r)
            if s.startswith("TITLES"):
                gruppe = ""
            continue
        if not s:
            notiz_aktiv = False; notiz = []
            continue
        fortsetzung = s.startswith(("'", '"'))
        if not fortsetzung and notiz_aktiv and notiz_benutzt:
            notiz_aktiv = False; notiz = []
        code, inline = _code_und_kommentar(z)
        namen = re.findall(r"net\(\s*'([^']+)'", code)
        for name in namen:
            teile = [" ".join(kopf_text)] if kopf_text else []
            if notiz_aktiv and notiz:
                teile.append(" ".join(notiz))
            if inline:
                teile.append(inline)
            if teile:
                erkl[name] = " – ".join(t for t in teile if t)
        notiz_benutzt = notiz_benutzt or bool(namen)
    return gruppen, erkl


def lies_lcsc(pfad: Path) -> dict[str, str]:
    """Ref -> LCSC-Nummer aus einer JLCPCB-Stückliste."""
    aus: dict[str, str] = {}
    try:
        with open(pfad, newline="", encoding="utf-8-sig") as f:
            for z in csv.DictReader(f):
                lcsc = (z.get("LCSC Part #") or z.get("LCSC") or z.get("JLCPCB Part #") or "").strip()
                for r in re.split(r"[,\s]+", z.get("Designator", "")):
                    if r and lcsc:
                        aus[r] = lcsc
    except OSError:
        pass
    return aus


# --------------------------------------------------------------------------- Gesamt
def finde_dateien(ordner: Path) -> tuple[Path | None, Path | None]:
    ordner = Path(ordner)
    pcb = sorted(ordner.glob("*.kicad_pcb"))
    sch = sorted(ordner.glob("*.kicad_sch"))
    p = pcb[0] if pcb else None
    s = None
    if p is not None and (ordner / (p.stem + ".kicad_sch")).exists():
        s = ordner / (p.stem + ".kicad_sch")
    elif sch:
        s = sch[0]
    return p, s


def laden(ordner: Path, cache: Path | None = None, kicad_cli: str | None | bool = None) -> Platine:
    """Liest alles ein. kicad_cli: None = automatisch suchen, False = nicht benutzen, str = Pfad."""
    ordner = Path(ordner).expanduser()
    pcb, sch = finde_dateien(ordner)
    if pcb is None:
        raise FileNotFoundError(f"Im Ordner {ordner} liegt keine .kicad_pcb-Datei.")
    roh = lies_pcb(pcb)
    hinweise: list[str] = []
    info: dict = {}
    quelle = ""
    sch_netze = None
    if kicad_cli is None:
        from ..werkzeuge import finden
        kicad_cli = finden("kicad-cli")
    if sch is not None and kicad_cli:
        try:
            info = netzliste_kicad(sch, str(kicad_cli), cache or cache_ordner_standard())
            quelle = "kicad-cli"
            sch_netze = {n: [(k[0], k[1]) for k in v] for n, v in info.get("netze", {}).items()}
        except Exception as e:  # noqa: BLE001 – Ersatzweg unten
            hinweise.append(f"Netzliste über kicad-cli fehlgeschlagen ({e}); lese den Schaltplan selbst.")
    if not quelle and sch is not None:
        try:
            info = lies_schaltplan(sch)
            quelle = "Schaltplan"
        except Exception as e:  # noqa: BLE001
            hinweise.append(f"Schaltplan nicht lesbar ({e}); nur Pad-Nummern verfügbar.")
    lcsc = lies_lcsc(ordner / "jlcpcb" / "BOM_JLCPCB.csv")
    gruppen, erkl = lies_gen_sch(ordner / "tools" / "gen_sch.py")
    gruppen = {g: [r for r in refs if r in roh["bauteile"]] for g, refs in gruppen.items()}
    gruppen = {g: refs for g, refs in gruppen.items() if refs}

    bauteile: dict[str, Bauteil] = roh["bauteile"]
    sb = info.get("bauteile", {})
    for ref, b in bauteile.items():
        s = sb.get(ref)
        if s:
            b.wert = s.get("wert") or b.wert
            if s.get("footprint"):
                b.footprint = s["footprint"]
            b.lib_id = s.get("lib_id", "")
            b.beschreibung = s.get("beschreibung") or b.beschreibung
            for k, v in s.get("felder", {}).items():
                b.felder.setdefault(k, v)
            pins = s.get("pins", {})
            for p in b.pads:
                if p.nummer in pins:
                    n, t = pins[p.nummer]
                    p.name = p.name or n
                    p.typ = p.typ or t
        b.lcsc = lcsc.get(ref) or b.felder.get("LCSC") or b.felder.get("LCSC Part #", "")
        for g, refs in gruppen.items():
            if ref in refs:
                b.gruppe = g
                break
    if sb:
        fehlt = sorted(set(sb) - set(bauteile), key=natuerlich)
        if fehlt:
            hinweise.append("Im Schaltplan, aber nicht auf der Platine: " + ", ".join(fehlt))
        extra = sorted(r for r in bauteile if r not in sb)
        if extra:
            hinweise.append("Auf der Platine, aber nicht im Schaltplan: " + ", ".join(extra))

    netze: dict[str, list[tuple[str, str]]] = {}
    for ref in sorted(bauteile, key=natuerlich):
        for p in bauteile[ref].pins():
            if p.netz:
                netze.setdefault(p.netz, []).append((ref, p.nummer))
    for n in netze:
        netze[n].sort(key=lambda rp: (natuerlich(rp[0]), natuerlich(rp[1])))

    for name in [n for n in erkl if "%" in n]:
        rx = re.compile("^" + re.sub(r"%0?\d*[ds]", "(.+)", re.escape(name).replace("\\%", "%")) + "$")
        text = erkl.pop(name)
        for n in netze:
            if rx.match(n):
                erkl.setdefault(n, text)

    pl = Platine(ordner=ordner, pcb_datei=pcb, sch_datei=sch, bauteile=bauteile,
                 bahnen=roh["bahnen"], vias=roh["vias"], flaechen=roh["flaechen"], umriss=roh["umriss"],
                 netze=netze, pin_quelle=quelle, sch_netze=sch_netze, hinweise=hinweise,
                 netz_erklaerung=erkl, gruppen=gruppen)
    if sch_netze is not None:
        abw = vergleiche_netze(pl)
        if abw:
            hinweise.append(f"Platine und Schaltplan weichen an {len(abw)} Pins voneinander ab "
                            "(Platine nicht aktualisiert?). Beispiel: " + abw[0])
    return pl


def vergleiche_netze(pl: Platine) -> list[str]:
    """Pins, deren Verbindungen in Schaltplan (kicad-cli) und Platine verschieden sind."""
    if not pl.sch_netze:
        return []
    sch_von: dict[tuple[str, str], str] = {}
    for n, knoten in pl.sch_netze.items():
        for rp in knoten:
            sch_von[rp] = n
    abw = []
    for n, knoten in pl.sch_netze.items():
        if ist_frei(n):
            continue
        soll = set(knoten)
        for rp in knoten:
            if rp[0] not in pl.bauteile:
                continue
            pn = pl.netz_von(*rp)
            ist = set(x for x in pl.pins(pn) if x[0] in pl.bauteile) if pn and not ist_frei(pn) else {rp}
            soll_hier = set(x for x in soll if x[0] in pl.bauteile)
            if ist != soll_hier:
                abw.append(f"{rp[0]} Pin {rp[1]}: Schaltplan {n}, Platine {pn or '—'}")
    return abw
