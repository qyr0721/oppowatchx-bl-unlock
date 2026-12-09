@echo off
chcp 65001 >nul
setlocal

echo ========================================
echo   WatchBLToolbox 打包脚本
echo ========================================
echo.

REM 同步 scripts 目录
if not exist "scripts" mkdir scripts
copy /Y "..\scripts\*.sh" "scripts\" >nul
echo [1/3] 已同步脚本到 scripts\

REM 检查 pyinstaller
python -c "import PyInstaller" 2>nul
if errorlevel 1 (
    echo [2/3] 正在安装 PyInstaller...
    python -m pip install --quiet pyinstaller
) else (
    echo [2/3] PyInstaller 已就绪
)

REM 打包
echo [3/3] 开始打包...
python -m PyInstaller --onefile --windowed --name "WatchBLToolbox" ^
    --add-data "scripts;scripts" --clean --noconfirm toolbox.py

if errorlevel 1 (
    echo.
    echo 打包失败
    exit /b 1
)

echo.
echo ========================================
echo   完成
echo ========================================
if exist "dist\WatchBLToolbox.exe" (
    for %%F in ("dist\WatchBLToolbox.exe") do echo   产物: %%~fF  ^(%%~zF 字节^)
)

REM 清理中间产物
if exist "build" rmdir /S /Q "build"
del /Q "*.spec" 2>nul

endlocal
