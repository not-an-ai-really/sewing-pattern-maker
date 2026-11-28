@echo off
rem Builds dist\SewingPatternMaker.exe: one file, no Python needed on the computer it runs on.
rem Needs (once, on THIS computer):  pip install pyinstaller numpy pillow matplotlib sv-ttk pypdfium2 pypdf
cd /d "%~dp0"
python tools\make_assets.py || goto fail
pyinstaller --noconfirm --clean --onefile --windowed --name SewingPatternMaker ^
  --paths tools ^
  --hidden-import wardrobe --hidden-import paper --hidden-import keystone ^
  --hidden-import export --hidden-import compare --hidden-import fit --hidden-import muslin ^
  --hidden-import garments --hidden-import coats --hidden-import womens ^
  --hidden-import labels --hidden-import design --hidden-import designer --hidden-import preview ^
  --hidden-import make_assets ^
  --hidden-import drafting --hidden-import rulers --hidden-import sv_ttk --collect-data sv_ttk ^
  --hidden-import pdfpattern --hidden-import pypdf --collect-all pypdfium2 --collect-all pypdfium2_raw ^
  --add-data "assets;assets" --icon assets\icon.ico --add-data "models\womens_sample.json;models" --add-data "models\mens_sample.json;models" ^
  --exclude-module scipy --exclude-module pandas --exclude-module IPython --exclude-module PyQt5 ^
  --exclude-module PySide6 --exclude-module fitz --exclude-module pymupdf ^
  tools\app.py || goto fail
echo.
echo Built: dist\SewingPatternMaker.exe  (send this one file to your friends)
exit /b 0
:fail
echo BUILD FAILED
exit /b 1
