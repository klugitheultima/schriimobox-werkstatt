"""Platinenzeichnung (Qt): Umriss, Bauteile, Lötflächen, Leiterbahnen, Vias, Masseflächen.

Nur Anzeige – die Platine wird nie verändert. Einheiten in der Szene: mm.
Mausrad = Zoom, Ziehen = Verschieben, Klick = Signal (Pad / Bauteil / Netz).
"""
from __future__ import annotations
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsSimpleTextItem, QGraphicsView)

from .modell import Platine, ist_frei, lesbarer_pinname, PINTYP

FARBE = {
    "hintergrund": QColor("#24272c"),
    "platine": QColor("#123822"),
    "F.Cu": QColor("#d8473b"),
    "B.Cu": QColor("#3f86e0"),
    "pad": QColor("#d9b54a"),
    "pad_unten": QColor("#b89a40"),
    "loch": QColor("#15171a"),
    "via": QColor("#bfc3c7"),
    "silk": QColor("#eeeee6"),
    "fab": QColor("#8d949b"),
    "rand": QColor("#e8d44d"),
    "auswahl": QColor("#8fc13a"),
    "text": QColor("#ffffff"),
}
LAGE_TEXT = {"F.Cu": "oben", "B.Cu": "unten"}

# Datenrollen an den Grafikobjekten
_ART, _REF, _PIN, _NETZ, _BASIS = 0, 1, 2, 3, 4


def _pad_pfad(pad) -> QPainterPath:
    w, h = pad.breite, pad.hoehe
    r = QRectF(-w / 2, -h / 2, w, h)
    p = QPainterPath()
    if pad.form == "circle":
        p.addEllipse(r)
    elif pad.form == "oval":
        k = min(w, h) / 2
        p.addRoundedRect(r, k, k)
    elif pad.form == "roundrect":
        k = min(w, h) * (pad.rratio or 0.25)
        p.addRoundedRect(r, k, k)
    else:
        p.addRect(r)
    t = QTransform()
    t.translate(pad.x, pad.y)
    t.rotate(-pad.winkel)
    return t.map(p)


def _linienzug(punkte) -> QPainterPath:
    p = QPainterPath()
    if punkte:
        p.moveTo(*punkte[0])
        for x, y in punkte[1:]:
            p.lineTo(x, y)
    return p


class Platinenansicht(QGraphicsView):
    pad_geklickt = Signal(str, str)
    bauteil_geklickt = Signal(str)
    netz_geklickt = Signal(str)
    leer_geklickt = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setBackgroundBrush(FARBE["hintergrund"])
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pl: Platine | None = None
        self.seite = "oben"            # oben / unten / beide
        self.zeige_bahnen = True
        self.zeige_flaechen = True
        self.zeige_text = True
        self._auto_fit = True
        self._druck = None
        self._items: list[QGraphicsItem] = []
        self._padnummern: list[QGraphicsItem] = []
        self._marker: list[QGraphicsItem] = []
        self._auswahl = (None, None, None, None)   # ref, netz, pin, refs

    # ------------------------------------------------------------------ öffentlich
    def setze_platine(self, pl: Platine | None):
        self.pl = pl
        self._auswahl = (None, None, None, None)
        self._aufbauen()
        self._auto_fit = True
        self.zeige_ganz()

    def setze_seite(self, seite: str):
        if seite != self.seite:
            mitte = self.mapToScene(self.viewport().rect().center())
            vorher_gespiegelt = self.seite == "unten"
            self.seite = seite
            self._aufbauen()
            self.hervorheben(*self._auswahl)
            if self.pl and vorher_gespiegelt != (seite == "unten"):
                x0, _, x1, _ = self.pl.grenzen
                mitte.setX(x0 + x1 - mitte.x())
            if not self._auto_fit:
                self.centerOn(mitte)

    def setze_optionen(self, bahnen: bool | None = None, flaechen: bool | None = None, text: bool | None = None):
        if bahnen is not None:
            self.zeige_bahnen = bahnen
        if flaechen is not None:
            self.zeige_flaechen = flaechen
        if text is not None:
            self.zeige_text = text
        self._aufbauen()
        self.hervorheben(*self._auswahl)

    def zeige_ganz(self):
        if not self.pl:
            return
        x0, y0, x1, y1 = self.pl.grenzen
        rand = 3
        self.fitInView(QRectF(x0 - rand, y0 - rand, x1 - x0 + 2 * rand, y1 - y0 + 2 * rand), Qt.KeepAspectRatio)
        self._zoom_geaendert()

    def zentriere(self, ref: str | None = None, netz: str | None = None):
        """Bauteil bzw. Netz ins Bild holen (Zoom nur, wenn es zu klein/zu groß wäre)."""
        if not self.pl:
            return
        rect = None
        if ref and ref in self.pl.bauteile:
            x0, y0, x1, y1 = self.pl.bauteile[ref].rahmen
            rect = QRectF(self._x(x0), y0, 0, 0).united(QRectF(self._x(x1), y1, 0, 0))
        elif netz:
            pts = [(p.x, p.y) for r, n in self.pl.pins(netz) for p in [self.pl.pad(r, n)] if p]
            if pts:
                xs = [self._x(x) for x, _ in pts]
                ys = [y for _, y in pts]
                rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        if rect is None:
            return
        rect = rect.adjusted(-4, -4, 4, 4)
        mitte = rect.center()
        rect.setWidth(max(rect.width(), 30)); rect.setHeight(max(rect.height(), 30)); rect.moveCenter(mitte)
        sicht = self.mapToScene(self.viewport().rect()).boundingRect()
        if rect.width() > sicht.width() or rect.height() > sicht.height() or rect.width() < sicht.width() / 3:
            self._auto_fit = False
            self.fitInView(rect, Qt.KeepAspectRatio)
            self._zoom_geaendert()
        else:
            self.centerOn(rect.center())

    def hervorheben(self, ref: str | None = None, netz: str | None = None, pin: str | None = None,
                    refs=None):
        """Bauteil(e) oder Netz hervorheben, alles andere abdunkeln. Ohne Angabe: alles normal."""
        self._auswahl = (ref, netz, pin, refs)
        rset = set(refs or ()) | ({ref} if ref else set())
        for m in self._marker:
            self.scene().removeItem(m)
        self._marker = []
        if not self.pl:
            return
        aktiv_refs = set()
        if netz and not ist_frei(netz):
            aktiv_refs = {r for r, _ in self.pl.pins(netz)}
        bauteil_netze = set()
        if ref and ref in self.pl.bauteile and not netz and not refs:
            bauteil_netze = {p.netz for p in self.pl.bauteile[ref].pads if not p.frei} - {"GND"}
        for it in self._items:
            basis = it.data(_BASIS)
            if basis is None:
                continue
            if not rset and not netz:
                it.setOpacity(basis)
                continue
            art, iref, inetz = it.data(_ART), it.data(_REF), it.data(_NETZ)
            an = False
            if iref is not None and iref in rset:
                an = True
            if netz and inetz == netz and not ist_frei(netz):
                an = True
            halb = (art in ("bauteil", "grafik", "text") and iref in aktiv_refs) or \
                (art in ("bahn", "via", "pad") and inetz in bauteil_netze)
            it.setOpacity(basis if an else (min(basis, 0.55) if halb else basis * 0.13))
        # Marker: Rahmen ums Bauteil, Ring um den Pin
        stift = QPen(FARBE["auswahl"], 0.35)
        stift.setCosmetic(False)
        for r_ in sorted(rset):
            if r_ not in self.pl.bauteile:
                continue
            x0, y0, x1, y1 = self.pl.bauteile[r_].rahmen
            r = QRectF(QPointF(self._x(x0), y0), QPointF(self._x(x1), y1)).normalized().adjusted(-0.4, -0.4, 0.4, 0.4)
            m = self.scene().addRect(r, stift)
            m.setZValue(50)
            self._marker.append(m)
        if ref and pin:
            p = self.pl.pad(ref, pin)
            if p:
                d = max(p.breite, p.hoehe) + 1.0
                m = self.scene().addEllipse(QRectF(self._x(p.x) - d / 2, p.y - d / 2, d, d), QPen(FARBE["auswahl"], 0.3))
                m.setZValue(51)
                self._marker.append(m)

    def bild(self, breite: int = 1400):
        """Ganze Platine als QImage (für Export/Kontrolle)."""
        from PySide6.QtGui import QImage
        r = self.scene().itemsBoundingRect()
        h = int(breite * r.height() / max(r.width(), 1))
        img = QImage(breite, h, QImage.Format_ARGB32)
        img.fill(FARBE["hintergrund"])
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        self.scene().render(p, QRectF(0, 0, breite, h), r)
        p.end()
        return img

    # ------------------------------------------------------------------ Aufbau
    def _x(self, x: float) -> float:
        """Spiegelung für die Ansicht von unten."""
        if self.seite == "unten" and self.pl:
            x0, _, x1, _ = self.pl.grenzen
            return x0 + x1 - x
        return x

    def _neu(self, it: QGraphicsItem, art: str, z: float, basis: float = 1.0, ref=None, netz=None, pin=None,
             tip: str = "") -> QGraphicsItem:
        it.setData(_ART, art)
        it.setData(_REF, ref)
        it.setData(_NETZ, netz)
        it.setData(_PIN, pin)
        it.setData(_BASIS, basis)
        it.setOpacity(basis)
        it.setZValue(z)
        if tip:
            it.setToolTip(tip)
        it.setParentItem(self._wurzel)
        self._items.append(it)
        return it

    def _aufbauen(self):
        sc = self.scene()
        sc.clear()
        self._items, self._padnummern, self._marker = [], [], []
        pl = self.pl
        if pl is None:
            return
        self._wurzel = QGraphicsRectItem()
        self._wurzel.setFlag(QGraphicsItem.ItemHasNoContents, True)
        sc.addItem(self._wurzel)
        x0, y0, x1, y1 = pl.grenzen
        if self.seite == "unten":
            self._wurzel.setTransform(QTransform(-1, 0, 0, 1, x0 + x1, 0))
        oben_vorn = self.seite != "unten"
        vorne, hinten = ("F.Cu", "B.Cu") if oben_vorn else ("B.Cu", "F.Cu")
        hinten_basis = 1.0 if self.seite == "beide" else 0.22

        # Platinenkörper + Umriss
        umriss = QPainterPath()
        for linie in pl.umriss:
            umriss.addPath(_linienzug(linie))
        koerper = QPainterPath()
        koerper.addRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        it = QGraphicsPathItem(koerper)
        it.setBrush(FARBE["platine"]); it.setPen(Qt.NoPen)
        self._neu(it, "platine", -10, 1.0)
        it.setData(_BASIS, None)
        it = QGraphicsPathItem(umriss)
        it.setPen(QPen(FARBE["rand"], 0.3)); it.setBrush(Qt.NoBrush)
        self._neu(it, "umriss", 40, 1.0)
        it.setData(_BASIS, None)

        def z_lage(lage, z_vorn, z_hinten):
            return z_vorn if lage == vorne else z_hinten

        # Masseflächen
        if self.zeige_flaechen:
            for f in pl.flaechen:
                if f.lage not in ("F.Cu", "B.Cu"):
                    continue
                pfad = QPainterPath()
                pfad.addPolygon(QPolygonF([QPointF(x, y) for x, y in f.punkte]))
                pfad.closeSubpath()
                it = QGraphicsPathItem(pfad)
                c = QColor(FARBE[f.lage]); c.setAlpha(45)
                it.setBrush(c); it.setPen(Qt.NoPen)
                self._neu(it, "flaeche", z_lage(f.lage, 2, -2), 1.0 if f.lage == vorne else hinten_basis,
                          netz=f.netz, tip=f"Massefläche {f.netz} ({LAGE_TEXT.get(f.lage, f.lage)})")

        # Leiterbahnen
        if self.zeige_bahnen:
            for b in pl.bahnen:
                if b.lage not in ("F.Cu", "B.Cu"):
                    continue
                it = QGraphicsLineItem(b.x1, b.y1, b.x2, b.y2)
                stift = QPen(FARBE[b.lage], b.breite)
                stift.setCapStyle(Qt.RoundCap)
                it.setPen(stift)
                self._neu(it, "bahn", z_lage(b.lage, 3, -1), 1.0 if b.lage == vorne else hinten_basis, netz=b.netz,
                          tip=f"Leiterbahn {b.netz}\n{LAGE_TEXT.get(b.lage, b.lage)}, "
                              f"{b.breite:.2f} mm breit".replace(".", ","))

        # Bauteile: Grafik, Pads, Beschriftung
        silk_vorn = "F.SilkS" if oben_vorn else "B.SilkS"
        for ref in pl.refs():
            bt = pl.bauteile[ref]
            auf_vorn = (bt.seite == "oben") == oben_vorn
            basis = 1.0 if (auf_vorn or self.seite == "beide" or bt.art == "THT") else 0.35
            # unsichtbare Fläche für Klick/Tooltip
            bx0, by0, bx1, by1 = bt.rahmen
            it = QGraphicsRectItem(QRectF(QPointF(bx0, by0), QPointF(bx1, by1)).normalized())
            it.setPen(Qt.NoPen); it.setBrush(QColor(255, 255, 255, 8))
            tip = f"{ref}: {bt.wert}\n{bt.footprint_kurz}"
            if bt.beschreibung:
                tip += f"\n{bt.beschreibung}"
            self._neu(it, "bauteil", 1, basis, ref=ref, tip=tip)
            silk, fab, voll = QPainterPath(), QPainterPath(), QPainterPath()
            for g in bt.grafik:
                if g.lage.endswith("SilkS"):
                    if self.seite != "beide" and g.lage != silk_vorn and bt.art != "THT":
                        continue
                    (voll if g.gefuellt and g.geschlossen else silk).addPath(_linienzug(g.punkte))
                elif g.lage.endswith("Fab"):
                    fab.addPath(_linienzug(g.punkte))
            for pfad, farbe, breite, z in ((fab, FARBE["fab"], 0.1, 6), (silk, FARBE["silk"], 0.15, 7)):
                if not pfad.isEmpty():
                    it = QGraphicsPathItem(pfad)
                    it.setPen(QPen(farbe, breite)); it.setBrush(Qt.NoBrush)
                    self._neu(it, "grafik", z, basis, ref=ref)
            if not voll.isEmpty():
                it = QGraphicsPathItem(voll)
                it.setPen(Qt.NoPen); it.setBrush(FARBE["silk"])
                self._neu(it, "grafik", 7, basis, ref=ref)

            for p in bt.pads:
                sichtbar_vorn = p.oben if oben_vorn else p.unten
                if not sichtbar_vorn and self.seite != "beide":
                    pb = 0.3
                else:
                    pb = 1.0
                pfad = _pad_pfad(p)
                it = QGraphicsPathItem(pfad)
                farbe = FARBE["pad"] if (sichtbar_vorn or self.seite == "beide") else FARBE["pad_unten"]
                if p.art == "np_thru_hole":
                    farbe = FARBE["loch"]
                it.setBrush(farbe); it.setPen(Qt.NoPen)
                name = lesbarer_pinname(p.name)
                tip = f"{ref} Pin {p.nummer}" + (f" ({name})" if name and name != p.nummer else "")
                if p.typ and PINTYP.get(p.typ):
                    tip += f" – {PINTYP[p.typ]}"
                tip += "\nNetz: " + ("nicht angeschlossen" if p.frei else p.netz)
                if not p.frei:
                    andere = [pl.pin_text(r, n) for r, n in pl.verbunden_mit(ref, p.nummer)]
                    if andere:
                        tip += "\nverbunden mit: " + ", ".join(andere[:8]) + (" …" if len(andere) > 8 else "")
                self._neu(it, "pad", 8, pb, ref=ref, netz=p.netz, pin=p.nummer, tip=tip)
                if p.bohrung > 0:
                    d = p.bohrung
                    loch = QGraphicsPathItem()
                    lp = QPainterPath(); lp.addEllipse(QPointF(p.x, p.y), d / 2, d / 2)
                    loch.setPath(lp)
                    loch.setBrush(FARBE["loch"]); loch.setPen(Qt.NoPen)
                    loch.setAcceptedMouseButtons(Qt.NoButton)
                    self._neu(loch, "loch", 9, 1.0, ref=ref, netz=p.netz)
                    loch.setData(_BASIS, None)
                # Pad-Nummer (nur bei starkem Zoom sichtbar)
                if p.nummer and p.art != "np_thru_hole":
                    t = QGraphicsSimpleTextItem(p.nummer)
                    f = QFont(); f.setPixelSize(10); f.setBold(True)
                    t.setFont(f)
                    t.setBrush(QColor("#202020"))
                    br = t.boundingRect()
                    groesse = min(p.breite, p.hoehe) * 0.6
                    s = groesse / max(br.height(), 1)
                    s = min(s, min(p.breite, p.hoehe) * 0.85 / max(br.width(), 1))
                    t.setScale(s)
                    t.setPos(self._x(p.x) - br.width() * s / 2, p.y - br.height() * s / 2)
                    t.setZValue(12)
                    t.setAcceptedMouseButtons(Qt.NoButton)
                    t.setData(_ART, "padnummer"); t.setData(_REF, ref); t.setData(_NETZ, p.netz); t.setData(_BASIS, pb)
                    sc.addItem(t)
                    self._items.append(t)
                    self._padnummern.append(t)

            if self.zeige_text:
                t = QGraphicsSimpleTextItem(ref)
                f = QFont(); f.setPixelSize(10); f.setBold(True)
                t.setFont(f)
                t.setBrush(FARBE["text"])
                br = t.boundingRect()
                w, h = abs(bx1 - bx0), abs(by1 - by0)
                hoehe = max(0.7, min(2.2, h * 0.45, w * 0.9 / max(len(ref) * 0.62, 1)))
                s = hoehe / br.height()
                t.setScale(s)
                cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
                t.setPos(self._x(cx) - br.width() * s / 2, cy - br.height() * s / 2)
                hg = QGraphicsRectItem(br.adjusted(-1.5, 0, 1.5, 0), t)
                hg.setBrush(QColor(0, 0, 0, 120)); hg.setPen(Qt.NoPen)
                hg.setFlag(QGraphicsItem.ItemStacksBehindParent, True)
                t.setZValue(20)
                t.setAcceptedMouseButtons(Qt.NoButton)
                t.setData(_ART, "text"); t.setData(_REF, ref); t.setData(_BASIS, basis)
                t.setOpacity(basis)
                sc.addItem(t)
                self._items.append(t)

        # Vias
        for v in pl.vias:
            pfad = QPainterPath()
            pfad.addEllipse(QPointF(v.x, v.y), v.durchmesser / 2, v.durchmesser / 2)
            innen = QPainterPath(); innen.addEllipse(QPointF(v.x, v.y), v.bohrung / 2, v.bohrung / 2)
            pfad = pfad.subtracted(innen)
            it = QGraphicsPathItem(pfad)
            it.setBrush(FARBE["via"]); it.setPen(Qt.NoPen)
            self._neu(it, "via", 10, 1.0, netz=v.netz, tip=f"Durchkontaktierung (Via)\nNetz: {v.netz}")
        sc.setSceneRect(QRectF(x0 - 30, y0 - 30, x1 - x0 + 60, y1 - y0 + 60))
        self._zoom_geaendert()

    # ------------------------------------------------------------------ Maus
    def wheelEvent(self, e):
        d = e.angleDelta().y()
        if not d:
            return
        f = 1.25 ** (d / 120)
        m = self.transform().m11() if self.seite != "unten" else abs(self.transform().m11())
        if (m * f > 400 and f > 1) or (m * f < 1 and f < 1):
            return
        self._auto_fit = False
        self.scale(f, f)
        self._zoom_geaendert()

    def _zoom_geaendert(self):
        m = abs(self.transform().m11())
        an = m > 14
        for t in self._padnummern:
            t.setVisible(an)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._auto_fit:
            self.zeige_ganz()

    def showEvent(self, e):
        super().showEvent(e)
        if self._auto_fit:
            self.zeige_ganz()

    def mousePressEvent(self, e):
        self._druck = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._druck is None or e.button() != Qt.LeftButton:
            return
        if (e.position().toPoint() - self._druck).manhattanLength() > 5:
            self._druck = None
            return
        self._druck = None
        self._klick(self.mapToScene(e.position().toPoint()))

    def _klick(self, pos: QPointF):
        treffer = {}
        for it in self.scene().items(pos):
            art = it.data(_ART)
            if art and art not in treffer:
                treffer[art] = it
        if "pad" in treffer:
            it = treffer["pad"]
            self.pad_geklickt.emit(it.data(_REF), it.data(_PIN))
        elif "via" in treffer:
            self.netz_geklickt.emit(treffer["via"].data(_NETZ))
        elif "bahn" in treffer and treffer["bahn"].opacity() > 0.5:
            self.netz_geklickt.emit(treffer["bahn"].data(_NETZ))
        elif "bauteil" in treffer:
            self.bauteil_geklickt.emit(treffer["bauteil"].data(_REF))
        elif "bahn" in treffer:
            self.netz_geklickt.emit(treffer["bahn"].data(_NETZ))
        elif "flaeche" in treffer and treffer["flaeche"].opacity() > 0.5:
            self.netz_geklickt.emit(treffer["flaeche"].data(_NETZ))
        else:
            self.leer_geklickt.emit()
