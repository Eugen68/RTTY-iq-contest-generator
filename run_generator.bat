@echo off
rem ---------------------------------------------------------------------------
rem  RTTY IQ contest generator - lansator pentru Windows
rem
rem  Dublu-click: intreaba durata, numarul de statii, schimbul si seed-ul,
rem  apoi scrie fisierele in folderul "out" si il deschide.
rem
rem  Din linia de comanda, parametrii merg direct la generator, de exemplu:
rem      run_generator.bat --minutes 10 --seed 1 --simple -o out
rem      run_generator.bat --help
rem
rem  La prima rulare creeaza un mediu Python local (.venv) si instaleaza
rem  numpy si scipy in el. Rularile urmatoare il refolosesc.
rem ---------------------------------------------------------------------------
setlocal EnableExtensions
cd /d "%~dp0"
title RTTY IQ contest generator

if not exist "rtty_contest\__init__.py" goto :no_package

set "VPY=%~dp0.venv\Scripts\python.exe"
if exist "%VPY%" goto :check_deps

rem --- Cauta Python (lansatorul "py" sau python.exe) --------------------------
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=py -3"
if defined PY goto :make_venv
python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set "PY=python"
if defined PY goto :make_venv
goto :no_python

:make_venv
echo Prima rulare: creez mediul Python local in .venv ...
%PY% -m venv "%~dp0.venv"
if errorlevel 1 goto :venv_failed

:check_deps
"%VPY%" -c "import numpy, scipy" >nul 2>nul
if not errorlevel 1 goto :ready
echo Instalez numpy si scipy (o singura data, dureaza putin) ...
"%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto :pip_failed

:ready
rem --- Cu parametri: ii trimite direct generatorului --------------------------
if "%~1"=="" goto :interactive
"%VPY%" generate_rtty_contest.py %*
exit /b %errorlevel%

rem --- Fara parametri: intreaba ---------------------------------------------
:interactive
echo.
echo  Generator concurs RTTY simulat (fisier IQ WAV + ground truth)
echo  Apasa Enter pentru valoarea dintre paranteze.
echo.
set "MIN=60"
set /p "MIN=  Durata in minute [60]: "
set "ST=100"
set /p "ST=  Numar de statii [100]: "
set "EXC=1"
set /p "EXC=  Schimb: 1 = 599 + numar (WPX), 2 = 599 + zona CQ (CQ WW) [1]: "
set "SIMPLE=n"
set /p "SIMPLE=  QSO-uri simple, fara pile-up si repetari? d/n [n]: "
set "SEED="
set /p "SEED=  Seed (gol = aleator): "

set "ARGS=--minutes %MIN% --stations %ST% -o out"
if "%EXC%"=="2" set "ARGS=%ARGS% --exchange cqzone"
if /i "%SIMPLE%"=="d" set "ARGS=%ARGS% --simple"
if /i "%SIMPLE%"=="da" set "ARGS=%ARGS% --simple"
if not "%SEED%"=="" set "ARGS=%ARGS% --seed %SEED%"

echo.
echo  python generate_rtty_contest.py %ARGS%
echo.
"%VPY%" generate_rtty_contest.py %ARGS%
if errorlevel 1 goto :gen_failed
echo.
echo  Gata. Fisierele sunt in folderul "out".
if exist "out" start "" "out"
pause
exit /b 0

rem --- Erori ----------------------------------------------------------------
:no_package
echo EROARE: nu gasesc folderul rtty_contest langa acest fisier .bat.
echo Dezarhiveaza tot ZIP-ul intr-un folder si ruleaza .bat-ul de acolo,
echo nu direct din interiorul arhivei.
pause
exit /b 1

:no_python
echo EROARE: nu gasesc Python 3.9 sau mai nou.
echo Instaleaza-l de la https://www.python.org/downloads/
echo si bifeaza "Add python.exe to PATH" la instalare, apoi ruleaza din nou.
pause
exit /b 1

:venv_failed
echo EROARE: nu am putut crea mediul Python local (.venv).
pause
exit /b 1

:pip_failed
echo EROARE: instalarea numpy/scipy a esuat. Verifica conexiunea la internet.
echo Sterge folderul .venv si ruleaza din nou.
pause
exit /b 1

:gen_failed
echo.
echo Generarea a esuat (vezi mesajul de mai sus).
pause
exit /b 1
