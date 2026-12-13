#!/bin/bash
# Foundation/Combine-modelltester med Command Line Tools; verken Xcode eller iOS-SDK trengs.
set -euo pipefail

if [[ "$(uname -s)" != Darwin ]]; then
    echo "Kjør modelltesten på Mac med Apples Command Line Tools installert." >&2
    exit 1
fi
if ! command -v xcrun >/dev/null 2>&1; then
    echo "Installer Apples Command Line Tools før modelltesten kjøres." >&2
    exit 1
fi

modell_prosjekt="$(cd "$(dirname "$0")" && pwd)"
modell_bygg="$(mktemp -d "${TMPDIR:-/tmp}/treningsdagbok-modell.XXXXXX")"
trap 'rm -rf "$modell_bygg"' EXIT

xcrun --sdk macosx swiftc -swift-version 5 -parse-as-library \
    -module-cache-path "$modell_bygg/module-cache" \
    "$modell_prosjekt/Treningsdagbok/Workout.swift" \
    "$modell_prosjekt/Treningsdagbok/DiaryStore.swift" \
    "$modell_prosjekt/Tests/ModelSmoke.swift" \
    -o "$modell_bygg/ModelSmoke"
"$modell_bygg/ModelSmoke"
