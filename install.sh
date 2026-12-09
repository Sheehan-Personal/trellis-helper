#!/bin/zsh
# Link trellis-dock into ~/.local/bin. Its watcher runs from iTerm (see the ~/.zshrc line in README),
# which already has Accessibility, so there is nothing to grant.
# The retired Swift helper is no longer built; to build it: swiftc -O -o ~/.local/bin/trellis-helper main.swift
set -euo pipefail
cd "${0:a:h}"
chmod +x trellis-dock.py
ln -sf "$PWD/trellis-dock.py" ~/.local/bin/trellis-dock
echo "linked ~/.local/bin/trellis-dock -> $PWD/trellis-dock.py"
