@echo off
setlocal
set "ROOT=%~dp0"
cd /d "%ROOT%"

call "%ROOT%stop_webui.cmd" >nul 2>nul

set "PYTHON_EXE="
where python >nul 2>nul && set "PYTHON_EXE=python"
if not defined PYTHON_EXE (
    where py >nul 2>nul && set "PYTHON_EXE=py -3"
)

if not defined PYTHON_EXE (
    echo [ERROR] Python was not found in PATH.
    echo Install Python or open this project with the expected environment first.
    pause
    exit /b 1
)

%PYTHON_EXE% -c "import streamlit" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Missing dependency: streamlit.
    echo Run: %PYTHON_EXE% -m pip install -e .[quant,ui]
    pause
    exit /b 1
)

if not exist "%ROOT%.streamlit" mkdir "%ROOT%.streamlit"
(
    echo [browser]
    echo gatherUsageStats = false
    echo [server]
    echo headless = true
    echo address = "localhost"
    echo port = 8501
) > "%ROOT%.streamlit\config.toml"

start "Quant WebUI Server" cmd /c %PYTHON_EXE% -m streamlit run "%ROOT%scripts\run_quant_webui.py" --server.headless true --browser.gatherUsageStats false --server.port 8501

timeout /t 3 >nul
start "" http://localhost:8501

echo Web UI is starting...
echo Browser URL: http://localhost:8501
echo If you still see an old page, press Ctrl+F5 once.
exit /b 0
