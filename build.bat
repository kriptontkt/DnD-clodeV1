@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
echo [1/4] Окружение Python...
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || goto :err
echo [2/4] Библиотеки (aiohttp, pywebview, pyinstaller)...
.venv\Scripts\python -m pip install --disable-pip-version-check -q -r requirements.txt pyinstaller || goto :err
echo [3/4] Тесты...
.venv\Scripts\python -m unittest discover -s tests || goto :err
echo [4/4] Сборка DnD.exe...
.venv\Scripts\pyinstaller --noconfirm --clean --log-level WARN DnD.spec || goto :err
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\DnD -DestinationPath dist\DnD_для_друзей.zip"
echo.
echo ГОТОВО:  dist\DnD\DnD.exe
echo Друзьям: dist\DnD_для_друзей.zip (распаковать и запустить DnD.exe)
pause
exit /b 0
:err
echo.
echo ОШИБКА. Пришлите Claude скриншот этого окна.
pause
exit /b 1
