@echo off
rem Closes Evie completely, even during a game. She has no console window to close.
rem Evie.bat starts her again, and she still starts with Windows.
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'Evie[.]bat\W+hidden|[.]window-chrome' } | ForEach-Object { taskkill /PID $_.ProcessId /T /F }" >nul 2>&1
