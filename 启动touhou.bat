@echo off
setlocal
chcp 65001 >nul
title TouHou
if not exist "%~dp0touhou.exe" (
    echo 请将完整压缩包解压到同一个目录后再启动。
    pause
    exit /b 1
)
start "" /D "%~dp0" "%~dp0touhou.exe"
exit /b %ERRORLEVEL%
