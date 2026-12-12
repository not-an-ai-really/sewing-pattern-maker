@echo off
rem Builds dist\SewingPatternMaker.exe: one file, no Python needed on the computer it runs on.
rem Needs Python 3.12 on THIS computer; the pinned libraries are installed below.
cd /d "%~dp0"
python -m pip install -q -r requirements.txt pyinstaller==6.22.3 || goto fail
python tools\make_assets.py || goto fail
rem the licence texts of everything bundled, from the installed packages (tools\provenance.py)
python tools\provenance.py --write THIRD_PARTY_LICENSES.txt || goto fail
python -m PyInstaller --noconfirm --clean --onefile --windowed --name SewingPatternMaker ^
  --paths tools ^
  --hidden-import wardrobe --hidden-import paper --hidden-import keystone ^
  --hidden-import export --hidden-import compare --hidden-import fit --hidden-import muslin ^
  --hidden-import garments --hidden-import coats --hidden-import womens ^
  --hidden-import labels --hidden-import design --hidden-import designer --hidden-import preview ^
  --hidden-import make_assets --hidden-import pipeline --hidden-import output_safety --hidden-import version ^
  --hidden-import drafting --hidden-import rulers --hidden-import sv_ttk --collect-data sv_ttk ^
  --hidden-import pdfpattern --hidden-import pypdf --collect-all pypdfium2 --collect-all pypdfium2_raw ^
  --hidden-import aama --hidden-import provenance --add-data "THIRD_PARTY_LICENSES.txt;." ^
  --add-data "assets;assets" --icon assets\icon.ico --add-data "models\womens_sample.json;models" --add-data "models\mens_sample.json;models" ^
  --exclude-module scipy --exclude-module pandas --exclude-module IPython --exclude-module PyQt5 ^
  --exclude-module PySide6 --exclude-module fitz --exclude-module pymupdf ^
  tools\app.py || goto fail
copy /y THIRD_PARTY_LICENSES.txt dist\ >nul || goto fail
echo.
echo Built: dist\SewingPatternMaker.exe  (send this one file to your friends;
echo        the licences are inside it too, on its Help page)
exit /b 0
:fail
echo BUILD FAILED
exit /b 1
