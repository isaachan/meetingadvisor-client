#!/bin/sh
# Build the macOS .app package (mirror of gui/windows/build.ps1, DESIGN §7).
# Requires Python 3.11+ and Xcode Command Line Tools (swiftc) on the build Mac.
set -eu

require_signing=0
for arg in "$@"; do
    case "$arg" in
        --require-signing) require_signing=1 ;;
        *)
            echo "unknown argument: $arg" >&2
            exit 2
            ;;
    esac
done

root=$(cd "$(dirname "$0")/../.." && pwd)
gui=$root/gui
venv=$gui/build/venv-macos
bundle_id=com.nioint.meetingadvisor
export MACOSX_DEPLOYMENT_TARGET=15.0
export PYTHONDONTWRITEBYTECODE=1
export PYINSTALLER_CONFIG_DIR="$gui/build/pyinstaller-cache"

if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo 'Build on an Apple Silicon Mac with Xcode Command Line Tools.' >&2
    exit 1
fi

if [ ! -x "$venv/bin/python" ]; then
    "${GUI_MACOS_PYTHON:-python3.11}" -m venv "$venv"
fi
"$venv/bin/python" -c 'import sys; assert sys.version_info[:2] == (3, 11), "Use CPython 3.11"'
if command -v uv >/dev/null 2>&1; then
    uv pip sync --python "$venv/bin/python" "$gui/macos/requirements.lock"
else
    "$venv/bin/python" -m pip install -r "$gui/macos/requirements.lock"
fi
"$venv/bin/python" -m pip install --no-deps --no-build-isolation -e "$root/recorder" -e "$gui"
"$venv/bin/python" -m pip check

# Freeze the version into the bundle as code so startup never depends on the
# extracted gui-*.dist-info being discoverable at runtime.
version=$("$venv/bin/python" -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["version"])' "$gui/pyproject.toml")
printf 'VERSION = "%s"\n' "$version" >"$gui/src/gui/_build_version.py"

# Precompile the Swift helpers into the bundle: target Macs may lack swiftc,
# and the packaged launcher points recorder at them via env overrides.
helpers=$gui/build/helpers
mkdir -p "$helpers"
for helper in sck_capture macos_mute; do
    xcrun swiftc -O -parse-as-library -target arm64-apple-macosx15.0 \
        "$root/recorder/src/recorder/audio/$helper.swift" \
        -o "$helpers/$helper"
done
xcrun swiftc -O -emit-library -target arm64-apple-macosx15.0 \
    "$gui/src/gui/macos_permissions.swift" \
    -Xlinker -install_name -Xlinker '@rpath/libmeetingadvisor_permissions.dylib' \
    -o "$helpers/libmeetingadvisor_permissions.dylib"

# PyInstaller needs an .icns for the macOS app bundle. Keep every size derived
# from the shared transparent PNG so Finder and the app switcher match the UI.
iconset=$gui/build/MeetingAdvisor.iconset
mkdir -p "$iconset"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$root/assets/icon.png" \
        --out "$iconset/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -z "$double" "$double" "$root/assets/icon.png" \
        --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$gui/build/MeetingAdvisor.icns"

"$venv/bin/python" -m PyInstaller --noconfirm --clean --onedir --windowed \
    --name MeetingAdvisor \
    --icon "$gui/build/MeetingAdvisor.icns" \
    --osx-bundle-identifier "$bundle_id" \
    --distpath "$gui/dist/macos" --workpath "$gui/build/pyinstaller" \
    --specpath "$gui/build" \
    --collect-all sounddevice --collect-all keyring \
    --collect-data certifi \
    --copy-metadata gui \
    --hidden-import gui._build_version \
    --hidden-import recorder.audio.sck_capture \
    --hidden-import recorder.audio.macos_mic \
    --hidden-import recorder.audio.macos_mute \
    --add-binary "$helpers/sck_capture:." --add-binary "$helpers/macos_mute:." \
    --add-binary "$helpers/libmeetingadvisor_permissions.dylib:." \
    --add-data "$root/assets/icon.png:assets" \
    "$gui/launcher.py"

app=$gui/dist/macos/MeetingAdvisor.app
for key in CFBundleShortVersionString CFBundleVersion; do
    /usr/libexec/PlistBuddy -c "Delete :$key" "$app/Contents/Info.plist" 2>/dev/null || true
    /usr/libexec/PlistBuddy -c "Add :$key string $version" "$app/Contents/Info.plist"
done
/usr/libexec/PlistBuddy -c 'Delete :LSMinimumSystemVersion' "$app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :LSMinimumSystemVersion string 15.0' "$app/Contents/Info.plist"
# The app opens the microphone in-process (sounddevice); without the usage
# key macOS kills it on the first TCC prompt.
/usr/libexec/PlistBuddy -c 'Delete :NSMicrophoneUsageDescription' \
    "$app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c \
    'Add :NSMicrophoneUsageDescription string 会参谋采集会议音频（本机麦克风，跟随飞书静音状态）' \
    "$app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c 'Delete :CFBundleDisplayName' \
    "$app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :CFBundleDisplayName string 会参谋' \
    "$app/Contents/Info.plist"
# Menu-bar-only app: never show an app icon in the Dock or Cmd-Tab switcher.
/usr/libexec/PlistBuddy -c 'Delete :LSUIElement' \
    "$app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c 'Add :LSUIElement bool true' \
    "$app/Contents/Info.plist"
"$venv/bin/python" "$gui/macos/check_bundle.py" "$app" \
    --version "$version" \
    --report "$gui/dist/macos/compatibility-report.json"

# Sign after every bundle change: PyInstaller's ad-hoc signature is keyed by
# cdhash (unstable across builds), so TCC would drop the capture permissions on
# every upgrade. A stable self-signed identity keeps the designated requirement
# constant. Local builds without a certificate stay ad-hoc.
identities=$(security find-identity -p codesigning 2>/dev/null |
    sed -n 's/.*"\([^"]*\)".*/\1/p' || true)
identity="${MACOS_SIGNING_IDENTITY:-}"
if [ -n "$identity" ] && ! printf '%s\n' "$identities" | grep -Fxq "$identity"; then
    echo "warning: MACOS_SIGNING_IDENTITY not found in keychain" >&2
    identity=""
fi
if [ -z "$identity" ]; then
    identity=$(printf '%s\n' "$identities" |
        grep -E '^(Developer ID Application:|MeetingAdvisor Self-Signed$)' |
        head -n1 || true)
    if [ -n "$identity" ] && [ "$require_signing" -eq 1 ]; then
        echo "warning: falling back to identity: $identity" >&2
    fi
fi
if [ -n "$identity" ]; then
    echo "Signing with identity: $identity"
    codesign --force --deep --sign "$identity" "$app"
elif [ "$require_signing" -eq 1 ]; then
    echo "error: no usable code signing identity; available identities:" >&2
    security find-identity -p codesigning >&2 || true
    exit 1
else
    echo "WARNING: no signing identity; re-signing ad-hoc." >&2
    echo "WARNING: TCC permissions will not survive rebuilds." >&2
    codesign --force --deep --sign - "$app"
fi
codesign --verify --deep --strict "$app"
if [ "$require_signing" -eq 1 ] &&
    ! codesign -dvv "$app" 2>&1 | grep -q '^Authority='; then
    echo "error: signature has no Authority; refusing ad-hoc build" >&2
    exit 1
fi
"$venv/bin/python" "$gui/macos/smoke_bundle.py" "$app" \
    --report "$gui/dist/macos/host-smoke-report.json"

arch=$(uname -m)
rm -rf "$gui/dist/macos/MeetingAdvisor"  # raw onedir COLLECT output; the .app is self-contained
zip=$gui/dist/macos/MeetingAdvisor-macos-$arch.zip
rm -f "$zip"
ditto -c -k --keepParent "$app" "$zip"
echo "Built: $app"
echo "Archive: $zip"
