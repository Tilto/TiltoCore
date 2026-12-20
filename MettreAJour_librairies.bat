@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   Mise a jour des librairies de TiltoCore vers les DERNIERES
echo   versions publiees.
echo.
echo   ATTENTION : ces versions n'ont pas ete testees avec TiltoCore.
echo   En cas de probleme, relance Installer.bat pour revenir aux
echo   versions testees (fichier requirements.txt).
echo ============================================================
echo.
choice /C ON /M "Continuer (O = oui, N = non) "
if errorlevel 2 exit /b 0
"venv\Scripts\python.exe" -m pip install --upgrade meshcore bleak pystray pillow qrcode paho-mqtt
echo.
echo Versions installees :
"venv\Scripts\python.exe" -m pip list | findstr /I "meshcore bleak pystray pillow qrcode"
echo.
echo Relance TiltoCore pour utiliser les nouvelles versions.
pause
