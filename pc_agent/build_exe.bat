@echo off
rem Build desk_agent.exe with PyInstaller in a temporary venv (deleted afterwards).
rem   build_exe.bat          -> dist\desk_agent\desk_agent.exe   (folder; recommended)
rem   build_exe.bat onefile  -> dist\desk_agent.exe              (single file)
rem Versions are pinned so a later release cannot silently change the build.
setlocal
cd /d "%~dp0"
set BUILD=%TEMP%\desk_agent_build
if exist "%BUILD%" rmdir /s /q "%BUILD%"
set ONEFILE=
if /i "%~1"=="onefile" set ONEFILE=1
py -3.12 -m venv "%BUILD%\venv" || goto :fail
"%BUILD%\venv\Scripts\python" -m pip install -q pillow==13.0.0 hidapi==0.15.0 pywebview==6.2.1 pythonnet==3.2.1 pyinstaller==6.22.3 || goto :fail
"%BUILD%\venv\Scripts\pyinstaller" --noconfirm --distpath dist --workpath "%BUILD%\work" desk_agent.spec || goto :fail
rmdir /s /q "%BUILD%"
if defined ONEFILE (echo done: %~dp0dist\desk_agent.exe) else (echo done: %~dp0dist\desk_agent\desk_agent.exe)
exit /b 0
:fail
echo build failed
exit /b 1
