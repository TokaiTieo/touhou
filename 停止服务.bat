@echo off
setlocal
chcp 65001 >nul
title TouHou
set "TOUHOU_EXE=%~dp0touhou.exe"
set "TOUHOU_PROFILE=%LOCALAPPDATA%\TouHou"
for %%A in (1 true yes) do if /I "%TOUHOU_PORTABLE%"=="%%A" set "TOUHOU_PROFILE=%~dp0"
if exist "%~dp0portable.flag" set "TOUHOU_PROFILE=%~dp0"
if defined TOUHOU_DATA_DIR set "TOUHOU_PROFILE=%TOUHOU_DATA_DIR%"

powershell.exe -NoLogo -NoProfile -NonInteractive -Command ^
    "$ErrorActionPreference = 'Stop';" ^
    "try {" ^
    "    $path = Join-Path $env:TOUHOU_PROFILE 'runtime.json';" ^
    "    $runtime = Get-Content -LiteralPath $path -Encoding UTF8 -Raw | ConvertFrom-Json;" ^
    "    $game = Get-Process -Id ([int]$runtime.pid);" ^
    "    if ($game.Path -ne $env:TOUHOU_EXE -or $game.MainWindowHandle -eq 0) { exit 1 };" ^
    "    if ($game.CloseMainWindow()) { exit 0 };" ^
    "} catch { exit 1 }; exit 1"
if errorlevel 1 (
    echo 没找到这个目录对应的可关闭窗口。若在浏览器中游玩，请用游戏右上角的“退出游戏”。
    pause
    exit /b 1
)
echo 已通知当前窗口退出，请等窗口关闭后再移动存档。
exit /b 0
