"""'Wie funktioniert das?': platine/README.md mit Verweisen auf Bauteile (ohne Qt).

Bauteil-Referenzen im Text (J1, R33, C7.2 …) werden zu Links
`bauteil:J1` bzw. `pin:C7:2`, die die Seite abfängt.
"""
from __future__ import annotations
import re
from pathlib import Path
from urllib.parse import quote, unquote

from .modell import Platine

_TOKEN = re.compile(r"(?<![\w\-.:])([A-Z]{1,3}\d{1,3})(?:\.(\d{1,2}))?(?![\w\-])")
_CODE = re.compile(r"(`[^`]*`|\[[^\]]*\]\([^)]*\)|https?://\S+)")
# Davor stehend deutet auf einen Arduino-Pin statt auf ein Bauteil hin
_PIN_DAVOR = ("Pin ", ", ", "/ ", "(", "an ", "zu ", "auf ")


def mehrdeutig(pl: Platine) -> set[str]:
    """Referenzen, die zugleich Pin-Namen sind (A1 = Nano, aber auch Arduino-Pin A1)."""
    namen = {p.name for b in pl.bauteile.values() for p in b.pads if p.name}
    return {r for r in pl.bauteile if r in namen}


def verlinken(text: str, pl: Platine) -> str:
    """Setzt Markdown-Links um bekannte Referenzen, außer in Codeblöcken, Inline-Code und Links."""
    refs = set(pl.bauteile)
    doppel = mehrdeutig(pl)
    aus: list[str] = []
    im_code = False
    for zeile in text.splitlines():
        if zeile.lstrip().startswith("```"):
            im_code = not im_code
            aus.append(zeile)
            continue
        if im_code:
            aus.append(zeile)
            continue
        teile = _CODE.split(zeile)
        for i in range(0, len(teile), 2):        # gerade Indizes: normaler Text
            stueck = teile[i]

            def ersetze(m, stueck=stueck):
                ref, pin = m.group(1), m.group(2)
                if ref not in refs:
                    return m.group(0)
                if ref in doppel and stueck[:m.start()].endswith(_PIN_DAVOR):
                    return m.group(0)
                if pin and pl.pad(ref, pin):
                    return f"[{ref}.{pin}](pin:{ref}:{pin})"
                return f"[{ref}](bauteil:{ref})" + (f".{pin}" if pin else "")
            teile[i] = _TOKEN.sub(ersetze, stueck)
        aus.append("".join(teile))
    return "\n".join(aus)


def funktionsbloecke(pl: Platine) -> str:
    """Markdown-Abschnitt 'Bauteile nach Funktionsblock' (aus tools/gen_sch.py)."""
    if not pl.gruppen:
        return ""
    z = ["", "---", "", "## Bauteile nach Funktionsblock", "",
         "Aus den Kommentaren im Schaltplan-Skript `tools/gen_sch.py`. Klick auf ein Bauteil zeigt seine Anschlüsse.", ""]
    for g, refs in pl.gruppen.items():
        links = ", ".join(f"[{r}](bauteil:{r}) {pl.bauteile[r].wert}" for r in refs)
        z.append(f"- **{g}:** {links}")
    return "\n".join(z)


def markdown(pl: Platine) -> str:
    readme = pl.ordner / "README.md"
    try:
        text = readme.read_text(encoding="utf-8")
    except OSError:
        text = ("# Platine\n\nIm Platinenordner liegt keine `README.md`. "
                "Die Bauteile und Verbindungen stehen trotzdem in den anderen Reitern.")
    return verlinken(text, pl) + "\n" + funktionsbloecke(pl)


def link_ziel(href: str) -> tuple[str, str, str] | None:
    """'bauteil:J1' -> ('bauteil','J1',''), 'pin:C7:2' -> ('pin','C7','2'), 'netz:GND' -> ('netz','GND','')."""
    q = unquote
    if href.startswith("bauteil:"):
        return "bauteil", q(href[8:]), ""
    if href.startswith("pin:"):
        ref, _, pin = href[4:].partition(":")
        return "pin", q(ref), q(pin)
    if href.startswith("netz:"):
        return "netz", q(href[5:]), ""
    return None


def href(art: str, a: str, b: str = "") -> str:
    """Gegenstück zu link_ziel (mit Prozent-Kodierung, damit '+5V' oder '/' heil bleiben)."""
    if art == "pin":
        return f"pin:{quote(a, safe='')}:{quote(b, safe='')}"
    return f"{art}:{quote(a, safe='')}"


def relativer_pfad(pl: Platine, href: str) -> Path | None:
    """Relative Links im README (../firmware/README.md) als Datei, falls vorhanden."""
    if ":" in href.split("/")[0] or href.startswith("#"):
        return None
    p = (pl.ordner / href.split("#")[0]).resolve()
    return p if p.exists() else None
