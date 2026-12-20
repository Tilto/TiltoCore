@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   Installation de TiltoCore
echo ============================================
echo.

call :findpy
if defined PYEXE goto havepy

echo Python n'est pas installe : installation via winget (Python 3.12)...
echo.
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
call :findpy
if not defined PYEXE (
  echo.
  echo [ERREUR] Python n'a pas pu etre installe automatiquement.
  echo Installe-le depuis https://www.python.org/downloads/ puis relance ce fichier.
  pause
  exit /b 1
)

:havepy
echo Python trouve : %PYEXE%
echo.
echo Creation de l'environnement de l'application...
if not exist "venv\Scripts\python.exe" "%PYEXE%" -m venv venv
if not exist "venv\Scripts\python.exe" (
  echo [ERREUR] Impossible de creer l'environnement Python.
  pause
  exit /b 1
)
"venv\Scripts\python.exe" -m pip install --upgrade pip
"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERREUR] Installation des librairies echouee.
  pause
  exit /b 1
)

echo.
echo Creation du raccourci "TiltoCore" sur le bureau...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); Remove-Item ($d+'\MeshCore Chat.lnk') -ErrorAction SilentlyContinue; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'\TiltoCore.lnk'); $s.TargetPath='%CD%\venv\Scripts\pythonw.exe'; $s.Arguments='\"%CD%\tiltocore.pyw\"'; $s.WorkingDirectory='%CD%'; $i='%CD%\tiltocore.ico'; if (Test-Path $i) { $s.IconLocation=$i }; $s.Save()"

echo.
echo ============================================
echo   Installation terminee !
echo   Lance "TiltoCore" depuis le bureau
echo   (ou Lancer.bat dans ce dossier).
echo ============================================
pause
exit /b 0

:findpy
set "PYEXE="
for %%V in (313 312 311 310) do if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
for %%V in (313 312 311 310) do if not defined PYEXE if exist "%ProgramFiles%\Python%%V\python.exe" set "PYEXE=%ProgramFiles%\Python%%V\python.exe"
if not defined PYEXE for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%P"
rem Python deja dans le PATH (sauf le raccourci "Microsoft Store" de WindowsApps), version 3.10 ou plus
if not defined PYEXE for /f "delims=" %%P in ('where python 2^>nul ^| findstr /v /i "WindowsApps"') do if not defined PYEXE ("%%P" -c "import sys;sys.exit(0 if sys.version_info[:2]>=(3,10) else 1)" 2>nul && set "PYEXE=%%P")
exit /b 0
