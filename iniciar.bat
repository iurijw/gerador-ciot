@echo off
cd /d "%~dp0"
echo Iniciando Gerador de CIOT...
uv run python -m app
pause
