#!/usr/bin/env bash
# Construit une AppImage portable à partir du dossier PyInstaller.
#
#   APPIMAGETOOL=/chemin/appimagetool \
#     build/linux/package_appimage.sh VERSION DIST_DIR OUTPUT_DIR
set -euo pipefail

VERSION="${1:?version requise}"
DIST="${2:?dossier dist requis}"
OUTPUT="${3:?dossier de sortie requis}"
TOOL="${APPIMAGETOOL:-$(command -v appimagetool || true)}"
test -n "$TOOL" || {
    echo "appimagetool introuvable (variable APPIMAGETOOL)" >&2
    exit 1
}

ICON="$DIST/convertia-studio.png"
[ -f "$ICON" ] || ICON="$DIST/convertia_studio.png"
DESKTOP="$DIST/convertia-studio.desktop"
test -f "$ICON" || { echo "icône introuvable" >&2; exit 1; }
test -f "$DESKTOP" || { echo "fichier .desktop introuvable" >&2; exit 1; }
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
APPDIR="$WORK/ConvertiaStudio.AppDir"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$OUTPUT"
cp -a "$DIST/." "$APPDIR/usr/bin/"
ln -s ConvertiaStudio.sh "$APPDIR/usr/bin/convertia-studio"
sed 's|^Exec=.*|Exec=AppRun %F|' "$DESKTOP" \
    > "$APPDIR/usr/share/applications/convertia-studio.desktop"
cp "$ICON" "$APPDIR/usr/share/icons/hicolor/256x256/apps/convertia-studio.png"
cp "$APPDIR/usr/share/applications/convertia-studio.desktop"     "$APPDIR/convertia-studio.desktop"
cp "$ICON" "$APPDIR/convertia-studio.png"
ln -s convertia-studio.png "$APPDIR/.DirIcon"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export PATH="$HERE/usr/bin:$PATH"
exec "$HERE/usr/bin/convertia-studio" "$@"
EOF
chmod +x "$APPDIR/AppRun"
chmod +x "$APPDIR/usr/bin/ConvertiaStudio" \
    "$APPDIR/usr/bin/ConvertiaStudio.sh" 2>/dev/null || true

RUNTIME_ARGS=()
if [ -n "${APPIMAGE_RUNTIME:-}" ]; then
    RUNTIME_ARGS=(--runtime-file "$APPIMAGE_RUNTIME")
fi
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "${RUNTIME_ARGS[@]}" \
    "$APPDIR" "$OUTPUT/ConvertiaStudio-${VERSION}-x86_64.AppImage"
echo "$OUTPUT/ConvertiaStudio-${VERSION}-x86_64.AppImage"
