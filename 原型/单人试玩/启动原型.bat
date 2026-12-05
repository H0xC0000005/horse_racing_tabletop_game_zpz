@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto :location_error
set "PYTHONPATH=%CD%\src"
set "PYTHONUTF8=1"
set "HG_PYTHON_CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
if not defined HORSE_GAME_CONDA_ENV set "HORSE_GAME_CONDA_ENV=tabletop_game"

if defined HORSE_GAME_PYTHON goto :try_override

rem Conda registers named environments even when its command is not on PATH.
set "HG_PREFIX="
if /i "%CONDA_DEFAULT_ENV%"=="%HORSE_GAME_CONDA_ENV%" if defined CONDA_PREFIX set "HG_PREFIX=%CONDA_PREFIX%"
if not defined HG_PREFIX if exist "%USERPROFILE%\.conda\environments.txt" (
    for /f "usebackq eol=# delims=" %%P in ("%USERPROFILE%\.conda\environments.txt") do (
        if /i "%%~nxP"=="%HORSE_GAME_CONDA_ENV%" if exist "%%P\python.exe" if not defined HG_PREFIX set "HG_PREFIX=%%~fP"
    )
)

set "HG_CONDA="
if defined CONDA_EXE if exist "%CONDA_EXE%" set "HG_CONDA=%CONDA_EXE%"
if not defined HG_CONDA (
    where conda >nul 2>&1
    if not errorlevel 1 set "HG_CONDA=conda"
)
if not defined HG_CONDA if defined HG_PREFIX (
    for %%C in ("%HG_PREFIX%\..\..\condabin\conda.bat") do if exist "%%~fC" set "HG_CONDA=%%~fC"
)
if defined HG_CONDA (
    call "%HG_CONDA%" run --no-capture-output -n "%HORSE_GAME_CONDA_ENV%" python -c "%HG_PYTHON_CHECK%" >nul 2>&1
    if not errorlevel 1 goto :run_conda
)

rem Use the registered environment's interpreter if the Conda runner is unavailable.
if defined HG_PREFIX (
    "%HG_PREFIX%\python.exe" -c "%HG_PYTHON_CHECK%" >nul 2>&1
    if not errorlevel 1 goto :run_prefix
)
py -3 -c "%HG_PYTHON_CHECK%" >nul 2>&1
if not errorlevel 1 goto :run_py
python -c "%HG_PYTHON_CHECK%" >nul 2>&1
if not errorlevel 1 goto :run_python

echo Could not find a working Python 3.9 or newer.
echo Install Python 3.11 or newer from python.org and make py or python available.
goto :configuration_error

:try_override
"%HORSE_GAME_PYTHON%" -c "%HG_PYTHON_CHECK%" >nul 2>&1
if not errorlevel 1 goto :run_override
echo Could not run Python from HORSE_GAME_PYTHON.
echo Use the full path to a Python 3.9+ executable, or clear the setting to auto-detect Python.
goto :configuration_error

:run_override
"%HORSE_GAME_PYTHON%" -B -m horse_game %*
goto :complete

:run_conda
call "%HG_CONDA%" run --no-capture-output -n "%HORSE_GAME_CONDA_ENV%" python -B -m horse_game %*
goto :complete

:run_prefix
"%HG_PREFIX%\python.exe" -B -m horse_game %*
goto :complete

:run_py
py -3 -B -m horse_game %*
goto :complete

:run_python
python -B -m horse_game %*

:complete
set "HG_EXIT_CODE=%ERRORLEVEL%"
popd
if not "%HG_EXIT_CODE%"=="0" if "%~1"=="" pause
exit /b %HG_EXIT_CODE%

:configuration_error
popd
if "%~1"=="" pause
exit /b 1

:location_error
echo Could not open the game folder. Extract the complete repository and try again.
if "%~1"=="" pause
exit /b 1
