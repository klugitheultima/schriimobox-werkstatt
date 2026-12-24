"""Eigene Bilder (SVG) für Karten ohne Cover (vom Nutzer, aus Cover/aufkleber/grafiken.py übernommen).

Jedes Bild ist 200 x 200 Einheiten. BILDER: Name -> Funktion, die SVG-Text liefert.
"""
import math
import random


def _svg(inhalt, defs=""):
    return (f'<svg viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg" '
            f'preserveAspectRatio="xMidYMid slice"><defs>{defs}</defs>{inhalt}</svg>')


def _funkeln(x, y, s, farbe="#fff", deck=1.0):
    return (f'<path d="M{x},{y-s} Q{x},{y} {x+s},{y} Q{x},{y} {x},{y+s} '
            f'Q{x},{y} {x-s},{y} Q{x},{y} {x},{y-s} Z" fill="{farbe}" opacity="{deck}"/>')


def _note(x, y, s, farbe, drehen=0):
    """Achtelnote, Notenkopf bei (x, y)."""
    return (f'<g transform="translate({x},{y}) rotate({drehen}) scale({s})">'
            f'<ellipse cx="0" cy="0" rx="9" ry="6.5" transform="rotate(-22)" fill="{farbe}"/>'
            f'<rect x="6.2" y="-40" width="3.6" height="40" rx="1.5" fill="{farbe}"/>'
            f'<path d="M7,-40 q15,5 13,24 q-3,-11 -13,-13 z" fill="{farbe}"/></g>')


def _doppelnote(x, y, s, farbe, drehen=0):
    """Zwei verbundene Achtelnoten."""
    return (f'<g transform="translate({x},{y}) rotate({drehen}) scale({s})">'
            f'<ellipse cx="0" cy="0" rx="9" ry="6.5" transform="rotate(-22)" fill="{farbe}"/>'
            f'<ellipse cx="30" cy="-7" rx="9" ry="6.5" transform="rotate(-22 30 -7)" fill="{farbe}"/>'
            f'<rect x="6.2" y="-40" width="3.6" height="40" rx="1.5" fill="{farbe}"/>'
            f'<rect x="36.2" y="-47" width="3.6" height="40" rx="1.5" fill="{farbe}"/>'
            f'<path d="M6.2,-40 L39.8,-47 L39.8,-38 L6.2,-31 Z" fill="{farbe}"/></g>')


def _konfetti(n, seed, farben, rand=0):
    r = random.Random(seed)
    teile = []
    for _ in range(n):
        x, y = r.uniform(rand, 200 - rand), r.uniform(rand, 200 - rand)
        f = r.choice(farben)
        if r.random() < 0.6:
            teile.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="7" height="3.2" rx="1" '
                         f'fill="{f}" transform="rotate({r.uniform(0, 180):.0f} {x:.1f} {y:.1f})"/>')
        else:
            teile.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r.uniform(1.8, 3):.1f}" fill="{f}"/>')
    return "".join(teile)


def _plakette(zahl, farbe):
    return (f'<circle cx="36" cy="36" r="23" fill="#fff" stroke="{farbe}" stroke-width="3"/>'
            f'<text x="36" y="48" text-anchor="middle" font-family="Noto Sans, sans-serif" '
            f'font-weight="900" font-size="34" fill="{farbe}">{zahl}</text>')


def _sehne(abstand, r):
    """Halbe Sehnenlänge im Abstand `abstand` vom Kreismittelpunkt."""
    return math.sqrt(max(0.0, r * r - abstand * abstand))


def _kachel_im_kreis(x, y, k, cx, cy, r, n=96):
    """Quadrat (x, y, Kante k) geschnitten mit dem Kreis, als SVG-Pfad ("" = außerhalb).
    Ersatz für clipPath, das Qt nicht kann (Kreis als n-Eck, an den 4 Kanten abgeschnitten)."""
    pkt = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    for innen, schnitt in [
        (lambda p: p[0] >= x, lambda a, b: (x, a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]))),
        (lambda p: p[0] <= x + k, lambda a, b: (x + k, a[1] + (b[1] - a[1]) * (x + k - a[0]) / (b[0] - a[0]))),
        (lambda p: p[1] >= y, lambda a, b: (a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]), y)),
        (lambda p: p[1] <= y + k, lambda a, b: (a[0] + (b[0] - a[0]) * (y + k - a[1]) / (b[1] - a[1]), y + k)),
    ]:
        neu = []
        for i, b in enumerate(pkt):
            a = pkt[i - 1]
            if innen(b):
                if not innen(a):
                    neu.append(schnitt(a, b))
                neu.append(b)
            elif innen(a):
                neu.append(schnitt(a, b))
        pkt = neu
        if not pkt:
            return ""
    return "M" + " L".join(f"{px:.2f},{py:.2f}" for px, py in pkt) + " Z"


# ---------------------------------------------------------------- Schlummer
def schlummer():
    defs = ('<linearGradient id="nacht" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#121a3d"/><stop offset="1" stop-color="#3c4f96"/></linearGradient>'
            '<radialGradient id="schein"><stop offset="0" stop-color="#fff3b0" stop-opacity=".35"/>'
            '<stop offset="1" stop-color="#fff3b0" stop-opacity="0"/></radialGradient>'
            '<radialGradient id="mondfarbe" cx=".4" cy=".35" r=".7">'
            '<stop offset="0" stop-color="#fff1a8"/><stop offset="1" stop-color="#ffc93c"/></radialGradient>')
    r = random.Random(3)
    sterne = "".join(_funkeln(r.uniform(8, 192), r.uniform(8, 150), r.uniform(1.5, 4),
                              "#fff7c2", r.uniform(.5, 1)) for _ in range(24))
    sterne += _funkeln(176, 130, 7, "#ffe680") + _funkeln(178, 30, 6, "#ffe680")
    linie = 'stroke="#7a4b00" stroke-width="3.4" fill="none" stroke-linecap="round"'
    mond = ('<circle cx="92" cy="112" r="85" fill="url(#schein)"/>'
            '<circle cx="92" cy="112" r="50" fill="url(#mondfarbe)" stroke="#e9a91f" stroke-width="2"/>'
            # Krater
            '<circle cx="124" cy="96" r="6" fill="#f2b631" opacity=".55"/>'
            '<circle cx="58" cy="140" r="4.5" fill="#f2b631" opacity=".55"/>'
            '<circle cx="114" cy="148" r="3.5" fill="#f2b631" opacity=".55"/>'
            # geschlossene Augen mit Wimpern
            f'<path d="M65,110 q9,9 18,0" {linie}/><path d="M101,110 q9,9 18,0" {linie}/>'
            '<g stroke="#7a4b00" stroke-width="2.2" stroke-linecap="round">'
            '<line x1="68" y1="116" x2="65" y2="120"/><line x1="74" y1="118" x2="74" y2="123"/>'
            '<line x1="80" y1="116" x2="83" y2="120"/>'
            '<line x1="104" y1="116" x2="101" y2="120"/><line x1="110" y1="118" x2="110" y2="123"/>'
            '<line x1="116" y1="116" x2="119" y2="120"/></g>'
            # Bäckchen und Lächeln
            '<ellipse cx="64" cy="128" rx="8" ry="6" fill="#ff8a80" opacity=".6"/>'
            '<ellipse cx="120" cy="128" rx="8" ry="6" fill="#ff8a80" opacity=".6"/>'
            f'<path d="M82,131 q10,10 20,0" {linie}/>'
            # Schlafmütze
            '<path d="M48,86 Q52,28 106,24 Q152,22 164,82 Q148,58 136,86 Q92,46 48,86 Z" '
            'fill="#e85d75" stroke="#b93a52" stroke-width="2" stroke-linejoin="round"/>'
            '<path d="M84,40 q8,-6 16,-4 M120,34 q8,2 12,10" stroke="#ff9db0" stroke-width="3" '
            'fill="none" stroke-linecap="round"/>'
            '<path d="M46,88 Q92,46 138,88" stroke="#fff" stroke-width="10" fill="none" stroke-linecap="round"/>'
            '<circle cx="165" cy="88" r="9" fill="#fff"/>')
    zzz = ''.join(f'<text x="{x}" y="{y}" font-family="Noto Sans, sans-serif" font-weight="900" '
                  f'font-size="{s}" fill="#fff" opacity=".9">z</text>'
                  for x, y, s in [(14, 72, 14), (24, 52, 18), (36, 30, 23)])
    wolken = ('<g fill="#dfe6ff" opacity=".97">'
              '<circle cx="20" cy="185" r="22"/><circle cx="50" cy="176" r="24"/><circle cx="84" cy="188" r="22"/>'
              '<circle cx="120" cy="180" r="24"/><circle cx="156" cy="188" r="22"/><circle cx="188" cy="178" r="24"/>'
              '<rect x="0" y="188" width="200" height="12"/></g>')
    return _svg('<rect width="200" height="200" fill="url(#nacht)"/>' + sterne + mond + zzz + wolken, defs)


# ---------------------------------------------------------------- Admin
def _zahnrad(cx, cy, aussen, innen, zaehne):
    pkt = []
    for i in range(zaehne * 4):
        w = 2 * math.pi * i / (zaehne * 4)
        rr = aussen if i % 4 in (1, 2) else innen
        pkt.append(f"{cx + rr * math.cos(w):.1f},{cy + rr * math.sin(w):.1f}")
    return "M" + " L".join(pkt) + " Z"


def admin():
    defs = ('<linearGradient id="rot" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0" stop-color="#a8323e"/><stop offset="1" stop-color="#5e1622"/></linearGradient>')
    hinten = (f'<path d="{_zahnrad(28, 30, 30, 24, 8)}" fill="#fff" opacity=".08"/>'
              f'<path d="{_zahnrad(175, 175, 36, 29, 9)}" fill="#fff" opacity=".08"/>'
              f'<path d="{_zahnrad(178, 40, 18, 14, 7)}" fill="#fff" opacity=".1"/>')
    rad = (f'<path d="{_zahnrad(100, 100, 72, 58, 10)}" fill="#f4b942" stroke="#a8730f" stroke-width="3" '
           f'stroke-linejoin="round"/>'
           '<circle cx="100" cy="100" r="44" fill="#ffd166" stroke="#a8730f" stroke-width="3"/>'
           '<circle cx="100" cy="100" r="20" fill="#7b1e2b" stroke="#a8730f" stroke-width="3"/>')
    schluessel = ('<g transform="rotate(-35 100 100)" stroke="#6b4300" stroke-width="3" '
                  'stroke-linejoin="round" fill="#fff6d8">'
                  '<rect x="78" y="93" width="92" height="14" rx="4"/>'
                  '<rect x="142" y="104" width="10" height="20" rx="2"/>'
                  '<rect x="157" y="104" width="10" height="14" rx="2"/>'
                  '<circle cx="58" cy="100" r="27"/>'
                  '<circle cx="50" cy="100" r="9" fill="#7b1e2b"/></g>')
    glanz = _funkeln(150, 50, 9, "#fff6d8") + _funkeln(46, 160, 6, "#fff6d8", .8)
    return _svg('<rect width="200" height="200" fill="url(#rot)"/>' + hinten + rad + schluessel + glanz, defs)


# ---------------------------------------------------------------- Kinderlieder
def kinderlieder():
    defs = ('<linearGradient id="himmel" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#8fd3ff"/><stop offset="1" stop-color="#d9f2ff"/></linearGradient>')
    farben = ["#ff595e", "#ff924c", "#ffca3a", "#8ac926", "#1982c4", "#6a4c93"]
    bogen = "".join(f'<circle cx="100" cy="205" r="{96 - i * 11}" fill="none" stroke="{f}" stroke-width="11"/>'
                    for i, f in enumerate(farben))
    sonne = ('<g transform="translate(166,34)">'
             + "".join(f'<rect x="-2.5" y="-30" width="5" height="11" rx="2.5" fill="#ffca3a" '
                       f'transform="rotate({w})"/>' for w in range(0, 360, 30))
             + '<circle r="17" fill="#ffd93b"/><circle cx="-6" cy="-3" r="2.2" fill="#6b4300"/>'
               '<circle cx="6" cy="-3" r="2.2" fill="#6b4300"/>'
               '<path d="M-7,5 q7,7 14,0" stroke="#6b4300" stroke-width="2.4" fill="none" stroke-linecap="round"/></g>')
    wolken = ('<g fill="#fff"><circle cx="14" cy="192" r="16"/><circle cx="34" cy="186" r="18"/>'
              '<circle cx="54" cy="194" r="13"/><circle cx="148" cy="194" r="13"/>'
              '<circle cx="168" cy="186" r="18"/><circle cx="188" cy="192" r="16"/></g>')
    noten = (_note(40, 92, 1.15, "#ff595e", -10) + _doppelnote(78, 70, 1.0, "#6a4c93", 5)
             + _note(132, 96, 1.05, "#1982c4", 12) + _note(20, 50, .8, "#8ac926", -15)
             + _note(172, 106, .75, "#ff924c", 15))
    return _svg('<rect width="200" height="200" fill="url(#himmel)"/>' + sonne + bogen + wolken + noten, defs)


# ---------------------------------------------------------------- Musik 1: Luftballons
def _ballon(x, y, rx, ry, farbe):
    return (f'<path d="M{x},{y + ry} q-6,20 4,36 q8,14 -2,40" stroke="#ffffffaa" stroke-width="1.6" fill="none"/>'
            f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="{ry}" fill="{farbe}"/>'
            f'<path d="M{x - 5},{y + ry + 6} L{x},{y + ry - 1} L{x + 5},{y + ry + 6} Z" fill="{farbe}"/>'
            f'<ellipse cx="{x - rx * .4}" cy="{y - ry * .45}" rx="{rx * .22}" ry="{ry * .3}" '
            f'fill="#fff" opacity=".55" transform="rotate(-25 {x - rx * .4} {y - ry * .45})"/>')


def musik1():
    defs = ('<radialGradient id="pink" cx=".5" cy=".4" r=".8">'
            '<stop offset="0" stop-color="#ff7aa8"/><stop offset="1" stop-color="#b8205a"/></radialGradient>')
    konf = _konfetti(55, 1, ["#ffe066", "#74c0fc", "#b2f2bb", "#fff", "#ffa94d"])
    ballons = (_ballon(128, 62, 28, 34, "#ffd43b") + _ballon(78, 82, 30, 36, "#4dabf7")
               + _ballon(140, 112, 25, 30, "#69db7c") + _ballon(98, 128, 27, 32, "#ff6b6b"))
    return _svg('<rect width="200" height="200" fill="url(#pink)"/>' + konf + ballons + _plakette(1, "#c2255c"), defs)


# ---------------------------------------------------------------- Musik 2: Discokugel
def musik2():
    defs = ('<radialGradient id="lila" cx=".5" cy=".35" r=".8">'
            '<stop offset="0" stop-color="#9775fa"/><stop offset="1" stop-color="#3b1e8c"/></radialGradient>'
            '<radialGradient id="silber" cx=".38" cy=".32" r=".75">'
            '<stop offset="0" stop-color="#ffffff"/><stop offset=".45" stop-color="#c7cde0"/>'
            '<stop offset="1" stop-color="#5c6386"/></radialGradient>'
            '<clipPath id="kugel"><circle cx="100" cy="95" r="54"/></clipPath>')
    r = random.Random(7)
    strahlen = "".join(
        f'<path d="M100,95 L{100 + 160 * math.cos(math.radians(w - 5)):.0f},{95 + 160 * math.sin(math.radians(w - 5)):.0f} '
        f'L{100 + 160 * math.cos(math.radians(w + 5)):.0f},{95 + 160 * math.sin(math.radians(w + 5)):.0f} Z" '
        f'fill="{f}" opacity=".18"/>'
        for w, f in zip(range(10, 370, 30), ["#ffe066", "#63e6be", "#ff8787", "#74c0fc"] * 3))
    kacheln = []
    for y in range(41, 150, 9):
        for x in range(46, 155, 9):
            deck = r.choice([0, 0, .1, .25, .5, .8])
            d = _kachel_im_kreis(x, y, 8.2, 100, 95, 54)
            if d and deck:
                kacheln.append(f'<path d="{d}" fill="#fff" opacity="{deck:.2f}"/>')
    kugel = ('<line x1="100" y1="0" x2="100" y2="42" stroke="#ddd" stroke-width="2.5"/>'
             '<rect x="93" y="34" width="14" height="9" rx="2" fill="#adb5bd"/>'
             '<circle cx="100" cy="95" r="54" fill="url(#silber)"/>'
             f'<g>{"".join(kacheln)}'
             # Qt kann kein clipPath: Gitterlinien als Sehnen im Kreis berechnen
             + "".join(f'<line x1="{x}" y1="{95 - _sehne(x - 100, 54):.1f}" x2="{x}" y2="{95 + _sehne(x - 100, 54):.1f}" '
                       f'stroke="#4c5274" stroke-width=".8" opacity=".6"/>' for x in range(46, 156, 9))
             + "".join(f'<line x1="{100 - _sehne(y - 95, 54):.1f}" y1="{y}" x2="{100 + _sehne(y - 95, 54):.1f}" y2="{y}" '
                       f'stroke="#4c5274" stroke-width=".8" opacity=".6"/>' for y in range(41, 151, 9))
             + '</g><circle cx="100" cy="95" r="54" fill="none" stroke="#3b3f5c" stroke-width="2"/>')
    funkeln = (_funkeln(78, 72, 10) + _funkeln(160, 40, 8, "#ffe066") + _funkeln(38, 150, 7, "#63e6be")
               + _funkeln(168, 160, 9, "#ff8787") + _funkeln(140, 132, 5))
    noten = _note(30, 112, .8, "#fff", -12) + _note(162, 100, .75, "#ffe066", 10)
    boden = '<ellipse cx="100" cy="190" rx="80" ry="10" fill="#000" opacity=".2"/>'
    return _svg('<rect width="200" height="200" fill="url(#lila)"/>' + strahlen + boden + kugel + funkeln
                + noten + _plakette(2, "#5f3dc4"), defs)


# ---------------------------------------------------------------- Musik 3: Kopfhörer
def musik3():
    defs = ('<radialGradient id="tuerkis" cx=".5" cy=".45" r=".8">'
            '<stop offset="0" stop-color="#3bc9db"/><stop offset="1" stop-color="#0b5f6b"/></radialGradient>')
    wellen = "".join(f'<circle cx="100" cy="118" r="{r}" fill="none" stroke="#fff" stroke-width="2.5" '
                     f'opacity="{o}"/>' for r, o in [(34, .35), (52, .25), (70, .16), (88, .1)])
    hoerer = ('<path d="M44,124 C44,52 156,52 156,124" stroke="#ffffff" stroke-width="13" fill="none" '
              'stroke-linecap="round"/>'
              '<path d="M44,124 C44,52 156,52 156,124" stroke="#ff922b" stroke-width="5" fill="none" '
              'stroke-linecap="round"/>'
              '<rect x="26" y="108" width="34" height="56" rx="15" fill="#ff922b" stroke="#fff" stroke-width="3"/>'
              '<rect x="140" y="108" width="34" height="56" rx="15" fill="#ff922b" stroke="#fff" stroke-width="3"/>'
              '<rect x="52" y="116" width="10" height="40" rx="5" fill="#e8590c"/>'
              '<rect x="138" y="116" width="10" height="40" rx="5" fill="#e8590c"/>'
              '<circle cx="43" cy="136" r="7" fill="#ffd8a8"/><circle cx="157" cy="136" r="7" fill="#ffd8a8"/>')
    noten = (_doppelnote(80, 128, .9, "#fff", -6) + _note(118, 112, .8, "#ffe066", 10)
             + _note(150, 52, .7, "#ffe066", 15) + _note(70, 50, .6, "#fff", -10))
    funkeln = _funkeln(176, 80, 7, "#ffe066") + _funkeln(22, 86, 5) + _funkeln(110, 180, 6, "#fff", .8)
    return _svg('<rect width="200" height="200" fill="url(#tuerkis)"/>' + wellen + hoerer + noten + funkeln
                + _plakette(3, "#0b7285"), defs)


BILDER = {"schlummer": schlummer, "admin": admin, "kinderlieder": kinderlieder,
          "musik1": musik1, "musik2": musik2, "musik3": musik3}

NAMEN = {"schlummer": "Schlummer (Mond)", "admin": "Admin (Zahnrad)", "kinderlieder": "Kinderlieder (Regenbogen)",
         "musik1": "Musik 1 (Luftballons)", "musik2": "Musik 2 (Discokugel)", "musik3": "Musik 3 (Kopfhörer)"}
