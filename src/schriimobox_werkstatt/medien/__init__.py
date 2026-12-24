"""Logik rund um die SD-Karte (ohne Qt, damit sie sich testen lässt).

    plan        – plan.json lesen/sichern, Ordnerübersicht der SD-Quelle
    analyse     – Audiodateien mit ffprobe/ffmpeg untersuchen, Ampel
    umwandeln   – Zielformat und Aufbereiten wie aufbereiten.sh
    zwischenspeicher – neue Inhalte sammeln, ordnen, in die SD-Quelle übernehmen
    karte       – SD-Karten finden, formatieren, in fester Reihenfolge beschreiben

Harte Regel überall: Bestehende Ordner- und Dateinummern werden nie verschoben
oder umnummeriert, Lücken und leere Ordner bleiben erhalten (bedruckte
RFID-Karten hängen daran). Es wird nur hinten angehängt.
"""
