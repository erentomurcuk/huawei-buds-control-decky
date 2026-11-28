#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Builds the frontend and packs the plugin into an installable zip.
#
# The zip mirrors what the plugin store CI bundles: the whole repository
# except src/, node_modules/ and __pycache__/, with the built dist/
# included. Install via Decky: Plugins -> install from zip file
# (requires the developer-mode toggle).
set -euo pipefail
cd "$(dirname "$0")/.."

pnpm run build

name="huawei-buds-control"
version="$(node -p "require('./package.json').version")"
out="build/${name}-v${version}.zip"
staging="build/${name}"
mkdir -p build
rm -f "$out"
rm -rf "$staging"
mkdir -p "$staging"
tar -c \
  --exclude=./.git --exclude=./build --exclude=./node_modules \
  --exclude=./src --exclude='__pycache__' \
  . | tar -C "$staging" -x
( cd build && zip -r "${name}-v${version}.zip" "$name" >/dev/null )
rm -rf "$staging"
echo "Packed: $out"
