@echo off
setlocal
cd /d "%~dp0"
echo === RemoteTabs: build ban portable (can Python 3.9+ tren may build) ===

py -3 -m venv .venv || goto :err
call .venv\Scripts\activate.bat || goto :err
python -m pip install --upgrade pip || goto :err
pip install -r requirements.txt pyinstaller || goto :err

rem Icon: dung app_icon.ico nam canh build.bat (neu co) lam icon file .exe + icon cua so
set ICON_ARGS=
if exist "app_icon.ico" (
    echo Dung app_icon.ico lam icon ung dung.
    set ICON_ARGS=--icon "%~dp0app_icon.ico" --add-data "%~dp0app_icon.ico;."
) else (
    echo [i] Khong thay app_icon.ico canh build.bat - dung icon mac dinh.
)

rem Doc so phien ban tu version.py va ghi vao thuoc tinh file .exe (Details)
for /f "delims=" %%v in ('python -c "from version import __version__ as v; print(v)"') do set APPVER=%%v
echo Phien ban: %APPVER%
python make_versioninfo.py %APPVER% || goto :err
set VER_ARGS=--version-file versioninfo.txt

rem Thu muc portable (khoi dong nhanh, it bi antivirus bao nham)
pyinstaller --noconfirm --clean --windowed --name RemoteTabs %ICON_ARGS% %VER_ARGS% app.py || goto :err

rem Dong goi san X server (neu da chay get_xserver.bat hoac tu dat Xming/VcXsrv vao x11\)
if exist "x11" (
    echo Chep thu muc x11 vao ban portable...
    xcopy /E /I /Y /Q "x11" "dist\RemoteTabs\x11" >nul
) else (
    echo [i] Khong co thu muc x11\ - bo qua. Chay get_xserver.bat neu can X11 forwarding.
)

echo.
echo Xong. Copy ca thu muc  dist\RemoteTabs  di dau cung chay duoc (RemoteTabs.exe).
echo File sessions.json se duoc tao ngay canh RemoteTabs.exe.
echo.
echo (Muon 1 file .exe duy nhat: pyinstaller --noconfirm --onefile --windowed --name RemoteTabs --icon app_icon.ico --add-data "app_icon.ico;." app.py
echo  - khi do thu muc x11\ van phai nam canh RemoteTabs.exe.)
pause
exit /b 0

:err
echo Build that bai.
pause
exit /b 1
