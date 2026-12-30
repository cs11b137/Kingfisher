#!/bin/bash
set -eu
cd "$(dirname "$0")"
app="${CAGEDESK_APP:-$HOME/Applications/CageDesk.app}"
if [ -n "${CAGEDESK_PROFILE:-}" ] && { [ -z "${CAGEDESK_APP:-}" ] || [ -e "$app" ] || [ -L "$app" ]; }; then
    echo '环境专用版需要全新的 CAGEDESK_APP 输出路径。' >&2
    exit 1
fi
if [ -f "$app/Contents/Resources/GoldCage.json" ]; then
    echo '请勿覆盖环境专用版。' >&2
    exit 1
fi
mkdir -p "$app/Contents/"{Resources,MacOS} CageDesk.iconset
swiftc -target arm64-apple-macos14.0 main.swift Drop.swift Paste.swift PasteTarget.swift Projects.swift -o CageDesk
swift icon.swift
iconutil -c icns CageDesk.iconset -o "$app/Contents/Resources/CageDesk.icns"
cp paste.py drop.py portable.py "$app/Contents/Resources/"
cp Info.plist "$app/Contents/"
if [ -n "${CAGEDESK_PROFILE:-}" ]; then
    scope=$(python3 -c 'import json,re,sys; s=json.load(open(sys.argv[1]))["environment"]; sys.exit(1) if not re.fullmatch("[a-f0-9]{32}",s) else print(s)' "$CAGEDESK_PROFILE")
    /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier local.cagedesk.kit.$scope" "$app/Contents/Info.plist"
    cp "$CAGEDESK_PROFILE" "$app/Contents/Resources/GoldCage.json"
    cp scoped_projects.py "$app/Contents/Resources/projects.py"
else
    cp projects.py legacy_routes.json "$app/Contents/Resources/"
fi
mv CageDesk "$app/Contents/MacOS/"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
