@echo off
chcp 65001 >nul
setlocal enableextensions
cd /d "%~dp0"
title Hyperframes Manager - build

set "SYSPY="
py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul && set "SYSPY=py -3"
if not defined SYSPY python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul && set "SYSPY=python"
if not defined SYSPY (
  echo [!] Не знайдено Python 3.10 або новішого. Встанови з https://www.python.org/downloads/windows/
  echo     і познач "Add python.exe to PATH".
  pause
  exit /b 1
)

echo [1/3] Готую віртуальне середовище...
if exist ".venv" if not exist ".venv\Scripts\python.exe" rmdir /s /q .venv
if not exist ".venv\Scripts\python.exe" %SYSPY% -m venv .venv || goto :fail
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip >nul

echo [2/3] Встановлюю бібліотеки...
"%PY%" -m pip install -U pywebview pyinstaller pywin32 || goto :fail

echo [3/3] Збираю Hyperframes-Manager.exe...
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed --name "Hyperframes-Manager" ^
  --icon icon.ico --add-data "ui.html;." --add-data "icon.png;." --hidden-import hfm_core --hidden-import win32com.propsys --hidden-import win32com.shell app.py || goto :fail

echo.
echo Готово: %~dp0dist\Hyperframes-Manager.exe
echo Надішли цей файл Claude в чат - він викладе його на сайт.
explorer "%~dp0dist"
pause
exit /b 0

:fail
echo.
echo [!] Збирання не вдалося. Скопіюй текст помилки вище й надішли Claude.
pause
exit /b 1
