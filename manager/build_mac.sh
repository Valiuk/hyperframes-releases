#!/bin/sh
# Збирає «Hyperframes Manager.app» на Mac. Потрібен Python 3.10+ (python3).
set -e
cd "$(dirname "$0")"
python3 -m venv .venv-mac
. .venv-mac/bin/activate
python -m pip install -U pip >/dev/null
python -m pip install -U pywebview pyinstaller
python -m PyInstaller --noconfirm --clean --windowed --name "Hyperframes Manager" \
  --icon icon.icns --osx-bundle-identifier com.hyperframes.manager \
  --add-data "ui.html:." --add-data "icon.png:." --hidden-import hfm_core app.py
echo "Готово: $(pwd)/dist/Hyperframes Manager.app"
