@echo off
rem The Test Panel: the whole suite at full power, with a Pause button.
setlocal
set "HERE=%~dp0"
start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%tools\test_panel.py"
endlocal
