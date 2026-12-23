@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\runtime"
python.exe -B -P -m pscad_light serve-project
exit /b %ERRORLEVEL%
