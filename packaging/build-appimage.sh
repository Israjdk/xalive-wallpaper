#!/bin/sh
# Builds a self-contained x86_64 AppImage. Requires appimage-builder.
set -eu

VERSION="${1:?usage: packaging/build-appimage.sh <version>}"
case "$VERSION" in
    ""|*[!0-9A-Za-z.+~-]*)
        echo "invalid version: $VERSION" >&2
        exit 1
        ;;
esac
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
WORK="$(mktemp -d)"
APPDIR="$WORK/AppDir"
BUILDER="${APPIMAGE_BUILDER:-appimage-builder}"
trap 'rm -rf "$WORK"' EXIT

if ! command -v "$BUILDER" >/dev/null 2>&1 && [ ! -x "$BUILDER" ]; then
    echo "appimage-builder is required (set APPIMAGE_BUILDER to its executable path)" >&2
    exit 1
fi

mkdir -p \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/lib/xalive" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/licenses/xalive" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps"
cp "$ROOT"/xalive.py "$ROOT"/xalive_new.py "$ROOT"/xalive_sources.py "$ROOT"/xalive_i18n.py \
    "$ROOT"/xalive_x11.py "$ROOT"/xalive_workshop.py "$APPDIR/usr/lib/xalive/"
cp -R "$ROOT/core" "$ROOT/sources" "$ROOT/ui" "$ROOT/system" "$APPDIR/usr/lib/xalive/"
find "$APPDIR/usr/lib/xalive" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$APPDIR/usr/lib/xalive" -type f -name '*.pyc' -delete
cp "$ROOT/LICENSE" "$APPDIR/usr/share/licenses/xalive/LICENSE"
cp "$ROOT/packaging/xalive.svg" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps/xalive.svg"

cat > "$APPDIR/usr/bin/xalive" <<'EOF'
#!/bin/sh
APPDIR="${APPDIR:-$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)}"
exec "$APPDIR/usr/bin/python3" "$APPDIR/usr/lib/xalive/xalive_new.py" "$@"
EOF
chmod 755 "$APPDIR/usr/bin/xalive"

cat > "$APPDIR/usr/share/applications/xalive.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Xalive Wallpaper
Comment=Animated video wallpaper
Exec=xalive
Icon=xalive
Terminal=false
Categories=Settings;DesktopSettings;GTK;
EOF

mkdir -p "$DIST"
(
    cd "$WORK"
    APP_VERSION="$VERSION" APPIMAGE_EXTRACT_AND_RUN=1 \
        "$BUILDER" --recipe "$ROOT/packaging/AppImageBuilder.yml" --skip-test
)
IMAGE="$WORK/xalive-$VERSION-x86_64.AppImage"
if [ ! -f "$IMAGE" ]; then
    echo "appimage-builder did not produce $IMAGE" >&2
    exit 1
fi
cp "$IMAGE" "$DIST/"
chmod 755 "$DIST/$(basename "$IMAGE")"
echo "Built $DIST/$(basename "$IMAGE")"
