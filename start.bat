@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
) else (
    set "PY_EXE=python"
)

echo ================================================================
echo   正在启动循证数核临床科研统计交叉验证系统 (V1.2) ...
echo   提示: 首次打开若需自定义品牌名或模型端点，请复制 .env.example 为 .env
echo ================================================================

"%PY_EXE%" -m researchstat.web --host 127.0.0.1 --port 8000 --open
pause
