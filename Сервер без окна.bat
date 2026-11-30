@echo off
chcp 65001 >nul
cd /d "%~dp0"
call "Запустить из исходников.bat" --server
pause
