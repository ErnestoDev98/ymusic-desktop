@echo off
setlocal
cd /d "%~dp0"

echo Instalando dependencias...
python -m pip install -r requirements.txt pyinstaller pillow
if errorlevel 1 goto :error

if not exist assets mkdir assets
python -c "from ymusic_app.theme import make_ico; make_ico(r'assets\ymusic.ico')"
if errorlevel 1 goto :error

echo Generando ejecutable (usa YMusicDesktop.spec, que excluye los modulos de Qt que no se usan)...
python -m PyInstaller --noconfirm --clean YMusicDesktop.spec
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
