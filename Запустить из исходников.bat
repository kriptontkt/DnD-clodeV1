@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
if not exist .venv\Scripts\python.exe (
  echo Первый запуск: ставлю библиотеки, это минута...
  %PY% -m venv .venv || goto :err
)
.venv\Scripts\python -m pip install --disable-pip-version-check -q -r requirements.txt || goto :err
echo Запускаю DnD Clode. Это окно не закрывайте, пока играете.
.venv\Scripts\python app.py %*
if errorlevel 1 goto :err
exit /b 0
:err
echo.
echo ОШИБКА. Журнал: app.log в этой папке. Пришлите Claude скриншот этого окна.
pause
