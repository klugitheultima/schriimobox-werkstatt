"""'Wie funktioniert das?': anschauliche Erklärseite zur Platine (ohne Qt).

Die erklärenden Texte zu den Funktionsblöcken stehen allgemein in
daten/platine-erklaerung/bloecke.json. Welche Bauteile zu welchem Block
gehören, wird aus den Projektdaten abgeleitet:

  1. Kernbauteile über ihren Wert (TP4056, DFPlayer, RC522 …),
  2. Abschnitte aus tools/gen_sch.py (Platine.gruppen) über Stichwörter,
  3. Rest über die Netzliste: Nachbarn an kleinen Netzen (nicht GND/Versorgung).

Erkennt die Zuordnung die Grundbausteine (Nano und MP3-Player) nicht, zeigt
die Seite die README des Projekts schön gestaltet (Rückfall).
"""
from __future__ import annotations
import html
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from . import doku
from .modell import Platine, ist_frei, lesbarer_pinname, natuerlich

e = html.escape


# --------------------------------------------------------------------------- Vorlage
@dataclass
class Block:
    id: str
    titel: str
    bereich: str
    symbol: str
    kurz: str
    was: str
    wichtig: str = ""
    werte: list[str] = field(default_factory=list)
    gruppen: list[str] = field(default_factory=list)
    readme: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)


def _daten(*teile: str) -> Path:
    return Path(str(resources.files("schriimobox_werkstatt").joinpath("daten", *teile)))


def vorlage() -> dict:
    return json.loads(_daten("platine-erklaerung", "bloecke.json").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- Netz-Hilfen
_VERSORGUNG = re.compile(r"^(GND\w*|AGND|V_?EXT|VSYS(_SW)?|VBAT|VCC|VIN|VDD|BAT_?N|VBUS)$", re.I)


def ist_versorgung(pl: Platine, netz: str) -> bool:
    """Masse, Versorgungsschienen und sehr große Netze verbinden 'alles mit allem'."""
    return (not netz or ist_frei(netz) or netz.startswith("+") or bool(_VERSORGUNG.match(netz))
            or len(pl.pins(netz)) > 6)


def _nachbarn(pl: Platine, ref: str) -> set[str]:
    aus: set[str] = set()
    b = pl.bauteile.get(ref)
    if not b:
        return aus
    for p in b.pins():
        if ist_versorgung(pl, p.netz):
            continue
        aus |= {r for r, _ in pl.pins(p.netz) if r != ref}
    return aus


def _abstand(pl: Platine, start: set[str], ziel: str, tiefe: int = 3) -> int | None:
    """Kleinste Zahl von Schritten über kleine Netze von 'start' nach 'ziel'."""
    rand, gesehen = set(start), set(start)
    for d in range(tiefe + 1):
        if ziel in rand:
            return d
        neu = set()
        for r in rand:
            neu |= _nachbarn(pl, r) - gesehen
        gesehen |= neu
        rand = neu
        if not rand:
            break
    return None


def _passt(muster: list[str], text: str) -> bool:
    return any(re.search(m, text, re.I) for m in muster)


def _mechanik(pl: Platine, ref: str) -> bool:
    b = pl.bauteile[ref]
    return ref.startswith(("H", "MH", "FID")) or not b.pins()


# --------------------------------------------------------------------------- Zuordnung
def bloecke(pl: Platine) -> list[Block]:
    """Alle Blöcke der Vorlage, mit den Bauteilen dieser Platine gefüllt."""
    v = vorlage()
    liste = [Block(**{k: b.get(k, "" if k in ("wichtig",) else []) if k in ("wichtig", "werte", "gruppen", "readme")
                      else b[k] for k in ("id", "titel", "bereich", "symbol", "kurz", "was", "wichtig",
                                          "werte", "gruppen", "readme")}) for b in v["bloecke"]]
    nach_id = {b.id: b for b in liste}
    vorrang = [nach_id[i] for i in v.get("vorrang", []) if i in nach_id] + \
              [b for b in liste if b.id not in v.get("vorrang", [])]
    zu: dict[str, str] = {}
    kern: dict[str, set[str]] = {b.id: set() for b in liste}

    # 1. Kernbauteile über den Wert
    for ref in pl.refs():
        if _mechanik(pl, ref):
            continue
        wert = pl.bauteile[ref].wert or ""
        for b in vorrang:
            if b.werte and _passt(b.werte, wert):
                zu[ref] = b.id
                kern[b.id].add(ref)
                break

    # 2. Abschnitte aus gen_sch.py
    for gname, refs in pl.gruppen.items():
        treffer = [b for b in vorrang if b.gruppen and _passt(b.gruppen, gname)]
        if not treffer:
            continue
        for ref in refs:
            if ref in zu or ref not in pl.bauteile or _mechanik(pl, ref):
                continue
            if len(treffer) == 1:
                zu[ref] = treffer[0].id
                continue
            # Abschnitt gehört zu mehreren Blöcken: zum Block mit dem nächsten Kernbauteil
            best, best_d = None, None
            for b in treffer:
                if not kern[b.id]:
                    continue
                d = _abstand(pl, kern[b.id], ref, tiefe=2)
                if d is not None and (best_d is None or d < best_d):
                    best, best_d = b, d
            if best is None:
                ohne_kern = [b for b in treffer if not kern[b.id]]
                best = ohne_kern[0] if ohne_kern else treffer[0]
            zu[ref] = best.id

    # 3. Übrige Bauteile über die Netzliste an den nächsten Block hängen
    offen = [r for r in pl.refs() if r not in zu and not _mechanik(pl, r)]
    for _runde in range(3):
        weiter = []
        for ref in offen:
            stimmen: dict[str, int] = {}
            for n in _nachbarn(pl, ref):
                if n in zu:
                    stimmen[zu[n]] = stimmen.get(zu[n], 0) + 1
            if stimmen:
                zu[ref] = max(stimmen, key=lambda k: (stimmen[k], -vorrang.index(nach_id[k])))
            else:
                weiter.append(ref)
        if len(weiter) == len(offen):
            break
        offen = weiter

    for ref, bid in zu.items():
        nach_id[bid].refs.append(ref)
    for b in liste:
        b.refs.sort(key=natuerlich)
    return liste


def erkannt(liste: list[Block]) -> bool:
    """Passt die Vorlage zu dieser Platine? (Nano und MP3-Player gefunden.)"""
    d = {b.id: b for b in liste}
    return bool(d.get("nano") and d["nano"].refs and d.get("dfplayer") and d["dfplayer"].refs)


def nano_pins(pl: Platine, liste: list[Block]) -> dict[str, list[tuple[str, str]]]:
    """Block -> [(Pin-Name am Nano, Netz)], z. B. 'erkennung' -> [('D8', 'HP_ERK')]."""
    d = {b.id: b for b in liste}
    nano = d.get("nano")
    if not nano or not nano.refs:
        return {}
    haupt = max(nano.refs, key=lambda r: len(pl.bauteile[r].pins()))
    zu = {r: b.id for b in liste for r in b.refs}
    aus: dict[str, list[tuple[str, str]]] = {}
    for p in pl.bauteile[haupt].pins():
        if ist_versorgung(pl, p.netz) and not (p.netz and len(pl.pins(p.netz)) <= 6 and not p.netz.startswith("+")
                                                 and not _VERSORGUNG.match(p.netz) and not ist_frei(p.netz)):
            continue
        name = lesbarer_pinname(p.name) or p.nummer
        ziele = {zu.get(r) for r, _ in pl.pins(p.netz) if r != haupt} - {None}
        if not ziele:
            ziele = {"nano"}
        for z in ziele:
            aus.setdefault(z, []).append((name, p.netz))
    return aus


# --------------------------------------------------------------------------- README
def readme_text(pl: Platine) -> str:
    try:
        return (pl.ordner / "README.md").read_text(encoding="utf-8")
    except OSError:
        return ""


def abschnitte(md: str) -> list[dict]:
    """'## '-Abschnitte der README: titel, anker, md (ohne Überschrift). Vorspann als titel ''."""
    teile: list[dict] = []
    aktuell = {"titel": "", "anker": "vorspann", "md": []}
    im_code = False
    for z in md.splitlines():
        if z.lstrip().startswith("```"):
            im_code = not im_code
        if not im_code and re.match(r"^##\s+\S", z) and not z.startswith("###"):
            teile.append(aktuell)
            t = z[2:].strip()
            aktuell = {"titel": t, "anker": "r-" + _anker(t), "md": []}
            continue
        aktuell["md"].append(z)
    teile.append(aktuell)
    for t in teile:
        t["md"] = "\n".join(t["md"]).strip().strip("-").strip()
    return [t for t in teile if t["md"] or t["titel"]]


def _anker(t: str) -> str:
    t = t.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def anschluss_tabelle(md: str) -> dict[str, dict]:
    """Aus der README-Tabelle 'Leiste | Pole | Belegung | Wofür': Ref -> {belegung: {pin: text}, wofuer}."""
    aus: dict[str, dict] = {}
    for z in md.splitlines():
        if not z.strip().startswith("|"):
            continue
        zellen = [c.strip() for c in z.strip().strip("|").split("|")]
        if len(zellen) < 3:
            continue
        m = re.fullmatch(r"\**([A-Z]{1,3}\d{1,3})\**", zellen[0])
        if not m:
            continue
        ref = m.group(1)
        belegung_txt = zellen[2] if len(zellen) >= 4 else zellen[1]
        wofuer = zellen[3] if len(zellen) >= 4 else ""
        bel: dict[str, str] = {}
        for pm in re.finditer(r"(\d+)\s*=\s*(.+?)(?=,\s*\d+\s*=|$)", belegung_txt):
            bel[pm.group(1)] = pm.group(2).strip()
        if not bel and "," in belegung_txt:
            for i, t in enumerate(belegung_txt.split(","), 1):
                bel[str(i)] = t.strip()
        aus[ref] = {"belegung": bel, "wofuer": wofuer}
    return aus


# --------------------------------------------------------------------------- Mini-Markdown
_ACHTUNG = re.compile(r"^\**\s*(Achtung|Vorsicht|Wichtig|Polung|Grenze|Warnung)", re.I)


def _inline(t: str) -> str:
    """Inline-Markdown: `code`, **fett**, *kursiv*, [text](ziel)."""
    teile = re.split(r"(`[^`]*`)", t)
    aus = []
    for i, s in enumerate(teile):
        if i % 2:
            aus.append(f"<code>{e(s[1:-1])}</code>")
            continue
        s = e(s, quote=False)
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", s)
        aus.append(s)
    return "".join(aus)


def md_html(md: str) -> str:
    """Kleiner Markdown-Umsetzer für READMEs (Überschriften, Listen, Tabellen, Code, Hinweise)."""
    zeilen = md.splitlines()
    aus: list[str] = []
    i = 0

    def absatz(text: str) -> str:
        roh = text.strip()
        h = _inline(roh)
        if _ACHTUNG.match(roh):
            return f'<div class="achtung"><p>{h}</p></div>'
        return f"<p>{h}</p>"

    while i < len(zeilen):
        z = zeilen[i]
        s = z.strip()
        if not s:
            i += 1
            continue
        if s.startswith("```"):
            j = i + 1
            code = []
            while j < len(zeilen) and not zeilen[j].strip().startswith("```"):
                code.append(zeilen[j]); j += 1
            aus.append(f"<pre><code>{e(chr(10).join(code))}</code></pre>")
            i = j + 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            ebene = min(len(m.group(1)) + 1, 4)
            aus.append(f"<h{ebene} id='r-{_anker(m.group(2))}'>{_inline(m.group(2))}</h{ebene}>")
            i += 1
            continue
        if re.fullmatch(r"-{3,}|\*{3,}", s):
            i += 1
            continue
        if s.startswith("|"):
            rows = []
            while i < len(zeilen) and zeilen[i].strip().startswith("|"):
                rows.append([c.strip() for c in zeilen[i].strip().strip("|").split("|")])
                i += 1
            kopf = rows[0]
            rest = [r for r in rows[1:] if not all(re.fullmatch(r":?-{2,}:?", c or "--") for c in r)]
            t = ["<table>"]
            if any(kopf):
                t.append("<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in kopf) + "</tr>")
            for r in rest:
                t.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
            t.append("</table>")
            aus.append("".join(t))
            continue
        lm = re.match(r"^(\s*)([-*+]|\d+\.)\s+(.*)$", z)
        if lm:
            geordnet = lm.group(2)[0].isdigit()
            start = lm.group(2)[:-1] if geordnet else ""
            punkte: list[list[str]] = []
            einzug = len(lm.group(1))
            while i < len(zeilen):
                zz = zeilen[i]
                m2 = re.match(r"^(\s*)([-*+]|\d+\.)\s+(.*)$", zz)
                if m2 and len(m2.group(1)) <= einzug:
                    punkte.append([m2.group(3)])
                elif m2 and punkte:            # Unterpunkt
                    punkte[-1].append("\u0000" + m2.group(3))
                elif zz.strip() and zz.startswith((" ", "\t")) and punkte:
                    punkte[-1][-1] += " " + zz.strip()
                else:
                    break
                i += 1
            tag = "ol" if geordnet else "ul"
            attr = f' start="{start}"' if geordnet and start not in ("", "1") else ""
            li = []
            for p in punkte:
                haupt = _inline(p[0])
                unter = [x[1:] for x in p[1:] if x.startswith("\u0000")]
                if unter:
                    haupt += "<ul>" + "".join(f"<li>{_inline(u)}</li>" for u in unter) + "</ul>"
                li.append(f"<li>{haupt}</li>")
            aus.append(f"<{tag}{attr}>{''.join(li)}</{tag}>")
            continue
        # Absatz: bis zur Leerzeile oder zum nächsten Block
        text = [s]
        i += 1
        while i < len(zeilen):
            n = zeilen[i].strip()
            if not n or n.startswith(("```", "|", "#")) or re.match(r"^([-*+]|\d+\.)\s+", n):
                break
            text.append(n)
            i += 1
        aus.append(absatz(" ".join(text)))
    return "\n".join(aus)


# --------------------------------------------------------------------------- Symbole
SYMBOLE = {
    "stecker": "<path d='M9 2v5M15 2v5'/><path d='M6 7h12v4a6 6 0 0 1-12 0z'/><path d='M12 17v5'/>",
    "akku": "<rect x='3' y='7' width='16' height='10' rx='2'/><path d='M21 11v2'/><path d='M7 10v4M10 10v4M13 10v4'/>",
    "weiche": "<path d='M4 6h5l6 12h5'/><path d='M4 18h5l2-4'/><path d='M15 6h5'/><circle cx='20' cy='6' r='1' fill='currentColor'/><circle cx='20' cy='18' r='1' fill='currentColor'/>",
    "power": "<path d='M12 3v8'/><path d='M6.3 7.3a8 8 0 1 0 11.4 0'/>",
    "blitz": "<path d='M13 2L5 13h6l-1 9 8-11h-6z'/>",
    "chip": "<rect x='6' y='6' width='12' height='12' rx='2'/><path d='M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4'/>",
    "karte": "<rect x='3' y='5' width='12' height='15' rx='2'/><path d='M6 16h6'/><path d='M18 9a4.5 4.5 0 0 1 0 6'/><path d='M20.5 7a8 8 0 0 1 0 10'/>",
    "note": "<path d='M9 18V5l11-2v13'/><circle cx='6' cy='18' r='3'/><circle cx='17' cy='16' r='3'/>",
    "tasten": "<circle cx='6' cy='12' r='3'/><circle cx='12' cy='12' r='3'/><circle cx='18' cy='12' r='3'/><path d='M4 19h16'/>",
    "kopfhoerer": "<path d='M4 15v-3a8 8 0 0 1 16 0v3'/><rect x='3' y='14' width='4' height='7' rx='1.5'/><rect x='17' y='14' width='4' height='7' rx='1.5'/>",
    "lupe": "<circle cx='10' cy='10' r='6'/><path d='M15 15l6 6'/>",
    "lautsprecher": "<path d='M4 9h4l5-4v14l-5-4H4z'/><path d='M17 9a4 4 0 0 1 0 6'/><path d='M19.5 6.5a8 8 0 0 1 0 11'/>",
}


def symbol(name: str, gross: int = 24) -> str:
    return (f"<svg viewBox='0 0 24 24' width='{gross}' height='{gross}' fill='none' stroke='currentColor' "
            f"stroke-width='2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
            f"{SYMBOLE.get(name, SYMBOLE['chip'])}</svg>")


# --------------------------------------------------------------------------- Blockschaltbild
# Lage im Raster: (Spalte, Zeile, Breite in Spalten)
LAGE = {
    "strom": (0, 0, 1), "laden": (1, 0, 1), "umschalt": (2, 0, 1), "einaus": (3, 0, 1), "wandler": (4, 0, 1),
    "rfid": (0, 1, 1), "nano": (1, 1, 2), "dfplayer": (3, 1, 1),
    "taster": (1, 2, 1), "erkennung": (2, 2, 1), "kopfhoerer": (3, 2, 1),
    "lautsprecher": (3, 3, 1),
}
SP_X, SP_W, SP_L, ZE_Y, ZE_H = [5, 245, 485, 725, 965], 190, 50, [40, 262, 452, 642], 118
BREITE, HOEHE = 1160, 790


def _box(bid: str) -> tuple[float, float, float, float]:
    c, r, w = LAGE[bid]
    x = SP_X[c]
    return x, ZE_Y[r], SP_W * w + SP_L * (w - 1), ZE_H


def _mitte(bid, seite):
    x, y, w, h = _box(bid)
    return {"l": (x, y + h / 2), "r": (x + w, y + h / 2), "o": (x + w / 2, y), "u": (x + w / 2, y + h)}[seite]


# Verbindungen: (von, zu, Art, Punkte-Funktion oder None, Beschriftung)
def _leitungen() -> list[tuple]:
    L = []

    def gerade(a, sa, b, sb, art, text="", pfeil=True):
        (x1, y1), (x2, y2) = _mitte(a, sa), _mitte(b, sb)
        L.append((a, b, art, [(x1, y1), (x2, y2)], text, pfeil))
    gerade("strom", "r", "laden", "l", "strom")
    gerade("laden", "r", "umschalt", "l", "strom", "Akku")
    gerade("umschalt", "r", "einaus", "l", "strom")
    gerade("einaus", "r", "wandler", "l", "strom")
    # Netz direkt zur Umschaltung (unter 'Laden' hindurch)
    x1, y1 = _box("strom")[0] + 140, ZE_Y[0] + ZE_H
    x2 = _box("umschalt")[0] + 60
    yb = ZE_Y[0] + ZE_H + 26
    L.append(("strom", "umschalt", "strom", [(x1, y1), (x1, yb), (x2, yb), (x2, y1)], "Netz", True))
    # 5-V-Schiene vom Wandler zu Nano, MP3-Player
    wx = _box("wandler")[0] + _box("wandler")[2] / 2
    ys = ZE_Y[1] - 40
    nx = _box("nano")[0] + _box("nano")[2] * 0.62
    dx = _box("dfplayer")[0] + 100
    L.append(("wandler", "nano", "schiene", [(wx, ZE_Y[0] + ZE_H), (wx, ys), (nx, ys), (nx, ZE_Y[1])], "5 V", True))
    L.append(("wandler", "dfplayer", "schiene", [(dx, ys), (dx, ZE_Y[1])], "", True))
    # Daten
    gerade("rfid", "r", "nano", "l", "daten", "SPI", False)
    gerade("nano", "r", "dfplayer", "l", "daten", "seriell", False)
    tx = _box("taster")[0] + 100
    L.append(("taster", "nano", "steuer", [(tx, ZE_Y[2]), (tx, ZE_Y[1] + ZE_H)], "", False))
    ex = _box("erkennung")[0] + 100
    L.append(("erkennung", "nano", "steuer", [(ex, ZE_Y[2]), (ex, ZE_Y[1] + ZE_H)], "D8", True))
    # Ton
    gerade("dfplayer", "u", "kopfhoerer", "o", "ton")
    gerade("kopfhoerer", "u", "lautsprecher", "o", "ton", "Line-Out")
    gerade("kopfhoerer", "l", "erkennung", "r", "steuer", "Ring 2")
    # Erkennung schaltet Lautsprecher stumm
    ex2, ey2 = _box("erkennung")[0] + 100, ZE_Y[2] + ZE_H
    lx, ly = _box("lautsprecher")[0], ZE_Y[3] + ZE_H / 2
    L.append(("erkennung", "lautsprecher", "aus", [(ex2, ey2), (ex2, ly), (lx, ly)], "stumm", True))
    # nach außen
    kx, ky = _box("kopfhoerer")[0] + SP_W, ZE_Y[2] + ZE_H / 2
    L.append(("kopfhoerer", "@kopfhoerer", "ton", [(kx, ky), (kx + 50, ky)], "", True))
    lx2, ly2 = _box("lautsprecher")[0] + SP_W, ZE_Y[3] + ZE_H / 2
    L.append(("lautsprecher", "@lautsprecher", "ton", [(lx2, ly2), (lx2 + 50, ly2)], "", True))
    return L


def _pfad(punkte) -> str:
    return "M" + " L".join(f"{x:.0f} {y:.0f}" for x, y in punkte)


def diagramm_svg(pl: Platine, liste: list[Block], bereiche: dict, pins: dict) -> str:
    d = {b.id: b for b in liste}
    o = [f"<svg class='schaltbild' viewBox='0 0 {BREITE} {HOEHE}' xmlns='http://www.w3.org/2000/svg' "
         "role='img' aria-label='Blockschaltbild der Platine'>",
         "<defs>"]
    for art, farbe in (("strom", "#e0861f"), ("schiene", "#e0861f"), ("daten", "#2f7fe6"), ("ton", "#8b5cf0"),
                       ("steuer", "#5a8f29"), ("aus", "#e5383b")):
        o.append(f"<marker id='p-{art}' viewBox='0 0 10 10' refX='8' refY='5' markerUnits='userSpaceOnUse' "
                 "markerWidth='15' markerHeight='15' "
                 f"orient='auto-start-reverse'><path d='M0 0 L10 5 L0 10z' fill='{farbe}'/></marker>")
    o.append("</defs>")
    # Bereichsflächen
    zonen = [("strom", 6, 18, BREITE - 12, ZE_H + 70),
             ("ton", SP_X[3] - 14, ZE_Y[1] - 14, BREITE - SP_X[3] + 8, HOEHE - ZE_Y[1] - 4)]
    for bid, x, y, w, h in zonen:
        o.append(f"<rect class='zone' x='{x}' y='{y}' width='{w}' height='{h}' rx='26' fill='{bereiche[bid]['hell']}'/>")
    o.append(f"<text class='zone-name' x='{BREITE - 26}' y='{ZE_Y[0] + ZE_H + 58}' text-anchor='end' "
             f"fill='{bereiche['strom']['farbe']}'>Strom</text>")
    o.append(f"<text class='zone-name' x='{BREITE - 26}' y='{HOEHE - 22}' text-anchor='end' "
             f"fill='{bereiche['ton']['farbe']}'>Ton</text>")
    # Leitungen
    for von, zu, art, punkte, text, pfeil in _leitungen():
        fehlt = (von in d and not d[von].refs) or (zu in d and not d[zu].refs)
        m = f" marker-end='url(#p-{art})'" if pfeil else f" marker-end='url(#p-{art})' marker-start='url(#p-{art})'"
        if art in ("steuer",) and not pfeil:
            m = ""
        o.append(f"<path class='leitung l-{art}{' fehlt' if fehlt else ''}' data-von='{von}' data-zu='{zu}' "
                 f"d='{_pfad(punkte)}'{m}/>")
        if text:
            (x1, y1), (x2, y2) = punkte[-2], punkte[-1]
            if len(punkte) > 2 and art != "schiene":
                (x1, y1), (x2, y2) = punkte[-3], punkte[-2]
            if art == "schiene":
                (x1, y1), (x2, y2) = punkte[1], punkte[2]
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            senk = abs(x1 - x2) < 1
            tx, ty = (mx + 8, my + 4) if senk else (mx, my - 9)
            anker = "start" if senk else "middle"
            o.append(f"<text class='l-text t-{art}' x='{tx:.0f}' y='{ty:.0f}' text-anchor='{anker}'>{e(text)}</text>")
    # Außenwelt
    for name, text, sym, bid in (("@kopfhoerer", "Kopfhörer", "kopfhoerer", "kopfhoerer"),
                                 ("@lautsprecher", "Verstärkermodul", "lautsprecher", "lautsprecher")):
        x, y, w, h = _box(bid)
        ax, ay = x + SP_W + 50, y + h / 2 - 30
        o.append(f"<g class='aussen'><rect x='{ax}' y='{ay}' width='182' height='60' rx='30'/>"
                 f"<svg x='{ax + 16}' y='{ay + 18}' width='24' height='24' viewBox='0 0 24 24' fill='none' "
                 f"stroke='#8b5cf0' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
                 f"{SYMBOLE[sym]}</svg><text x='{ax + 48}' y='{ay + 35}'>{e(text)}</text></g>")
    # Blöcke
    for b in liste:
        if b.id not in LAGE:
            continue
        x, y, w, h = _box(b.id)
        ber = bereiche[b.bereich]
        werte = ", ".join(_wichtige(pl, b))
        anzahl = len(b.refs)
        klasse = "block" + ("" if anzahl else " fehlt")
        o.append(f"<g class='{klasse}' id='b-{b.id}' data-block='{b.id}' tabindex='0' role='button' "
                 f"aria-label='{e(b.titel)}' style='--b:{ber['farbe']};--bh:{ber['hell']}'>")
        o.append(f"<rect class='flaeche' x='{x}' y='{y}' width='{w}' height='{h}' rx='18'/>")
        o.append(f"<circle class='sym-kreis' cx='{x + 32}' cy='{y + 32}' r='19'/>")
        o.append(f"<svg x='{x + 21}' y='{y + 21}' width='22' height='22' viewBox='0 0 24 24' fill='none' "
                 f"stroke='#fff' stroke-width='2.2' stroke-linecap='round' stroke-linejoin='round'>"
                 f"{SYMBOLE.get(b.symbol, SYMBOLE['chip'])}</svg>")
        titel = b.titel
        o.append(f"<text class='b-titel' x='{x + 60}' y='{y + 38}'>{e(titel)}</text>")
        o.append(f"<text class='b-kurz' x='{x + 16}' y='{y + 72}'>{e(b.kurz)}</text>")
        if werte:
            o.append(f"<text class='b-werte' x='{x + 16}' y='{y + 93}'>{e(_kuerzen(werte, w - 30))}</text>")
        unten = f"{anzahl} Bauteile" if anzahl != 1 else "1 Bauteil"
        if not anzahl:
            unten = "nicht auf dieser Platine"
        o.append(f"<text class='b-anzahl' x='{x + 16}' y='{y + 110}'>{e(unten)}</text>")
        o.append("</g>")
    o.append("</svg>")
    return "".join(o)


def _kuerzen(t: str, breite: float) -> str:
    n = int(breite / 7.9)
    return t if len(t) <= n else t[: n - 1].rstrip(", ") + " …"


def _wichtige(pl: Platine, b: Block) -> list[str]:
    """ICs, Module, Transistoren zuerst (nicht R/C), mit Wert."""
    rang = {"A": 0, "U": 0, "P": 1, "Q": 2, "D": 3, "L": 4, "J": 5}
    kand = [r for r in b.refs if re.match(r"^[A-Z]+", r).group(0) in rang]
    kand.sort(key=lambda r: (rang[re.match(r"^[A-Z]+", r).group(0)], natuerlich(r)))
    gesehen, aus = set(), []
    for r in kand:
        w = pl.bauteile[r].wert
        if r.startswith("J"):
            continue
        if w not in gesehen:
            gesehen.add(w)
            aus.append(w)
    return aus


# --------------------------------------------------------------------------- Platinen-Minikarte
def platinenkarte_svg(pl: Platine, liste: list[Block]) -> str:
    x0, y0, x1, y1 = pl.grenzen
    w, h = x1 - x0, y1 - y0
    zu = {r: b.id for b in liste for r in b.refs}
    o = [f"<svg class='platinenkarte' viewBox='{x0 - 2:.1f} {y0 - 2:.1f} {w + 4:.1f} {h + 4:.1f}' "
         "xmlns='http://www.w3.org/2000/svg' role='img' aria-label='Platine von oben'>"]
    if pl.umriss:
        for linie in pl.umriss:
            o.append("<path class='umriss' d='M" + " L".join(f"{px:.2f} {py:.2f}" for px, py in linie) + "'/>")
        o.append(f"<rect class='brett' x='{x0}' y='{y0}' width='{w}' height='{h}' rx='2'/>")
    else:
        o.append(f"<rect class='brett' x='{x0}' y='{y0}' width='{w}' height='{h}' rx='2'/>")
    for ref in sorted(pl.bauteile, key=lambda r: -(abs(pl.bauteile[r].rahmen[2] - pl.bauteile[r].rahmen[0])
                                                   * abs(pl.bauteile[r].rahmen[3] - pl.bauteile[r].rahmen[1]))):
        b = pl.bauteile[ref]
        rx0, ry0, rx1, ry1 = b.rahmen
        if rx1 - rx0 <= 0 or ry1 - ry0 <= 0:
            continue
        bid = zu.get(ref, "")
        o.append(f"<a href='{doku.href('bauteil', ref)}'><rect class='teil b-{bid}' x='{rx0:.2f}' y='{ry0:.2f}' "
                 f"width='{rx1 - rx0:.2f}' height='{ry1 - ry0:.2f}' rx='0.6'><title>{e(ref)} {e(b.wert)}</title></rect>"
                 + (f"<text class='ref b-{bid}' x='{(rx0 + rx1) / 2:.2f}' y='{(ry0 + ry1) / 2 + 0.9:.2f}'>{e(ref)}</text>"
                    if rx1 - rx0 >= 3.6 and ry1 - ry0 >= 2.6 else "") + "</a>")
    o.append("</svg>")
    return "".join(o)


# --------------------------------------------------------------------------- Anschlüsse
_PIN_FARBE = [
    (re.compile(r"^GND", re.I), "masse"),
    (re.compile(r"^\+?5V|^V_?EXT|^VBUS|^VIN", re.I), "plus"),
    (re.compile(r"^\+?3V3", re.I), "plus"),
    (re.compile(r"^VSYS|^VBAT|^BAT", re.I), "akku"),
]


def _pinart(netz: str, text: str) -> str:
    for rx, art in _PIN_FARBE:
        if rx.match(netz or ""):
            return art
    if re.search(r"\bGND\b|Masse|Akku\s*[−-]", text):
        return "masse"
    if re.search(r"\+\s*5\s*V|Akku\s*\+|VSYS", text):
        return "akku" if "Akku" in text or "VSYS" in text else "plus"
    if ist_frei(netz):
        return "frei"
    return "signal"


def anschluesse(pl: Platine, liste: list[Block], readme: str) -> list[dict]:
    tab = anschluss_tabelle(readme)
    zu = {r: b for b in liste for r in b.refs}
    aus = []
    for ref in pl.refs():
        if not re.match(r"^J\d+$", ref):
            continue
        b = pl.bauteile[ref]
        info = tab.get(ref, {})
        pins = []
        for p in b.pins():
            text = info.get("belegung", {}).get(p.nummer) or lesbarer_pinname(p.name) or (
                "" if ist_frei(p.netz) else p.netz)
            pins.append({"nr": p.nummer, "text": text, "netz": p.netz, "art": _pinart(p.netz, text)})
        blk = zu.get(ref)
        aus.append({"ref": ref, "wert": b.wert, "wofuer": info.get("wofuer", ""), "pins": pins,
                    "block": blk.id if blk else "", "bereich": blk.bereich if blk else ""})
    return aus


def _anschluss_karte(a: dict, bereiche: dict, klein: bool = False) -> str:
    farbe = bereiche.get(a["bereich"], {}).get("farbe", "#5b6655")
    pins = "".join(
        f"<li class='pin-{p['art']}'><a href='{doku.href('pin', a['ref'], p['nr'])}' class='pad"
        f"{' eckig' if p['nr'] == '1' else ''}'>{e(p['nr'])}</a>"
        f"<span>{_inline(p['text']) if p['text'] else '<i>frei</i>'}</span></li>" for p in a["pins"])
    wofuer = f"<p>{_inline(a['wofuer'])}</p>" if a["wofuer"] and not klein else ""
    return (f"<div class='leiste{' klein' if klein else ''}' style='--b:{farbe}'>"
            f"<div class='leiste-kopf'><a class='leiste-ref' href='{doku.href('bauteil', a['ref'])}'>{e(a['ref'])}</a>"
            f"<span>{e(a['wert'])}</span></div><ol class='pins'>{pins}</ol>{wofuer}</div>")


# --------------------------------------------------------------------------- Seite
def _chips(pl: Platine, refs: list[str]) -> str:
    gross, klein = [], []
    for r in refs:
        b = pl.bauteile[r]
        chip = (f"<a class='chip' href='{doku.href('bauteil', r)}' title='{e(b.footprint_kurz)}'>{e(r)}"
                f"<small>{e(b.wert)}</small></a>")
        (klein if re.match(r"^(R|C|JP)\d", r) else gross).append(chip)
    t = ""
    if gross:
        t += f"<div class='chips'>{''.join(gross)}</div>"
    if klein:
        t += f"<div class='chips klein'>{''.join(klein)}</div>"
    return t


def _detail(pl: Platine, b: Block, bereiche: dict, pins: dict, anschl: list[dict], readme_teile: list[dict]) -> str:
    ber = bereiche[b.bereich]
    t = [f"<article class='detail' id='d-{b.id}' data-block='{b.id}' style='--b:{ber['farbe']};--bh:{ber['hell']}'>",
         f"<header class='detail-kopf'><span class='sym'>{symbol(b.symbol, 30)}</span>"
         f"<div><h2>{e(b.titel)}</h2><p>{e(b.kurz)}</p></div>"]
    if b.refs:
        t.append(f"<a class='knopf' href='zeigen:{b.id}'>Auf der Platine zeigen</a>")
    t.append("</header><div class='detail-inhalt'>")
    t.append(f"<section><h3>Was macht das?</h3><p>{e(b.was)}</p>")
    if b.wichtig:
        t.append(f"<div class='achtung'>{e(b.wichtig)}</div>")
    t.append("</section>")
    if b.refs:
        t.append(f"<section><h3>Welche Bauteile?</h3>{_chips(pl, b.refs)}</section>")
    else:
        t.append("<section><h3>Welche Bauteile?</h3><p class='leer'>Diesen Teil gibt es auf dieser Platine nicht "
                 "(oder er wurde nicht erkannt).</p></section>")
    eigene = [a for a in anschl if a["block"] == b.id]
    np_ = pins.get(b.id, [])
    if eigene or np_:
        t.append("<section><h3>Welche Anschlüsse?</h3>")
        if eigene:
            t.append("<div class='leisten'>" + "".join(_anschluss_karte(a, bereiche, klein=True) for a in eigene)
                     + "</div>")
        if np_ and b.id != "nano":
            t.append("<p class='nano-pins'>Am Nano: " + ", ".join(
                f"<a class='chip pinchip' href='{doku.href('netz', n)}'>{e(p)}<small>{e(n)}</small></a>"
                for p, n in np_) + "</p>")
        t.append("</section>")
    mehr = [r for r in readme_teile if r["titel"] and b.readme and _passt(b.readme, r["titel"])]
    if mehr:
        t.append("<p class='mehr'>Ausführlich in der Projektbeschreibung: " + ", ".join(
            f"<a href='#{r['anker']}' data-oeffne='{r['anker']}'>{e(r['titel'])}</a>" for r in mehr) + "</p>")
    t.append("<p class='hoch'><a href='#bild'>Zurück zum Schaltbild</a></p></div></article>")
    return "".join(t)


def daten(pl: Platine) -> dict:
    """Alles, was die Seite braucht (auch für Tests)."""
    v = vorlage()
    liste = bloecke(pl)
    readme = readme_text(pl)
    return {"bereiche": v["bereiche"], "bloecke": liste, "erkannt": erkannt(liste),
            "pins": nano_pins(pl, liste), "readme": readme, "abschnitte": abschnitte(readme),
            "anschluesse": anschluesse(pl, liste, readme)}


def _readme_teil(pl: Platine, abschnitte_: list[dict], ohne: tuple = (), offen: bool = False) -> str:
    t = []
    for a in abschnitte_:
        if not a["titel"] or _passt(list(ohne), a["titel"]):
            continue
        inhalt = md_html(doku.verlinken(a["md"], pl))
        warn = " warnung" if re.search(r"prüfen|Schwachstelle|Achtung", a["titel"], re.I) else ""
        t.append(f"<details class='readme-teil{warn}' id='{a['anker']}'{' open' if offen else ''}>"
                 f"<summary>{e(a['titel'])}</summary><div class='readme-inhalt'>{inhalt}</div></details>")
    return "".join(t)


def seite_html(pl: Platine, css: str, skript: str, bild: Path | None = None) -> str:
    """Ganze Seite für Qt WebEngine."""
    dd = daten(pl)
    liste, ber = dd["bloecke"], dd["bereiche"]
    breite, hoehe = pl.masse
    if not dd["erkannt"]:
        return _rueckfall_seite(pl, dd, css, skript)
    svg = diagramm_svg(pl, liste, ber, dd["pins"])
    anzahl = len(pl.bauteile)
    bausteine = sum(1 for b in liste if b.refs)
    held_bild = f"<img src='{bild.as_uri()}' alt='Die bestückte Platine'>" if bild else ""
    t = [f"<header class='held'><div class='held-text'><h1>So funktioniert die Platine</h1>"
         f"<p>Auf {_zahl(breite)} × {_zahl(hoehe)} mm sitzen {anzahl} Bauteile. Sie bilden {_wort(bausteine)} Bausteine: "
         "Strom und Akku oben, in der Mitte das Gehirn mit Kartenleser und MP3-Player, rechts der Weg des Tons. "
         "<b>Klick auf einen Baustein</b>, dann steht darunter, was er macht und welche Bauteile dazugehören.</p>"
         "<ul class='legende'><li class='lg-strom'>Strom</li><li class='lg-daten'>Daten</li>"
         "<li class='lg-ton'>Ton</li><li class='lg-steuer'>Steuersignal</li><li class='lg-aus'>schaltet stumm</li></ul>"
         f"</div><div class='held-bild'>{held_bild}</div></header>"]
    t.append(f"<section class='bild-bereich' id='bild'>{svg}</section>")
    t.append("<section class='details' id='details'><div class='detail-raster'><div class='detail-stapel'>"
             "<div class='detail leer-hinweis' id='d-'><p>Klick oben auf einen Baustein.</p></div>")
    for b in liste:
        t.append(_detail(pl, b, ber, dd["pins"], dd["anschluesse"], dd["abschnitte"]))
    t.append(f"</div><figure class='karte-figur'>{platinenkarte_svg(pl, liste)}"
             "<figcaption>Platine von oben. Farbig: die Bauteile dieses Bausteins.</figcaption></figure></div></section>")
    # Anschlüsse
    t.append("<section class='abschnitt' id='anschluesse'><h2>Alle Anschlüsse</h2>"
             "<p class='unter'>Jede Steckerleiste von J1 bis J16. Pin 1 ist eckig, so wie auf der Platine.</p>"
             "<div class='leisten gross'>" + "".join(_anschluss_karte(a, ber) for a in dd["anschluesse"]) + "</div></section>")
    # README
    rd = _readme_teil(pl, dd["abschnitte"], ohne=("^Anschl",))
    if rd:
        t.append("<section class='abschnitt' id='projektbeschreibung'><h2>Aus der Projektbeschreibung</h2>"
                 "<p class='unter'>Die Texte aus <code>README.md</code> im Platinenordner, zum Aufklappen.</p>"
                 f"{rd}</section>")
    t.append(_gruppen_abschnitt(pl))
    return _html(css, "".join(t), skript)


def _gruppen_abschnitt(pl: Platine) -> str:
    if not pl.gruppen:
        return ""
    z = ["<section class='abschnitt' id='funktionsbloecke'><details class='readme-teil'>"
         "<summary>Bauteile nach Funktionsblock</summary><div class='readme-inhalt'>"
         "<p class='unter'>So wie sie im Schaltplan-Skript <code>tools/gen_sch.py</code> stehen.</p><dl class='gruppen'>"]
    for g, refs in pl.gruppen.items():
        z.append(f"<dt>{e(g)}</dt><dd>" + "".join(
            f"<a class='chip' href='{doku.href('bauteil', r)}'>{e(r)}<small>{e(pl.bauteile[r].wert)}</small></a>"
            for r in refs) + "</dd>")
    z.append("</dl></div></details></section>")
    return "".join(z)


def _rueckfall_seite(pl: Platine, dd: dict, css: str, skript: str) -> str:
    """Projekt passt nicht zur Vorlage: README schön gestaltet, alles aufgeklappt."""
    vorspann = next((a for a in dd["abschnitte"] if not a["titel"]), None)
    kopf = vorspann["md"] if vorspann else ""
    m = re.match(r"^#\s+(.*)$", kopf.strip().splitlines()[0]) if kopf.strip() else None
    titel = m.group(1) if m else "Die Platine"
    rest = "\n".join(kopf.strip().splitlines()[1:]) if m else kopf
    t = [f"<header class='held schmal'><div class='held-text'><h1>{e(titel)}</h1>"
         f"{md_html(doku.verlinken(rest, pl))}</div></header>"]
    if not dd["readme"]:
        t.append("<section class='abschnitt'><div class='hinweis'>Im Platinenordner liegt keine <code>README.md</code>. "
                 "Die Bauteile und Verbindungen stehen trotzdem in den anderen Reitern.</div></section>")
    t.append("<section class='abschnitt readme-voll'>")
    for a in dd["abschnitte"]:
        if not a["titel"]:
            continue
        t.append(f"<h2 id='{a['anker']}'>{e(a['titel'])}</h2>" + md_html(doku.verlinken(a["md"], pl)))
    t.append("</section>")
    if dd["anschluesse"]:
        t.append("<section class='abschnitt'><h2>Alle Anschlüsse</h2><div class='leisten gross'>"
                 + "".join(_anschluss_karte(a, dd["bereiche"]) for a in dd["anschluesse"]) + "</div></section>")
    t.append(_gruppen_abschnitt(pl))
    return _html(css, "".join(t), skript, klasse="rueckfall")


def _html(css: str, inhalt: str, skript: str, klasse: str = "") -> str:
    return (f"<!doctype html><html lang='de'><head><meta charset='utf-8'><style>{css}</style></head>"
            f"<body class='platine {klasse}'>{inhalt}{skript}</body></html>")


def _wort(n: int) -> str:
    w = ["null", "einen", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf", "zwölf"]
    return w[n] if 0 <= n < len(w) else str(n)


def _zahl(x: float) -> str:
    return (f"{x:.0f}" if abs(x - round(x)) < 0.05 else f"{x:.1f}").replace(".", ",")


# --------------------------------------------------------------------------- Ersatz ohne WebEngine
def ersatz_html(pl: Platine, gewaehlt: str = "") -> str:
    """Einfache Fassung für QTextBrowser: Blockliste als Links, gewählter Block mit Details."""
    dd = daten(pl)
    if not dd["erkannt"]:
        return md_html(doku.markdown(pl))
    liste, ber = dd["bloecke"], dd["bereiche"]
    t = ["<h1>So funktioniert die Platine</h1><p>Klick auf einen Baustein, dann steht hier, was er macht.</p>"]
    for bereich, info in ber.items():
        teile = [b for b in liste if b.bereich == bereich]
        if not teile:
            continue
        t.append(f"<h3 style='color:{info['farbe']}'>{e(info['titel'])}</h3><p>" + " &nbsp; ".join(
            (f"<b>{e(b.titel)}</b>" if b.id == gewaehlt else f"<a href='block:{b.id}'>{e(b.titel)}</a>")
            for b in teile) + "</p>")
    b = next((x for x in liste if x.id == gewaehlt), None)
    if b:
        t.append(f"<hr><h2>{e(b.titel)}</h2><p>{e(b.was)}</p>")
        if b.wichtig:
            t.append(f"<p><b>Achtung:</b> {e(b.wichtig)}</p>")
        if b.refs:
            t.append("<p><b>Bauteile:</b> " + ", ".join(
                f"<a href='{doku.href('bauteil', r)}'>{e(r)}</a> {e(pl.bauteile[r].wert)}" for r in b.refs) + "</p>")
            t.append(f"<p><a href='zeigen:{b.id}'>Auf der Platine zeigen</a></p>")
        np_ = dd["pins"].get(b.id, [])
        if np_ and b.id != "nano":
            t.append("<p><b>Am Nano:</b> " + ", ".join(f"{e(p)} ({e(n)})" for p, n in np_) + "</p>")
    t.append("<hr><h2>Alle Anschlüsse</h2><table cellspacing='0' cellpadding='4'>"
             "<tr><th>Leiste</th><th>Belegung</th><th>Wofür</th></tr>")
    for a in dd["anschluesse"]:
        bel = ", ".join(f"{p['nr']} = {e(p['text'] or 'frei')}" for p in a["pins"])
        t.append(f"<tr><td><a href='{doku.href('bauteil', a['ref'])}'><b>{e(a['ref'])}</b></a></td>"
                 f"<td>{bel}</td><td>{_inline(a['wofuer'])}</td></tr>")
    t.append("</table>")
    for a in dd["abschnitte"]:
        if a["titel"] and not re.match("^Anschl", a["titel"]):
            t.append(f"<h2>{e(a['titel'])}</h2>" + md_html(doku.verlinken(a["md"], pl)))
    t.append("<h2>Bauteile nach Funktionsblock</h2>")
    for g, refs in pl.gruppen.items():
        t.append(f"<p><b>{e(g)}:</b> " + ", ".join(
            f"<a href='{doku.href('bauteil', r)}'>{e(r)}</a> {e(pl.bauteile[r].wert)}" for r in refs) + "</p>")
    return "".join(t)
