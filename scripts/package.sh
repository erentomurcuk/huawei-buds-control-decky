#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
# Builds the frontend and packs the plugin into an installable zip.
#
# The zip mirrors what the plugin store CI bundles: the files git tracks
# (minus src/, which the CI's rsync drops) plus the freshly built dist/.
# Untracked working-tree files never leak into the package. Install via
# Decky: Plugins -> install from zip file (requires the developer-mode
# toggle).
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
git ls-files -z -- . ':(exclude)src' | tar --null -cf - -T - | tar -C "$staging" -xf -
cp -r dist "$staging/dist"
( cd build && zip -r "${name}-v${version}.zip" "$name" >/dev/null )
rm -rf "$staging"
echo "Packed: $out"
