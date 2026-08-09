@echo off
chcp 65001 >nul
title 游戏云存档管理器 - 打包工具
echo ============================================
echo   游戏云存档管理器 - PyInstaller 打包脚本
echo ============================================
echo.

:: 检查 Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python，请先安装 Python 3.8+
    echo 下载地址：https://www.python.org/downloads/
    pause
    exit /b 1
)

:: 安装依赖
echo [1/3] 安装依赖...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

:: 安装 PyInstaller
echo [2/3] 安装 PyInstaller...
pip install pyinstaller
if %errorlevel% neq 0 (
    echo [错误] PyInstaller 安装失败
    pause
    exit /b 1
)

:: 打包
echo [3/3] 开始打包...
pyinstaller --onefile --windowed ^
    --name "GameCloudSave" ^
    --add-data "config.py;." ^
    --add-data "webdav.py;." ^
    --add-data "sync.py;." ^
    --hidden-import customtkinter ^
    --hidden-import requests ^
    --hidden-import urllib3 ^
    --collect-all customtkinter ^
    --clean ^
    main.py

if %errorlevel% equ 0 (
    echo.
    echo ============================================
    echo   打包成功！
    echo   可执行文件: dist\GameCloudSave.exe
    echo   将 config.json 放在同一目录即可多电脑共用
    echo ============================================
) else (
    echo.
    echo [错误] 打包失败，请检查错误信息
)

pause
