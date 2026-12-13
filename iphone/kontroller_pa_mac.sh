#!/bin/bash
# Bygg for en generell iOS-simulator. Krever Xcode på Mac; ingen signering.
set -euo pipefail

if [[ "$(uname -s)" != Darwin ]]; then
    echo "Kjør dette skriptet på Mac med Xcode installert." >&2
    exit 1
fi
if ! command -v xcodebuild >/dev/null 2>&1; then
    echo "Installer og åpne Xcode før kontrollen kjøres." >&2
    exit 1
fi

prosjektmappe="$(cd "$(dirname "$0")" && pwd)"
byggmappe="$(mktemp -d "${TMPDIR:-/tmp}/treningsdagbok-ios.XXXXXX")"
trap 'rm -rf "$byggmappe"' EXIT

xcodebuild -version
xcrun --sdk iphonesimulator --show-sdk-version
plutil -lint "$prosjektmappe/Treningsdagbok/Info.plist"
plutil -lint "$prosjektmappe/Treningsdagbok.xcodeproj/project.pbxproj"
xcodebuild \
    -project "$prosjektmappe/Treningsdagbok.xcodeproj" \
    -scheme Treningsdagbok \
    -configuration Debug \
    -destination 'generic/platform=iOS Simulator' \
    -derivedDataPath "$byggmappe" \
    CODE_SIGNING_ALLOWED=NO \
    build

echo "Simulatorbygget lyktes. Åpne prosjektet i Xcode for å kjøre og prøve appen."
