@echo off
rem Builds dist\SewingPatternMaker.exe: one file, no Python needed on the computer it runs on.
rem Needs Python 3.12 on THIS computer. The build runs in its own Python environment
rem (build\win-venv) holding only the pinned libraries, so nothing else installed on this
rem computer ends up in the .exe, and THIRD_PARTY_LICENSES.txt covers all that does.
cd /d "%~dp0"
if not exist build\win-venv\Scripts\python.exe (
  python -m venv build\win-venv || goto fail
)
set "VPY=%~dp0build\win-venv\Scripts\python.exe"
"%VPY%" -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller==6.22.3 || goto fail
"%VPY%" tools\make_assets.py || goto fail
rem the licence texts of everything bundled, from the installed packages (tools\provenance.py)
"%VPY%" tools\provenance.py --write THIRD_PARTY_LICENSES.txt || goto fail
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name SewingPatternMaker ^
  --paths tools ^
  --hidden-import wardrobe --hidden-import paper --hidden-import keystone ^
  --hidden-import export --hidden-import compare --hidden-import fit --hidden-import muslin ^
  --hidden-import garments --hidden-import coats --hidden-import womens ^
  --hidden-import labels --hidden-import design --hidden-import designer --hidden-import pattern_doc --hidden-import freeform --hidden-import preview ^
  --hidden-import make_assets --hidden-import pipeline --hidden-import output_safety --hidden-import people --hidden-import lengths --hidden-import edges --hidden-import finished --hidden-import version ^
  --hidden-import drafting --hidden-import rulers --hidden-import sv_ttk --collect-data sv_ttk ^
  --hidden-import pdfpattern --hidden-import pattern_io --hidden-import import_window --hidden-import pdfjoin --hidden-import join_window --hidden-import mesh --hidden-import scan_window --hidden-import library --hidden-import library_window --hidden-import share --hidden-import share_window --hidden-import trust --hidden-import cutter --hidden-import sizes --hidden-import sizes_window --hidden-import seamly --hidden-import measures --hidden-import measure_window --hidden-import pypdf --collect-all pypdfium2 --collect-all pypdfium2_raw ^
  --hidden-import aama --hidden-import provenance --hidden-import assemble3d --hidden-import body3d --hidden-import drape --hidden-import view3d --hidden-import live --hidden-import projects --hidden-import sew_window --hidden-import others_window --hidden-import start_window --hidden-import update --hidden-import problem --hidden-import remote --hidden-import poses --hidden-import pane3d --hidden-import trim3d --hidden-import parts --hidden-import pockets --hidden-import linings --hidden-import design_window --hidden-import sewn --hidden-import needs --hidden-import folders --hidden-import yards --hidden-import cloth --hidden-import g3d --hidden-import outfits --hidden-import outfit_page --hidden-import diagrams --hidden-import sewn_window --hidden-import moderngl --hidden-import glcontext --add-data "THIRD_PARTY_LICENSES.txt;." ^
  --add-data "assets;assets" --icon assets\icon.ico --add-data "models\womens_sample.json;models" --add-data "models\mens_sample.json;models" ^
  --exclude-module scipy --exclude-module pandas --exclude-module IPython --exclude-module PyQt5 ^
  --exclude-module PySide6 --exclude-module fitz --exclude-module pymupdf ^
  tools\app.py || goto fail
rem every library the build took in must be covered by the licence file
"%VPY%" tools\provenance.py --check-build build\SewingPatternMaker\Analysis-00.toc || goto fail
copy /y THIRD_PARTY_LICENSES.txt dist\ >nul || goto fail
echo.
echo Built: dist\SewingPatternMaker.exe  (send this one file to your friends;
echo        the licences are inside it too, on its Help page)
exit /b 0
:fail
echo BUILD FAILED
exit /b 1
