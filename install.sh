#!/usr/bin/env bash
# Installiert die Schriimobox-Werkstatt für den aktuellen Benutzer (ohne root).
#   ./install.sh                  Werkstatt installieren
#   ./install.sh --mit-platformio zusätzlich PlatformIO (Firmware bauen) per pipx
set -euo pipefail

HIER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATEN="${XDG_DATA_HOME:-$HOME/.local/share}"
APPDIR="$DATEN/schriimobox-werkstatt"
VENV="$APPDIR/venv"
BIN="$HOME/.local/bin"
STARTER="$BIN/schriimobox-werkstatt"
MIT_PIO=0
for a in "$@"; do
  case "$a" in
    --mit-platformio) MIT_PIO=1 ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $a" >&2; exit 2 ;;
  esac
done

command -v python3 >/dev/null || { echo "Python 3 fehlt (sudo apt install python3 python3-venv)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' \
  || { echo "Python 3.10 oder neuer wird gebraucht."; exit 1; }

echo "==> Python-Umgebung anlegen: $VENV"
mkdir -p "$APPDIR" "$BIN"
if ! python3 -m venv "$VENV"; then
  echo "venv konnte nicht angelegt werden. Auf Debian/Ubuntu: sudo apt install python3-venv" >&2
  exit 1
fi
"$VENV/bin/pip" install --quiet --upgrade pip
echo "==> Werkstatt installieren (lädt PySide6, das dauert etwas) ..."
"$VENV/bin/pip" install --quiet "$HIER"

echo "==> Starter: $STARTER"
cat > "$STARTER" <<EOF
#!/usr/bin/env bash
exec "$VENV/bin/schriimobox-werkstatt" "\$@"
EOF
chmod +x "$STARTER"

echo "==> Menüeintrag und Symbol"
ICONS="$DATEN/icons/hicolor/scalable/apps"
APPS="$DATEN/applications"
mkdir -p "$ICONS" "$APPS"
cp "$HIER/src/schriimobox_werkstatt/daten/icon.svg" "$ICONS/schriimobox-werkstatt.svg"
sed "s|@EXEC@|$STARTER|" "$HIER/packaging/schriimobox-werkstatt.desktop" > "$APPS/schriimobox-werkstatt.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$DATEN/icons/hicolor" 2>/dev/null || true

if [ "$MIT_PIO" = 1 ]; then
  echo "==> PlatformIO installieren"
  if command -v pipx >/dev/null; then
    pipx install platformio || echo "(PlatformIO ist vielleicht schon installiert)"
  else
    echo "pipx fehlt. Auf Debian/Ubuntu: sudo apt install pipx && pipx ensurepath, dann erneut mit --mit-platformio" >&2
  fi
fi

echo
echo "==> Prüfe Hilfsprogramme"
fehlt=()
for p in ffmpeg avrdude udisksctl mkfs.vfat sfdisk pkexec git; do
  command -v "$p" >/dev/null || [ -x "/usr/sbin/$p" ] || [ -x "/sbin/$p" ] || fehlt+=("$p")
done
command -v pio >/dev/null || [ -x "$HOME/.local/bin/pio" ] || [ -x "$HOME/.platformio/penv/bin/pio" ] \
  || echo "  (PlatformIO fehlt: nur zum Firmware-Bauen nötig. ./install.sh --mit-platformio)"
if [ "${#fehlt[@]}" -gt 0 ]; then
  echo "Es fehlen: ${fehlt[*]}"
  echo "Auf Debian/Ubuntu installieren mit:"
  echo "  sudo apt install ffmpeg avrdude udisks2 dosfstools fdisk pkexec git"
else
  echo "Alles Nötige ist vorhanden."
fi

if ! id -nG | tr ' ' '\n' | grep -qx dialout; then
  echo
  echo "Hinweis: Zum Flashen des Nano muss dein Benutzer in der Gruppe 'dialout' sein:"
  echo "  sudo usermod -aG dialout \$USER   (danach ab- und wieder anmelden)"
fi
case ":$PATH:" in *":$BIN:"*) ;; *) echo; echo "Hinweis: $BIN ist nicht im PATH. Das Menü-Symbol funktioniert trotzdem." ;; esac
echo
echo "Fertig. Starten: Menü 'Schriimobox-Werkstatt' oder im Terminal: schriimobox-werkstatt"
