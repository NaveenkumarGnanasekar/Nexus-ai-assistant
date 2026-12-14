#!/usr/bin/env bash
set -e
rm -f "$HOME/.config/autostart/nexus.desktop" "$HOME/.local/share/applications/nexus.desktop" "$HOME/.local/bin/nexus"
echo "Removed launcher + autostart. Your data stays in ~/.local/share/nexus-assistant, ~/.config/nexus-assistant and ~/NEXUS (delete manually if you want)."
