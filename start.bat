@echo off
rem ===================================================================
rem  Capsule Wardrobe - launcher (this file MUST stay pure ASCII)
rem
rem  Why no Chinese text in here:
rem  cmd.exe parses a .bat file line by line using the OEM codepage.
rem  A multi-byte character (Chinese) in the file, combined with a
rem  chcp switch, makes cmd lose its read position inside the file.
rem  The result is a screen full of
rem      "'xxx' is not recognized as an internal or external command"
rem  All user-facing text lives in scripts\serve.py instead.
rem ===================================================================
chcp 65001 >nul 2>&1
cd /d "%~dp0"

if exist "%~dp0.runtime\fastapi\__init__.py" set "PYTHONPATH=%~dp0.runtime;%PYTHONPATH%"

set "PY="
for %%P in (
  "python.exe"
  "%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
) do (
  if not defined PY (
    %%P -c "import fastapi, uvicorn, pydantic_core" >nul 2>&1
    if not errorlevel 1 set "PY=%%~P"
  )
)

if not defined PY (
  echo.
  echo   [ERROR] Could not find a Python with fastapi + uvicorn + pydantic_core.
  echo.
  echo   Install once with:
  echo     python -m pip install -r requirements.txt
  echo   See README.md - section "Startup".
  echo.
  pause
  exit /b 1
)

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
"%PY%" "scripts\serve.py" %*
pause
