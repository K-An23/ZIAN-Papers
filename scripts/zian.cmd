@echo off
setlocal
rem ZIAN-Papers folder-tree CLI wrapper for Windows (ASCII only: cmd.exe mangles UTF-8 here).
rem Usage (any working directory):
rem   scripts\zian.cmd folders create --path "Topic/Subtopic"
rem   scripts\zian.cmd folders list
rem   scripts\zian.cmd status
rem Python resolution order: ZIAN_PYTHON > conda env zian-papers > python on PATH > py -3

set "ZIAN_CLI=%~dp0zian.py"

if defined ZIAN_PYTHON if exist "%ZIAN_PYTHON%" goto use_zian_python
if exist "E:\syn_anaconda\envs\zian-papers\python.exe" goto use_conda
where python >nul 2>nul
if not errorlevel 1 goto use_python
where py >nul 2>nul
if not errorlevel 1 goto use_py
goto no_python

:use_zian_python
"%ZIAN_PYTHON%" "%ZIAN_CLI%" %*
goto done

:use_conda
"E:\syn_anaconda\envs\zian-papers\python.exe" "%ZIAN_CLI%" %*
goto done

:use_python
python "%ZIAN_CLI%" %*
goto done

:use_py
py -3 "%ZIAN_CLI%" %*
goto done

:no_python
echo [zian] No Python interpreter found. Set ZIAN_PYTHON to a python.exe path. 1>&2
exit /b 3

:done
exit /b %ERRORLEVEL%
