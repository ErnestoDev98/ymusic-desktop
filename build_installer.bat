@echo off
setlocal
cd /d "%~dp0"

if not exist "dist\YMusicDesktop\YMusicDesktop.exe" (
  echo Primero ejecuta build_exe.bat para generar dist\YMusicDesktop
  pause
  exit /b 1
)

set "ISCC=%LOCALAPPDATA%\Programs\InnoSetup7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo No se encontro ISCC.exe de Inno Setup.
  echo Instala Inno Setup 7 o edita este .bat con la ruta correcta.
  pause
  exit /b 1
)

"%ISCC%" installer.iss
if errorlevel 1 (
  echo Error compilando el instalador.
  pause
  exit /b 1
)

echo.
echo Instalador generado en installer_output
pause
exit /b 0
