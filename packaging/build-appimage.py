#!/usr/bin/python3
# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a type-2 AppImage from a Debian 13 amd64 release build, offline."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ID = "org.aeolian.Mail"
LIB = Path("/usr/lib/x86_64-linux-gnu")
RUNTIME_SHA256 = "617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, dst)


def bundle(root):
    usr = root/"usr"
    lib = usr/"lib"
    # Keep desktop, GPU drivers, glibc, TLS and trust stores supplied by the OS.
    plugins = ("platforms/libqxcb.so", "platforms/libqwayland*.so", "platforms/libqoffscreen.so",
               "xcbglintegrations/*.so", "wayland-decoration-client/libbradient.so",
               "wayland-shell-integration/libxdg-shell.so",
               "wayland-graphics-integration-client/libqt-plugin-wayland-egl.so",
               "iconengines/libqsvgicon.so", "imageformats/libqsvg.so",
               "platforminputcontexts/libcompose*.so", "platforminputcontexts/libibus*.so")
    qt = LIB/"qt6/plugins"
    for pattern in plugins:
        sources = list(qt.glob(pattern))
        if not sources:
            raise SystemExit(f"Missing Qt plugin {pattern}")
        for src in sources:
            copy(src, usr/"plugins"/src.relative_to(qt))
    for src in qt.glob("platforminputcontexts/libfcitx5*.so"):
        copy(src, usr/"plugins"/src.relative_to(qt))
    (usr/"bin/qt.conf").write_text("[Paths]\nPrefix=..\nPlugins=plugins\nTranslations=share/qt6/translations\n")
    qm = Path("share/qt6/translations/qtbase_zh_CN.qm")
    copy(Path("/usr")/qm, usr/qm)

    copy("/usr/bin/python3.13", usr/"bin/python3")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "test", "tests", "idlelib", "config-*",
                                    "tkinter", "_tkinter*.so", "ensurepip", "turtledemo", "sitecustomize.py",
                                    "_gi_cairo*.so", "IBus.py")
    shutil.copytree("/usr/lib/python3.13", lib/"python3.13", ignore=ignore)
    shutil.copytree("/usr/lib/python3/dist-packages/gi", lib/"python3/dist-packages/gi", ignore=ignore)
    for name in ("GLib-2.0", "GObject-2.0", "GModule-2.0", "Gio-2.0", "GIRepository-2.0", "Secret-1"):
        path = Path("girepository-1.0")/(name + ".typelib")
        copy(LIB/path, lib/path)

    native = [usr/"bin/aeolian", usr/"bin/python3", *(usr/"plugins").rglob("*.so"),
              *(lib/"python3/dist-packages/gi").glob("*.so")]
    packages = {"python3.13-minimal", "libpython3.13-minimal", "libpython3.13-stdlib",
                "python3-gi", "gir1.2-secret-1", "gir1.2-glib-2.0", "gir1.2-girepository-2.0",
                "qt6-translations-l10n"}
    libraries = {"libsecret-1.so.0": LIB/"libsecret-1.so.0"}
    plugins_used = [qt/p.relative_to(usr/"plugins") for p in native if usr/"plugins" in p.parents]
    for binary in native:
        output = subprocess.check_output(["ldd", binary], text=True)
        if "not found" in output:
            raise SystemExit(output)
        for soname, source in re.findall(r"(\S+) => (/\S+) ", output):
            if soname.startswith(("libQt6", "libicu", "libmd4c", "libdouble-conversion", "libb2.",
                                  "libgirepository", "libFcitx5", "libxkbcommon-x11")):
                libraries[soname] = Path(source)
    for soname, src in libraries.items():
        copy(src, lib/soname)
        native.append(lib/soname)
    for path in native:
        relative = os.path.relpath(lib, path.parent)
        rpath = "$ORIGIN" if relative == "." else "$ORIGIN/" + relative
        run("patchelf", "--set-rpath", rpath, path)

    # Include Debian copyright and license notices alongside bundled components.
    owners = subprocess.check_output(["dpkg-query", "-S", *(p.resolve() for p in
                                       [*libraries.values(), *plugins_used])], text=True)
    packages.update(line.split(":")[0] for line in owners.splitlines())
    for name in packages:
        path = Path("share/doc")/name/"copyright"
        copy(Path("/usr")/path, usr/path)
    manifest = subprocess.check_output([
        "dpkg-query", "-W", "-f=${binary:Package}\\t${Version}\\t${source:Package}\\t${source:Version}\\n",
        *sorted(packages)], text=True)
    (usr/"share/doc/aeolian/SOURCE-PACKAGES.tsv").write_text(
        "Binary\tVersion\tSource\tSource-Version\n" + manifest)
    for name in ("GPL-2", "GPL-3", "LGPL-2", "LGPL-2.1", "LGPL-3", "Apache-2.0"):
        copy(Path("/usr/share/common-licenses")/name, usr/"share/common-licenses"/name)


def build(build_dir, runtime, output):
    if hashlib.sha256(runtime.read_bytes()).hexdigest() != RUNTIME_SHA256:
        raise SystemExit("Unexpected type-2 runtime SHA256. Check the upstream release before updating the pin.")
    cache = (build_dir/"CMakeCache.txt").read_text()
    if "CMAKE_INSTALL_PREFIX:PATH=/usr\n" not in cache:
        raise SystemExit("Configure with -DCMAKE_INSTALL_PREFIX=/usr")
    version = re.search(r"^CMAKE_PROJECT_VERSION:STATIC=([0-9.]+)$", cache, re.M)[1]
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)/"Aeolian.AppDir"
        run("cmake", "--install", build_dir, "--strip", env=dict(os.environ, DESTDIR=str(root)))
        share = root/"usr/share"
        # The user service is generated at opt-in time with the persistent external path.
        (root/"usr/lib/systemd/user/aeolian.service").unlink()
        copy(HERE/"AppRun", root/"AppRun")
        copy(HERE/"integrate.py", share/"aeolian/integrate.py")
        (share/"aeolian/version").write_text(version + "\n")
        copy(share/"applications"/(ID+".desktop"), root/(ID+".desktop"))
        copy(share/"icons/hicolor/256x256/apps"/(ID+".png"), root/(ID+".png"))
        (root/".DirIcon").symlink_to(ID+".png")
        run("desktop-file-validate", root/(ID+".desktop"))
        shutil.copytree(HERE/"licenses", share/"doc/aeolian/AppImage-licenses")
        bundle(root)
        run(root/"AppRun", "--version", env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        run(root/"usr/bin/python3", "-I", "-B", "-c",
            "import sys,gi,ssl,sqlite3,imaplib,poplib,smtplib; gi.require_version('Secret','1'); "
            "from gi.repository import Secret; assert Secret.Schema; assert sys.prefix == sys.argv[1]",
            root/"usr", env=dict(os.environ, GI_TYPELIB_PATH=str(root/"usr/lib/girepository-1.0")))
        image = Path(tmp)/output.name
        run("mksquashfs", root, image, "-noappend", "-all-root", "-no-xattrs", "-no-progress",
            "-processors", "4", "-comp", "zstd", "-Xcompression-level", "15",
            "-offset", str(runtime.stat().st_size))
        with image.open("r+b") as stream:
            stream.write(runtime.read_bytes())
        image.chmod(0o755)
        os.replace(image, output)


if __name__ == "__main__":
    os.umask(0o022)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.build.resolve(), args.runtime.resolve(), args.output.resolve())
