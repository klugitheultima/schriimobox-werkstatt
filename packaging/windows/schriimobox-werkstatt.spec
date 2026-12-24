# PyInstaller-Spezifikation (ENTWURF, noch nie gebaut).
# Bauen (auf Windows):  pip install pyinstaller  &&  pyinstaller packaging/windows/schriimobox-werkstatt.spec
# Ergebnis: dist/schriimobox-werkstatt/schriimobox-werkstatt.exe  (Ordner-Variante, startet schneller als --onefile)
from pathlib import Path

wurzel = Path(SPECPATH).parent.parent
src = wurzel / "src"

a = Analysis(
    [str(src / "schriimobox_werkstatt" / "__main__.py")],
    pathex=[str(src)],
    # Paketdaten: Anleitung (HTML) und Icon
    datas=[(str(src / "schriimobox_werkstatt" / "daten"), "schriimobox_werkstatt/daten")],
    # Seiten werden per importlib nachgeladen, PyInstaller sieht sie nicht von selbst
    hiddenimports=[
        "schriimobox_werkstatt.seiten.uebersicht", "schriimobox_werkstatt.seiten.sdkarte",
        "schriimobox_werkstatt.seiten.karten", "schriimobox_werkstatt.seiten.firmware",
        "schriimobox_werkstatt.seiten.platine", "schriimobox_werkstatt.seiten.anleitung",
        "schriimobox_werkstatt.seiten.einstellungen",
        "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    ],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="schriimobox-werkstatt",
    console=False,
    icon=str(wurzel / "packaging" / "windows" / "icon.ico"),   # TODO: aus daten/icon.svg erzeugen
)
coll = COLLECT(exe, a.binaries, a.datas, name="schriimobox-werkstatt")
# TODO: ffmpeg.exe, ffprobe.exe, avrdude.exe (+ avrdude.conf) in den Ordner "werkzeuge" legen,
#       sobald entschieden ist, ob sie mitgeliefert werden (siehe OFFENE-FRAGEN.md).
