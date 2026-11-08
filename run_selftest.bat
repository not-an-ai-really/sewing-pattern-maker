@echo off
rem Headless self-tests (no projector needed):
rem   1. keystone: homography + inverse warp round-trip, --sides handedness, fit, tiling
rem   2. pattern_tool: rendered skirt / vest / collar / jacket geometry vs drafted dimensions
rem   3. wardrobe: seam-length checks for every garment (no files written)
rem   4. paper: page scale 1:1, nesting without overlaps, a 2-piece PDF
cd /d "%~dp0"
echo === keystone selftest ===
python tools\keystone.py selftest || goto fail
echo === pattern_tool selftest ===
python tools\pattern_tool.py selftest || goto fail
echo === wardrobe seam checks ===
python tools\wardrobe.py --check || goto fail
echo === wardrobe seam checks, sample woman + sample man ===
python tools\wardrobe.py --check --measurements models\womens_sample.json || goto fail
python tools\wardrobe.py --check --measurements models\mens_sample.json || goto fail
echo === paper selftest ===
python tools\paper.py --selftest || goto fail
echo ALL SELFTESTS HEADLESS PASS
exit /b 0
:fail
echo HEADLESS FAIL
exit /b 1
