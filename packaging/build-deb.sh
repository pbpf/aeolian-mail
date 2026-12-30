#!/bin/sh
# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# Usage: packaging/build-deb.sh BUILD_DIRECTORY OUTPUT.deb
set -eu
umask 022
build=$(realpath "${1:?provide a CMake build directory}")
target=$(realpath -m "${2:?provide an output .deb path}")
grep -q '^CMAKE_INSTALL_PREFIX:PATH=/usr$' "$build/CMakeCache.txt" || {
    echo 'Configure with -DCMAKE_INSTALL_PREFIX=/usr first' >&2
    exit 1
}
version=$(sed -n 's/^CMAKE_PROJECT_VERSION:STATIC=//p' "$build/CMakeCache.txt")
dpkg --validate-version "$version"
root=$(mktemp -d "$build/stage.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
DESTDIR="$root" cmake --install "$build" --strip
desktop-file-validate "$root/usr/share/applications/org.aeolian.Mail.desktop"
test -s "$root/usr/share/icons/hicolor/scalable/apps/org.aeolian.Mail.svg"
test -s "$root/usr/share/icons/hicolor/48x48/apps/org.aeolian.Mail.png"
test -s "$root/usr/share/doc/aeolian/copyright"
test -s "$root/usr/share/doc/aeolian/LICENSE"
install -d "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<EOF
Package: aeolian
Version: $version
Architecture: $(dpkg --print-architecture)
Maintainer: Aeolian contributors <6541871+pbpf@users.noreply.github.com>
Homepage: https://github.com/pbpf/aeolian-mail
Section: mail
Priority: optional
Depends: libc6 (>= 2.38), libstdc++6 (>= 14), libgcc-s1, libqt6core6t64 (>= 6.8), libqt6widgets6 (>= 6.8), libqt6dbus6 (>= 6.8), libqt6gui6 (>= 6.8), libqt6svg6, qt6-qpa-plugins, python3 (>= 3.13), python3-gi, gir1.2-secret-1, ca-certificates, dbus-user-session, desktop-file-utils, hicolor-icon-theme
Recommends: gtk-update-icon-cache, qt6-wayland, qt6-translations-l10n, fonts-wqy-microhei, fonts-noto-cjk, default-dbus-session-bus | dbus-session-bus
Description: Aeolian native desktop email client
 IMAP, POP3 and SMTP mail with local cache, tray, desktop notifications
 and an optional systemd user service. Needs a Secret Service provider.
EOF
chmod 755 "$root" "$root/DEBIAN"
chmod 644 "$root/DEBIAN/control"
dpkg-deb --root-owner-group --build "$root" "$target"
