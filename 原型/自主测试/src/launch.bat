@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "SCRIPT=observer_start.py"
if /i "%~1"=="play" set "SCRIPT=play_b.py"
if /i "%~1"=="roles" set "SCRIPT=play_roles.py"
if /i "%~1"=="mixed" set "SCRIPT=play_mixed.py"
if /i "%~1"=="duel" set "SCRIPT=play_duel.py"
set "BIN=%HORSE_GAME_PYTHON%"
if not defined BIN if /i "%CONDA_DEFAULT_ENV%"=="tabletop_game" set "BIN=%CONDA_PREFIX%\python.exe"
if not defined BIN if exist "%USERPROFILE%\.conda\environments.txt" (
  for /f "usebackq eol=# delims=" %%P in ("%USERPROFILE%\.conda\environments.txt") do (
    if /i "%%~nxP"=="tabletop_game" if exist "%%P\python.exe" set "BIN=%%P\python.exe"
  )
)
if defined BIN goto :direct
where conda >nul 2>&1
if not errorlevel 1 goto :conda
where py >nul 2>&1
if not errorlevel 1 goto :py
set "BIN=python"
:direct
"%BIN%" -B "%SCRIPT%"
goto :finish
:conda
call conda run --no-capture-output -n tabletop_game python -B "%SCRIPT%"
goto :finish
:py
py -3 -B "%SCRIPT%"
:finish
set "CODE=%ERRORLEVEL%"
popd
exit /b %CODE%
