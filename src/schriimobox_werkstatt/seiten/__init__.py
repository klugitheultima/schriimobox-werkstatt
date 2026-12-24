"""Seiten der Werkstatt. Jede Seite ist ein Modul mit einer Klasse `Seite(QWidget)`:

    class Seite(QWidget):
        TITEL = "SD-Karte"          # in der Seitenleiste
        SYMBOL = "media-flash"      # Name aus dem Freedesktop-Symbolthema (optional)
        KURZ = "Musik hinzufügen, aufbereiten, auf die Karte schreiben"
        def __init__(self, fenster): ...   # fenster = Hauptfenster (fenster.status(text))
        def betreten(self): ...            # optional: wird beim Anzeigen aufgerufen
        def verlassen(self): ...           # optional: wird beim Wegklicken aufgerufen
"""
REIHENFOLGE = [
    "uebersicht",
    "sdkarte",
    "karten",
    "firmware",
    "platine",
    "anleitung",
    "einstellungen",
]
