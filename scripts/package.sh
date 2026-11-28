#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Builds the frontend and packs the plugin into an installable zip.
# Install via Decky: ⚙ → Plugins → Install from zip file (developer mode).
set -euo pipefail
cd "$(dirname "$0")/.."

npm run build

name="huawei-buds-control"
version="$(node -p "require('./package.json').version")"
out="build/${name}-v${version}.zip"
mkdir -p build
rm -f "$out"
zip -r "$out" plugin.json package.json main.py py_modules dist README.md LICENSE NOTICE \
  -x '*__pycache__*' '*.pyc' 'dist/index.js.map'
echo "Packed: $out"
