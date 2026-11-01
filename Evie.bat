@echo off
rem Starts Evie hands-free, or shows her if she's already running.
rem Double-click this file, or use it for a shortcut.
cd /d "%~dp0"
rem She runs with no console window, because closing that window would close her.
rem Stop Evie.bat is how to close her.
if "%~1"=="hidden" goto hidden
.venv\Scripts\pythonw.exe -m orion.start
exit /b
:hidden
chcp 65001 >nul
title Evie
call scripts\backup.bat
set tries=0
set after_game=
:start
echo %date% %time% Evie started>> evie.log
.venv\Scripts\python.exe -m orion --listen %after_game% 2>> evie.log
rem 0 means she was closed on purpose or is already running.
if %errorlevel%==0 exit /b
rem 42 means a game started: she closed herself, and comes back when it ends.
if %errorlevel%==42 goto game
rem Anything else is a crash.
set /a tries+=1
if %tries% lss 10 (
    timeout /t 5 /nobreak >nul
    goto start
)
echo %date% %time% Evie keeps crashing, so she was left off.>> evie.log
exit /b
:game
.venv\Scripts\python.exe -m orion.game 2>> evie.log
set tries=0
set after_game=--after-game
goto start
