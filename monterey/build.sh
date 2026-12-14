#!/bin/sh
# Build an arm64 Monterey package without touching the standard build directories.
set -eu

require_signing=0
release=0
for arg in "$@"; do
    case "$arg" in
        --require-signing) require_signing=1 ;;
        --release) release=1; require_signing=1 ;;
        *) echo "unknown argument: $arg" >&2; exit 2 ;;
    esac
done

compat=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(dirname "$compat")
cd "$root"
if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    echo 'Build on an Apple Silicon Mac with Xcode Command Line Tools.' >&2
    exit 1
fi
export PYTHONDONTWRITEBYTECODE=1
export MACOSX_DEPLOYMENT_TARGET=12.3
export PYINSTALLER_CONFIG_DIR="$compat/build/pyinstaller-cache"
venv=$compat/.venv
if [ ! -x "$venv/bin/python" ]; then
    interpreter=${MONTEREY_PYTHON:-python3.11}
    "$interpreter" -m venv "$venv"
fi
"$venv/bin/python" -c 'import sys; assert sys.version_info[:2] == (3, 11), "Use CPython 3.11"'
if command -v uv >/dev/null 2>&1; then
    uv pip sync --python "$venv/bin/python" "$compat/requirements.lock"
else
    "$venv/bin/python" -m pip install -r "$compat/requirements.lock"
fi
"$venv/bin/python" - "$root" <<'PY'
from pathlib import Path
import site, sys
root = Path(sys.argv[1])
Path(site.getsitepackages()[0], 'meetingadvisor_sources.pth').write_text(
    '\n'.join(str(root / path) for path in ['gui/src', 'recorder/src', 'monterey/src']) + '\n')
PY

"$venv/bin/python" "$compat/tools/compile_helpers.py"
version=$("$venv/bin/python" "$compat/tools/prepare_build.py")
iconset=$compat/build/MeetingAdvisorMonterey.iconset
mkdir -p "$iconset" "$compat/dist"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$root/assets/icon.png" --out "$iconset/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -z "$double" "$double" "$root/assets/icon.png" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$compat/build/MeetingAdvisorMonterey.icns"
"$venv/bin/python" -m PyInstaller --noconfirm --clean \
    --distpath "$compat/dist" --workpath "$compat/build/pyinstaller" \
    "$compat/MeetingAdvisorMonterey.spec"

app=$compat/dist/MeetingAdvisorMonterey.app
"$venv/bin/python" "$compat/tools/check_bundle.py" "$app" \
    --version "$version" \
    --report "$compat/dist/compatibility-report.json"
identity=${MONTEREY_SIGNING_IDENTITY:-${MACOS_SIGNING_IDENTITY:-MeetingAdvisor Self-Signed}}
if security find-identity -p codesigning 2>/dev/null | grep -Fq "\"$identity\""; then
    codesign --force --deep --sign "$identity" "$app"
elif [ "$require_signing" -eq 1 ]; then
    echo "error: required signing identity unavailable: $identity" >&2
    exit 1
else
    echo 'No configured signing identity; using ad-hoc signature.' >&2
    codesign --force --deep --sign - "$app"
fi
codesign --verify --deep --strict "$app"
codesign -dvv "$app" >"$compat/dist/signature.txt" 2>&1
if [ "$require_signing" -eq 1 ] && ! grep -q '^Authority=' "$compat/dist/signature.txt"; then
    echo 'error: refusing ad-hoc signature for release' >&2
    exit 1
fi
"$venv/bin/python" "$compat/tools/smoke_bundle.py" "$app" \
    --report "$compat/dist/host-smoke-report.json"
# COLLECT is an intermediate duplicate of the self-contained .app.
rm -rf "$compat/dist/MeetingAdvisorMonterey"
revision=$("$venv/bin/python" -c 'from monterey_client.paths import REVISION; print(REVISION)')
archive=$compat/dist/MeetingAdvisorMonterey-macos-arm64-v$version-r$revision.zip
if [ "$release" -eq 1 ]; then
    archive=$compat/dist/MeetingAdvisorMonterey-macos-arm64-v$version.zip
fi
rm -f "$archive"
ditto -c -k --keepParent "$app" "$archive"
cp "$compat/build/build-info.json" "$compat/dist/build-info.json"
cp "$compat/README.md" "$compat/dist/README.md"
"$venv/bin/python" - "$archive" "$compat/dist/SHA256SUMS" <<'PY'
import hashlib
from pathlib import Path
import sys
archive = Path(sys.argv[1])
Path(sys.argv[2]).write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n')
PY
echo "Built: $app"
echo "Archive: $archive"
