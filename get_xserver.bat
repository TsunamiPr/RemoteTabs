@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0get_xserver.ps1"
if errorlevel 1 ( echo. & echo Tai X server that bai - xem thong bao o tren. ) else ( echo. & echo Da xong. Chay lai build.bat de dong goi thu muc x11 vao ban portable. )
pause
