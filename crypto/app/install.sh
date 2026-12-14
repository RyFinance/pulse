#!/bin/sh
set -eu
source_dir="$(cd "$(dirname "$0")" && pwd)"
project_dir="$(dirname "$source_dir")"
temp_dir="$(mktemp -d "${TMPDIR:-/tmp}/keyframe.XXXXXX")"
trap 'rm -rf "$temp_dir"' EXIT
bundle="$temp_dir/Keyframe.app"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources" "$temp_dir/AppIcon.iconset"
swiftc -O "$source_dir/Keyframe.swift" -o "$bundle/Contents/MacOS/Keyframe"
cp "$project_dir/docs/icon.png" "$temp_dir/icon.png"
python_bin="${KEYFRAME_PYTHON:-$(command -v python3)}"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$temp_dir/icon.png" --out "$temp_dir/AppIcon.iconset/icon_${size}x${size}.png" >/dev/null
    sips -z "$((size*2))" "$((size*2))" "$temp_dir/icon.png" --out "$temp_dir/AppIcon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$temp_dir/AppIcon.iconset" -o "$bundle/Contents/Resources/AppIcon.icns"
/usr/bin/python3 - "$bundle" "$project_dir" "$python_bin" <<'PY'
import plistlib
import sys
from pathlib import Path

with (Path(sys.argv[1]) / "Contents/Info.plist").open("wb") as f:
    plistlib.dump(dict(
        CFBundleIdentifier="com.rytty.keyframe",
        CFBundleExecutable="Keyframe",
        CFBundleName="Keyframe",
        CFBundleDisplayName="Keyframe",
        CFBundlePackageType="APPL",
        CFBundleIconFile="AppIcon",
        CFBundleShortVersionString="1.0",
        CFBundleVersion="1",
        LSApplicationCategoryType="public.app-category.news",
        KeyframePython=sys.argv[3],
        KeyframeFeedDirectory=str(Path(sys.argv[2]) / "output"),
    ), f)
PY
codesign --force --sign - "$bundle"
destination=/Applications
if [ ! -w "$destination" ]; then
    destination=~/Applications
    mkdir -p "$destination"
fi
if [ -e "$destination/Keyframe.app" ]; then
    echo "An app already exists at $destination/Keyframe.app" >&2
    exit 1
fi
ditto "$bundle" "$destination/Keyframe.app"
echo "$destination/Keyframe.app"
