#!/usr/bin/env bash
# Entfernt die Werkstatt wieder. Deine Einstellungen und dein Projektordner bleiben.
set -euo pipefail
DATEN="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -rf "$DATEN/schriimobox-werkstatt/venv"
rm -f "$HOME/.local/bin/schriimobox-werkstatt" \
      "$DATEN/applications/schriimobox-werkstatt.desktop" \
      "$DATEN/icons/hicolor/scalable/apps/schriimobox-werkstatt.svg"
rmdir "$DATEN/schriimobox-werkstatt" 2>/dev/null || true
echo "Werkstatt entfernt."
echo "Zwischenspeicher/Firmware-Klon liegen ggf. noch in $DATEN/schriimobox-werkstatt, Einstellungen in ~/.config/schriimobox-werkstatt (bei Bedarf selbst löschen)."
