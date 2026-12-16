@echo off
chcp 65001 >nul
title RAX3000M NAND 固件一键推送 GitHub 并云编译（方式 A）
cd /d "%~dp0"
python "%~dp0scripts\push_and_build_github.py" --interactive
echo.
pause
