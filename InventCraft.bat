@echo off
rem Launch InventCraft using the project's virtual environment.
setlocal
set "HERE=%~dp0"
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%inventcraft.py" %*
endlocal
