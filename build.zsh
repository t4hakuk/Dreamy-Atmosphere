#!/bin/zsh
set -euo pipefail
root=${0:A:h}
src=$root/Sources
app=${1:?Specify the destination .app bundle}
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cat > "$app/Contents/Info.plist" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.dreamy.atmosphere</string>
<key>CFBundleName</key><string>Dreamy Atmosphere</string>
<key>CFBundleExecutable</key><string>DreamyAtmosphere</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.2.4</string>
<key>CFBundleVersion</key><string>16</string>
<key>CFBundleIconFile</key><string>AppIcon.icns</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSDocumentsFolderUsageDescription</key><string>Use the installed Depth Anything model and photos you select.</string>
</dict></plist>
XML
cache=${DREAMY_BUILD_CACHE:-$(mktemp -d)}
mkdir -p "$cache"
icon_work=$(mktemp -d)
trap 'rm -rf -- "$icon_work"' EXIT
xcrun swiftc -module-cache-path "$cache" "$root/Artwork/AppIcon.swift" -o "$icon_work/draw-icon"
"$icon_work/draw-icon" "$app/Contents/Resources/AppIcon.icns"
xcrun swiftc -module-cache-path "$cache" -parse-as-library -O -target arm64-apple-macos14.0 "$src/Dreamy.swift" -o "$app/Contents/MacOS/DreamyAtmosphere"
cp "$src"/*.py "$app/Contents/Resources/"
codesign --force --sign - "$app"
