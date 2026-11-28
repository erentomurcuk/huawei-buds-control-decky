#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Builds the frontend and packs the plugin into an installable zip.
#
# The zip layout follows the decky-plugin-template contract: a single
# huawei-buds-control/ directory at the archive root holding plugin.json,
# main.py, dist/, package.json and py_modules/. Install via Decky:
# Plugins -> install from zip file (requires the developer-mode toggle).
set -euo pipefail
cd "$(dirname "$0")/.."

npm run build

name="huawei-buds-control"
version="$(node -p "require('./package.json').version")"
out="build/${name}-v${version}.zip"
staging="build/${name}"
mkdir -p build
rm -f "$out"
rm -rf "$staging"
mkdir -p "$staging"
cp -r plugin.json package.json main.py py_modules dist README.md LICENSE NOTICE "$staging/"
find "$staging" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
rm -f "$staging/dist/index.js.map"
( cd build && zip -r "${name}-v${version}.zip" "$name" >/dev/null )
rm -rf "$staging"
echo "Packed: $out"
