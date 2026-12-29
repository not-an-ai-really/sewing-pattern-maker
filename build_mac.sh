#!/bin/bash
# Builds the Mac app and a disk image to give to someone with a Mac:
#   dist/Sewing Pattern Maker.app
#   dist/SewingPatternMaker-Mac-AppleSilicon.dmg   (or -Intel: the kind of Mac this is)
# The disk image holds the app, a link to Applications and "Read me first.txt"
# (docs/mac_read_me_first.txt: how to open an app that is not from the App Store).
#
# Run it ON A MAC: a Mac app can't be built on Windows. It needs Python 3.12 from
# python.org (its Tk is the one the window uses), then:   ./build_mac.sh
# PYTHON=... picks another Python. The app runs on Macs with the same kind of chip as the
# one that built it, macOS 11 or newer. GitHub builds both kinds: .github/workflows/mac.yml.
set -euo pipefail
cd "$(dirname "$0")"
HERE="$PWD"
PY="${PYTHON:-python3}"
NAME="Sewing Pattern Maker"
MINOS=11.0
case "$(uname -m)" in
    arm64) KIND=AppleSilicon ;;
    x86_64) KIND=Intel ;;
    *) echo "Unknown Mac: $(uname -m)"; exit 1 ;;
esac

"$PY" -c "import tkinter; tkinter.Tcl()" || { echo "This Python has no Tk: install Python 3.12 from python.org"; exit 1; }

echo "=== a fresh Python environment with the app's libraries"
rm -rf build/mac-venv build/mac-wheels
"$PY" -m venv build/mac-venv
VPY="$HERE/build/mac-venv/bin/python"
"$VPY" -m pip install -q --upgrade pip
# the libraries as wheels made for macOS 11, so the app also opens on Macs older than this one
PYV="$("$VPY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
"$VPY" -m pip download -q --only-binary=:all: --platform "macosx_${MINOS/./_}_$(uname -m)" \
    --python-version "$PYV" --implementation cp -d build/mac-wheels -r requirements.txt
"$VPY" -m pip install -q --no-index --find-links build/mac-wheels -r requirements.txt
"$VPY" -m pip install -q "pyinstaller==6.22.3"

echo "=== the licence texts of everything bundled (tools/provenance.py)"
"$VPY" tools/provenance.py --write THIRD_PARTY_LICENSES.txt

echo "=== the app"
rm -rf "dist/$NAME" "dist/$NAME.app"
"$VPY" -m PyInstaller --noconfirm --clean --windowed --name "$NAME" \
    --osx-bundle-identifier org.sewingpatternmaker.app \
    --specpath build --workpath "build/mac-pyinstaller" --distpath dist \
    --paths "$HERE/tools" \
    --hidden-import wardrobe --hidden-import paper --hidden-import keystone \
    --hidden-import export --hidden-import compare --hidden-import fit --hidden-import muslin \
    --hidden-import garments --hidden-import coats --hidden-import womens \
    --hidden-import labels --hidden-import design --hidden-import designer --hidden-import preview \
    --hidden-import make_assets --hidden-import pipeline --hidden-import output_safety --hidden-import people --hidden-import lengths --hidden-import edges --hidden-import finished --hidden-import version \
    --hidden-import drafting --hidden-import rulers --hidden-import sv_ttk --collect-data sv_ttk \
    --hidden-import pdfpattern --hidden-import pattern_io --hidden-import import_window --hidden-import pdfjoin --hidden-import join_window --hidden-import mesh --hidden-import scan_window --hidden-import library --hidden-import library_window --hidden-import share --hidden-import share_window --hidden-import trust --hidden-import cutter --hidden-import sizes --hidden-import sizes_window --hidden-import seamly --hidden-import measures --hidden-import measure_window --hidden-import pypdf --collect-all pypdfium2 --collect-all pypdfium2_raw \
    --hidden-import aama --hidden-import provenance --hidden-import assemble3d --hidden-import body3d --hidden-import drape --hidden-import view3d --hidden-import live --hidden-import projects --hidden-import sew_window --hidden-import others_window --hidden-import start_window --hidden-import update --hidden-import problem --hidden-import remote --hidden-import poses --hidden-import pane3d --hidden-import trim3d --hidden-import parts --hidden-import pockets --hidden-import linings --hidden-import design_window --hidden-import sewn --hidden-import needs --hidden-import folders --hidden-import yards --hidden-import cloth --hidden-import g3d --hidden-import outfits --hidden-import outfit_page --hidden-import diagrams --hidden-import sewn_window --hidden-import moderngl --hidden-import glcontext --add-data "$HERE/THIRD_PARTY_LICENSES.txt:." \
    --add-data "$HERE/assets:assets" \
    --add-data "$HERE/models/womens_sample.json:models" --add-data "$HERE/models/mens_sample.json:models" \
    --icon "$HERE/assets/icon.png" \
    --exclude-module scipy --exclude-module pandas --exclude-module IPython --exclude-module PyQt5 \
    --exclude-module PySide6 --exclude-module fitz --exclude-module pymupdf \
    "$HERE/tools/app.py"

echo "=== every library the build took in is covered by the licence file"
"$VPY" tools/provenance.py --check-build "build/mac-pyinstaller/$NAME/Analysis-00.toc"

APP="dist/$NAME.app"
PL="$APP/Contents/Info.plist"
VER="$(date +%Y.%m.%d)"
plutil -replace CFBundleShortVersionString -string "$VER" "$PL"
plutil -replace CFBundleVersion -string "$VER" "$PL"
plutil -replace LSMinimumSystemVersion -string "$MINOS" "$PL"
plutil -replace NSHighResolutionCapable -bool YES "$PL"
plutil -replace NSDocumentsFolderUsageDescription \
    -string "Your measurements and patterns are kept in Documents > Sewing Patterns." "$PL"
# the Info.plist changed after PyInstaller signed the app: sign it again (ad hoc: no Apple
# developer account), or the Mac calls the downloaded app damaged
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo "=== the PDF libraries made it into the app"
"$APP/Contents/MacOS/$NAME" --tool pdfpattern --selftest
echo "=== the licences made it into the app"
"$APP/Contents/MacOS/$NAME" --tool provenance --bundled

echo "=== the 3D view works in the app"
"$APP/Contents/MacOS/$NAME" --tool drape --selftest

echo "=== the disk image"
DMG="dist/SewingPatternMaker-Mac-$KIND.dmg"
rm -rf build/dmg "$DMG"
mkdir -p build/dmg
ditto "$APP" "build/dmg/$NAME.app"
ln -s /Applications build/dmg/Applications
cp docs/mac_read_me_first.txt "build/dmg/Read me first.txt"
for try in 1 2 3 4 5; do              # hdiutil is sometimes "busy" for a moment
    hdiutil create -volname "$NAME" -srcfolder build/dmg -ov -format UDZO "$DMG" && break
    sleep 5
done
test -f "$DMG"
echo
echo "Built: $DMG  (for Macs with $KIND, macOS $MINOS or newer)"
