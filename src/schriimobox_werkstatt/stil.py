"""Gemeinsames Aussehen + Symbole + kleine Bausteine für alle Seiten.

Leitfarbe ist Bambusgrün. Alle Farben stehen in FARBEN; andere Module (auch die
HTML-Ansichten) holen sie von hier. Das Aussehen ist bewusst unabhängig vom
System-Thema (Fusion-Stil + eigene Palette), damit es überall gleich aussieht.
"""
from __future__ import annotations
from functools import lru_cache
from importlib import resources

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

FARBEN = {
    # Leitfarben
    "bambus": "#8fc13a",        # Hauptfarbe (Knöpfe, Auswahl, Akzente)
    "bambus_hell": "#a6d63c",   # Bambus auf dunklem Grund (Logo in der Seitenleiste)
    "bambus_hover": "#9dcc4a",
    "bambus_druck": "#7cab2e",
    "dunkel": "#24451a",        # Dunkelgrün (Seitenleiste, Überschriften)
    "dunkel_hover": "#2f5622",
    "moos": "#5a8f29",          # Moosgrün (Links, Fokus, Text auf Hell)
    "flaeche": "#eef6e2",       # helle grüne Fläche (Hover, Kopfzeilen)
    "flaeche_stark": "#ddeec4", # Auswahl in Listen
    "grund": "#f5f8ef",         # Seitenhintergrund
    "weiss": "#ffffff",         # Karten, Eingabefelder
    "zebra": "#f7faf2",
    "rahmen": "#d7e3c6",
    "rahmen_stark": "#b9cc9c",
    "text": "#1d2418",
    "text_leise": "#5f6b56",
    "text_aus": "#9aa392",
    "auf_bambus": "#16260d",    # Text auf Bambus
    "leiste_text": "#d9e8c4",   # Text in der Seitenleiste
    # Tastenfarben der Box
    "rot": "#e5383b",
    "gruen": "#21b357",
    "blau": "#2f7fe6",
    # Zustände
    "erfolg": "#2e8540",
    "erfolg_flaeche": "#e3f4e1",
    "warnung": "#b7791f",
    "warnung_flaeche": "#fff4d6",
    "warnung_rahmen": "#e9c46a",
    "fehler": "#c62828",
    "fehler_flaeche": "#fdeaea",
    "info": "#2f6fb8",
}
F = FARBEN

# Rückwärtskompatibel
GRUEN = F["bambus"]
DUNKEL = F["dunkel"]

SCHRIFT = ["Ubuntu Sans", "Ubuntu", "Noto Sans", "Segoe UI", "Cantarell", "DejaVu Sans"]

STIL = f"""
QMainWindow, QStackedWidget > QWidget {{ background: {F['grund']}; }}
QWidget {{ color: {F['text']}; }}
QToolTip {{ background: {F['dunkel']}; color: #f2f8e8; border: none; padding: 6px 8px; border-radius: 6px; }}

/* ---------- Seitenleiste ---------- */
QFrame#leiste {{ background: {F['dunkel']}; }}
QFrame#leiste QLabel {{ color: {F['leiste_text']}; background: transparent; }}
QLabel#leiste_version {{ color: #8fa77a; font-size: 11px; }}
QListWidget#seitenleiste {{ background: transparent; color: {F['leiste_text']}; border: none;
    font-size: 14px; outline: 0; }}
QListWidget#seitenleiste::item {{ padding: 9px 12px; margin: 2px 12px; border-radius: 10px; }}
QListWidget#seitenleiste::item:hover {{ background: {F['dunkel_hover']}; color: #ffffff; }}
QListWidget#seitenleiste::item:selected {{ background: {F['bambus']}; color: {F['auf_bambus']}; font-weight: 600; }}

/* ---------- Texte mit Rollen ---------- */
QLabel[rolle="titel"] {{ font-size: 26px; font-weight: 700; color: {F['dunkel']}; }}
QLabel[rolle="untertitel"] {{ font-size: 16px; font-weight: 600; color: {F['dunkel']}; }}
QLabel[rolle="hinweis"] {{ color: {F['text_leise']}; }}
QLabel[rolle="erfolg"] {{ color: {F['erfolg']}; }}
QLabel[rolle="fehler"] {{ color: {F['fehler']}; }}
QLabel[rolle="warnung"] {{ color: {F['warnung']}; }}
QLabel[rolle="seitensymbol"] {{ background: {F['flaeche']}; border: 1px solid {F['rahmen']}; border-radius: 14px; }}

/* ---------- Karten ---------- */
QFrame[rolle="karte"] {{ border: 1px solid {F['rahmen']}; border-radius: 14px; background: {F['weiss']}; }}
QFrame[rolle="karte"] QLabel {{ border: none; background: transparent; }}
QFrame[rolle="kachel"] {{ border: 1px solid {F['rahmen']}; border-radius: 16px; background: {F['weiss']}; }}
QFrame[rolle="kachel"]:hover {{ border: 1px solid {F['bambus']}; background: #fbfdf7; }}
QFrame[rolle="kachel"] QLabel {{ border: none; background: transparent; }}
QFrame[rolle="karte_hinweis"] {{ border: 1px solid {F['warnung_rahmen']}; border-radius: 14px; background: {F['warnung_flaeche']}; }}
QFrame[rolle="karte_hinweis"] QLabel {{ border: none; background: transparent; }}

QGroupBox {{ background: {F['weiss']}; border: 1px solid {F['rahmen']}; border-radius: 12px;
    margin-top: 24px; padding: 4px 8px 6px 8px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 4px; top: 0px;
    padding: 0 4px; color: {F['dunkel']}; font-size: 13px; font-weight: 700; }}
QGroupBox QLabel, QGroupBox QCheckBox, QGroupBox QRadioButton {{ font-weight: normal; }}

/* ---------- Knöpfe ---------- */
QPushButton, QToolButton {{ background: {F['weiss']}; color: {F['text']}; border: 1px solid {F['rahmen_stark']};
    border-radius: 8px; padding: 5px 10px; min-height: 18px; }}
QPushButton:hover, QToolButton:hover {{ background: {F['flaeche']}; border-color: {F['moos']}; }}
QPushButton:pressed, QToolButton:pressed, QToolButton:checked {{ background: {F['flaeche_stark']}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {F['moos']}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {F['text_aus']}; background: #f3f5ef; border-color: #e2e8d9; }}
QPushButton::menu-indicator {{ subcontrol-position: right center; right: 6px; }}
QPushButton[rolle="haupt"] {{ background: {F['bambus']}; color: {F['auf_bambus']}; font-weight: 700;
    border: 1px solid {F['bambus_druck']}; padding: 6px 16px; }}
QPushButton[rolle="haupt"]:hover {{ background: {F['bambus_hover']}; }}
QPushButton[rolle="haupt"]:pressed {{ background: {F['bambus_druck']}; }}
QPushButton[rolle="haupt"]:disabled {{ background: #d6e3c2; color: #7d8a70; border-color: #c9d8b4; }}
QPushButton[rolle="gefahr"] {{ background: {F['rot']}; color: white; font-weight: 700; border: 1px solid #c42d30; padding: 6px 16px; }}
QPushButton[rolle="gefahr"]:hover {{ background: #ec4f52; }}
QPushButton[rolle="gefahr"]:pressed {{ background: #c42d30; }}
QPushButton[rolle="gefahr"]:disabled {{ background: #f0c4c5; color: #fff; border-color: #f0c4c5; }}
QPushButton[rolle="leise"] {{ background: transparent; border: 1px solid transparent; color: {F['moos']}; font-weight: 600; }}
QPushButton[rolle="leise"]:hover {{ background: {F['flaeche']}; }}

/* ---------- Reiter ---------- */
QTabWidget::pane {{ border: none; border-top: 1px solid {F['rahmen']}; background: transparent; top: -1px; padding-top: 8px; }}
QTabWidget::tab-bar {{ left: 0px; }}
QTabBar {{ qproperty-drawBase: 0; background: transparent; }}
QTabBar::tab {{ background: transparent; color: {F['text_leise']}; padding: 8px 16px 9px 16px; margin-right: 2px;
    border: none; border-bottom: 3px solid transparent; font-weight: 600; }}
QTabBar::tab:hover {{ color: {F['dunkel']}; border-bottom-color: {F['rahmen_stark']}; }}
QTabBar::tab:selected {{ color: {F['dunkel']}; border-bottom: 3px solid {F['bambus']}; }}
QTabBar::close-button {{ subcontrol-position: right; }}

/* ---------- Listen, Tabellen, Bäume ---------- */
QTableView, QTreeView, QListView {{ background: {F['weiss']}; alternate-background-color: {F['zebra']};
    border: 1px solid {F['rahmen']}; border-radius: 10px; gridline-color: #e9efe0;
    selection-background-color: {F['flaeche_stark']}; selection-color: {F['text']}; outline: 0; }}
QTableView::item, QTreeView::item, QListView::item {{ padding: 1px 4px; }}
QAbstractItemView::indicator {{ width: 15px; height: 15px; border: 1.5px solid {F['rahmen_stark']}; border-radius: 4px; background: {F['weiss']}; }}
QAbstractItemView::indicator:checked {{ background: {F['bambus']}; border-color: {F['bambus_druck']}; image: url(%HAKEN%); }}
QAbstractItemView::indicator:indeterminate {{ background: {F['flaeche_stark']}; border-color: {F['bambus_druck']}; }}
QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{ background: {F['flaeche']}; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{
    background: {F['flaeche_stark']}; color: {F['text']}; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: {F['flaeche']}; color: {F['dunkel']}; font-weight: 700; border: none;
    border-bottom: 1px solid {F['rahmen']}; border-right: 1px solid #e3ecd6; padding: 5px 6px; }}
QTableCornerButton::section {{ background: {F['flaeche']}; border: none; }}

/* ---------- Eingaben ---------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser, QDateEdit {{
    background: {F['weiss']}; border: 1px solid {F['rahmen_stark']}; border-radius: 8px;
    padding: 4px 8px; selection-background-color: {F['bambus']}; selection-color: {F['auf_bambus']}; }}
QPlainTextEdit, QTextEdit, QTextBrowser {{ border-color: {F['rahmen']}; border-radius: 10px; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {F['moos']}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ background: #f3f5ef; color: {F['text_aus']}; }}
QLineEdit:read-only {{ background: #f8faf4; }}
QComboBox {{ padding-right: 22px; }}
QComboBox:hover {{ border-color: {F['moos']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ border: 1px solid {F['rahmen']}; border-radius: 6px; background: {F['weiss']};
    selection-background-color: {F['flaeche_stark']}; selection-color: {F['text']}; padding: 2px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: none; width: 16px; }}

QCheckBox, QRadioButton {{ spacing: 7px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator {{ border: 1.5px solid {F['rahmen_stark']}; border-radius: 5px; background: {F['weiss']}; }}
QCheckBox::indicator:hover {{ border-color: {F['moos']}; }}
QCheckBox::indicator:checked {{ background: {F['bambus']}; border-color: {F['bambus_druck']}; image: url(%HAKEN%); }}
QCheckBox::indicator:disabled {{ background: #eef1e9; border-color: #dbe2d0; }}
QRadioButton::indicator {{ border: 1.5px solid {F['rahmen_stark']}; border-radius: 9px; background: {F['weiss']}; }}
QRadioButton::indicator:checked {{ background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
    stop:0 {F['dunkel']}, stop:0.45 {F['dunkel']}, stop:0.55 {F['bambus']}, stop:1 {F['bambus']}); border-color: {F['bambus_druck']}; }}

QProgressBar {{ background: {F['flaeche']}; border: none; border-radius: 7px; min-height: 14px; max-height: 14px;
    text-align: center; color: {F['dunkel']}; font-size: 11px; font-weight: 600; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {F['bambus']}, stop:1 {F['moos']});
    border-radius: 7px; }}

QSlider::groove:horizontal {{ height: 6px; background: {F['flaeche_stark']}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {F['bambus']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {F['weiss']}; border: 2px solid {F['moos']}; width: 14px; margin: -6px 0; border-radius: 9px; }}

/* ---------- Scrollbalken: schlank ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #c8d6b4; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:horizontal {{ background: #c8d6b4; border-radius: 3px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {F['moos']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {F['flaeche_stark']}; }}
QStatusBar {{ background: {F['weiss']}; color: {F['text_leise']}; border-top: 1px solid {F['rahmen']}; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background: {F['weiss']}; border: 1px solid {F['rahmen']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {F['flaeche_stark']}; color: {F['text']}; }}
QMenu::separator {{ height: 1px; background: {F['rahmen']}; margin: 4px 8px; }}
QDialog, QMessageBox {{ background: {F['grund']}; }}
"""

# Farben für Status-Ampeln (z. B. Startseite, SD-Karte)
AMPEL = {"gruen": F["erfolg"], "gelb": "#e0a800", "rot": F["fehler"], "": "#c2c9b8"}


def _daten(*teile):
    return resources.files(__package__).joinpath("daten", *teile)


@lru_cache(maxsize=None)
def _svg_text(*teile) -> str:
    try:
        p = _daten(*teile)
        return p.read_text(encoding="utf-8") if p.is_file() else ""
    except Exception:
        return ""


def svg_pixmap(teile: tuple, breite: int, hoehe: int, farbe: str | None = None) -> QPixmap:
    """SVG aus daten/ in ein Pixmap malen, „currentColor“ bzw. Logogrün durch farbe ersetzt."""
    from PySide6.QtSvg import QSvgRenderer
    text = _svg_text(*teile)
    if farbe:
        text = text.replace("currentColor", farbe).replace("#24451a", farbe)
    from PySide6.QtGui import QGuiApplication
    dpr = 2.0
    app = QGuiApplication.instance()
    if app is not None:
        try:
            dpr = max(2.0, app.devicePixelRatio())
        except Exception:
            pass
    pm = QPixmap(int(breite * dpr), int(hoehe * dpr)); pm.fill(Qt.transparent)
    r = QSvgRenderer(QByteArray(text.encode("utf-8")))
    if r.isValid():
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        r.render(p, QRectF(0, 0, pm.width(), pm.height())); p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def logo(hoehe: int, farbe: str | None = None) -> QPixmap:
    """Das Schriimo-Logo (Schriftzug) in gewünschter Höhe und Farbe."""
    return svg_pixmap(("logo.svg",), round(hoehe * 483.28 / 101.59), hoehe, farbe)


def symbol(name: str, farbe: str | None = None, aktiv_farbe: str | None = None) -> QIcon:
    """Eigenes Strich-Symbol aus daten/icons (Rückfall: Systemthema).

    farbe: Strichfarbe; aktiv_farbe: Farbe, wenn der Eintrag ausgewählt ist."""
    if name == "app":
        try:
            p = _daten("icon.svg")
            if p.is_file():
                return QIcon(str(p))
        except Exception:
            pass
    if _svg_text("icons", f"{name}.svg"):
        ic = QIcon()
        for groesse in (16, 20, 24, 32, 48):
            ic.addPixmap(svg_pixmap(("icons", f"{name}.svg"), groesse, groesse, farbe or F["dunkel"]), QIcon.Normal)
            ic.addPixmap(svg_pixmap(("icons", f"{name}.svg"), groesse, groesse, aktiv_farbe or farbe or F["dunkel"]),
                         QIcon.Selected)
        return ic
    return QIcon.fromTheme(name or "folder")


def _haken_datei() -> str:
    """Häkchen für Checkboxen als Datei (QSS braucht einen Pfad)."""
    import tempfile, os
    pfad = os.path.join(tempfile.gettempdir(), "schriimobox-werkstatt-haken.svg")
    try:
        inhalt = _svg_text("icons", "haken.svg").replace("currentColor", F["auf_bambus"]).replace(
            'stroke-width="1.8"', 'stroke-width="3"')
        if not os.path.exists(pfad) or open(pfad, encoding="utf-8").read() != inhalt:
            with open(pfad, "w", encoding="utf-8") as d:
                d.write(inhalt)
    except Exception:
        return ""
    return pfad.replace("\\", "/")


def stylesheet() -> str:
    return STIL.replace("%HAKEN%", _haken_datei())


def einrichten(app) -> None:
    """Fusion-Stil, helle grüne Palette, Schrift und Stylesheet für die ganze Anwendung."""
    app.setStyle("Fusion")
    pal = QPalette()
    c = QColor
    pal.setColor(QPalette.Window, c(F["grund"]))
    pal.setColor(QPalette.WindowText, c(F["text"]))
    pal.setColor(QPalette.Base, c(F["weiss"]))
    pal.setColor(QPalette.AlternateBase, c(F["zebra"]))
    pal.setColor(QPalette.Text, c(F["text"]))
    pal.setColor(QPalette.Button, c(F["weiss"]))
    pal.setColor(QPalette.ButtonText, c(F["text"]))
    pal.setColor(QPalette.Highlight, c(F["bambus"]))
    pal.setColor(QPalette.HighlightedText, c(F["auf_bambus"]))
    pal.setColor(QPalette.ToolTipBase, c(F["dunkel"]))
    pal.setColor(QPalette.ToolTipText, c("#f2f8e8"))
    pal.setColor(QPalette.Link, c(F["moos"]))
    pal.setColor(QPalette.LinkVisited, c(F["dunkel"]))
    pal.setColor(QPalette.PlaceholderText, c(F["text_aus"]))
    pal.setColor(QPalette.Mid, c(F["rahmen"]))
    pal.setColor(QPalette.Midlight, c(F["flaeche"]))
    pal.setColor(QPalette.Light, c(F["weiss"]))
    pal.setColor(QPalette.Dark, c(F["rahmen_stark"]))
    for rolle in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, rolle, c(F["text_aus"]))
    app.setPalette(pal)
    f = QFont(app.font())
    try:
        f.setFamilies(SCHRIFT)
    except Exception:
        f.setFamily(SCHRIFT[0])
    if f.pointSizeF() < 10:
        f.setPointSizeF(10)
    app.setFont(f)
    app.setStyleSheet(stylesheet())


def titel(text: str, hinweis: str = "", symbol_name: str = "") -> QWidget:
    """Seitenkopf: großer Titel, Untertitel, optional Symbol links."""
    w = QWidget(); w.setObjectName("seitenkopf")
    h = QHBoxLayout(w); h.setContentsMargins(0, 2, 0, 10); h.setSpacing(16)
    s = QLabel(); s.setObjectName("seitensymbol"); s.setProperty("rolle", "seitensymbol")
    s.setFixedSize(52, 52); s.setAlignment(Qt.AlignCenter)
    h.addWidget(s, 0, Qt.AlignTop)
    s.setVisible(False)
    if symbol_name:
        kopf_symbol(w, symbol_name)
    v = QVBoxLayout(); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(3)
    t = QLabel(text); t.setProperty("rolle", "titel"); v.addWidget(t)
    if hinweis:
        hl = QLabel(hinweis); hl.setProperty("rolle", "hinweis"); hl.setWordWrap(True)
        hl.setStyleSheet("font-size: 13px;"); v.addWidget(hl)
    h.addLayout(v, 1)
    return w


def kopf_symbol(kopf: QWidget, symbol_name: str) -> None:
    """Symbol in einen Seitenkopf (aus titel()) setzen. Das Hauptfenster macht das für jede Seite."""
    s = kopf.findChild(QLabel, "seitensymbol")
    if s is not None and symbol_name:
        s.setPixmap(symbol(symbol_name, F["moos"]).pixmap(QSize(28, 28)))
        s.setVisible(True)


def farbig(text: str, art: str = "fehler") -> str:
    """Rich-Text in Zustandsfarbe (art: erfolg / fehler / warnung / leise)."""
    farbe = {"erfolg": F["erfolg"], "fehler": F["fehler"], "warnung": F["warnung"],
             "leise": F["text_leise"]}.get(art, art)
    return f"<span style='color:{farbe}'>{text}</span>"


def frage(parent, titel_: str, text: str, gefaehrlich: bool = False) -> bool:
    """Ja/Nein-Frage. gefaehrlich=True: „Nein“ ist vorausgewählt."""
    std = QMessageBox.No if gefaehrlich else QMessageBox.Yes
    return QMessageBox.question(parent, titel_, text, QMessageBox.Yes | QMessageBox.No, std) == QMessageBox.Yes


def fehler(parent, text: str):
    QMessageBox.warning(parent, "Hinweis", text)
