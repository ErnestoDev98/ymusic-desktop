@echo off
setlocal
cd /d "%~dp0"

echo Instalando dependencias...
python -m pip install -r requirements.txt pyinstaller pillow
if errorlevel 1 goto :error

if not exist assets mkdir assets
python -c "from ymusic_app.theme import make_ico; make_ico(r'assets\ymusic.ico')"
if errorlevel 1 goto :error

echo Generando ejecutable...
python -m PyInstaller --noconfirm --clean --onedir --noconsole ^
  --name YMusicDesktop ^
  --icon "assets\ymusic.ico" ^
  --collect-all yt_dlp ^
  --exclude-module imageio_ffmpeg ^
  --collect-all mutagen ^
  --hidden-import vlc ^
  --exclude-module PySide6.QtWebEngineCore ^
  --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtWebEngineQuick ^
  --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.QtQml ^
  run.py
if errorlevel 1 goto :error

echo.
echo Listo: dist\YMusicDesktop\YMusicDesktop.exe
pause
exit /b 0

:error
echo.
echo Ocurrio un error al generar el ejecutable.
pause
exit /b 1
