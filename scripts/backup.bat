@echo off
rem Keeps a full copy of Evie on this PC, her memory included. It stays out of OneDrive.
rem It only copies, never deletes: a file lost by accident stays safe in the backup.
rem Her memory is replaced with the current one, so "oublie" and /wipe reach the backup too.
rem Left out because they rebuild by themselves: her Python setup, window and file list.
robocopy "%~dp0.." "%USERPROFILE%\Evie Backup" /E /XD .venv .window-chrome __pycache__ .pytest_cache /XF file_index.sqlite file_index.sqlite.new /R:1 /W:1 /NFL /NDL /NJH /NJS /NP >nul
