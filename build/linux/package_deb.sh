#!/usr/bin/env bash
# Construit un paquet Debian à partir du dossier PyInstaller.
#
#   build/linux/package_deb.sh VERSION DIST_DIR OUTPUT_DIR
set -euo pipefail

VERSION="${1:?version requise}"
DIST="${2:?dossier dist requis}"
OUTPUT="${3:?dossier de sortie requis}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ICON="$ROOT/build/convertia_studio.png"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

test -x "$DIST/ConvertiaStudio" || {
    echo "exécutable PyInstaller introuvable dans $DIST" >&2
    exit 1
}
test -f "$ICON" || {
    echo "icône introuvable : $ICON" >&2
    exit 1
}

mkdir -p "$STAGE/DEBIAN" "$STAGE/opt/convertia-studio" \
    "$STAGE/usr/bin" "$STAGE/usr/share/applications" \
    "$STAGE/usr/share/icons/hicolor/256x256/apps" "$OUTPUT"
cp -a "$DIST/." "$STAGE/opt/convertia-studio/"
chmod +x "$STAGE/opt/convertia-studio/ConvertiaStudio.sh" \
    "$STAGE/opt/convertia-studio/ConvertiaStudio"
ln -s /opt/convertia-studio/ConvertiaStudio.sh \
    "$STAGE/usr/bin/convertia-studio"
cp "$ICON" "$STAGE/usr/share/icons/hicolor/256x256/apps/convertia-studio.png"

cat > "$STAGE/usr/share/applications/convertia-studio.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Convertia Studio
Comment=Convertisseur audio, images et vidéos
Exec=/opt/convertia-studio/ConvertiaStudio.sh %F
Icon=convertia-studio
Terminal=false
Categories=AudioVideo;Utility;
MimeType=video/mp4;video/x-matroska;video/webm;audio/mpeg;audio/flac;image/jpeg;image/png;image/webp;
StartupWMClass=ConvertiaStudio
EOF

cat > "$STAGE/DEBIAN/control" <<EOF
Package: convertia-studio
Version: $VERSION
Section: video
Priority: optional
Architecture: amd64
Maintainer: Convertia Studio <noreply@example.invalid>
Depends: libc6 (>= 2.35), libx11-6, libxcb1, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-xkb1, libxkbcommon0, libxkbcommon-x11-0, libegl1, libgl1, libfontconfig1, libdbus-1-3
Description: Convertisseur audio, images et vidéos
 Convertia Studio convertit les projets Audacity, les fichiers audio,
 les images et les vidéos, avec accélération matérielle optionnelle.
EOF

dpkg-deb --build --root-owner-group "$STAGE" \
    "$OUTPUT/convertia-studio_${VERSION}_amd64.deb"
echo "$OUTPUT/convertia-studio_${VERSION}_amd64.deb"
