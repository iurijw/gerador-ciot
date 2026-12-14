@echo off
cd /d "%~dp0"
set "CLOUDFLARED=%LOCALAPPDATA%\Cloudflared\cloudflared.exe"
if not exist "%CLOUDFLARED%" set "CLOUDFLARED=cloudflared"
echo.
echo  Gerador de CIOT pela internet (Cloudflare Tunnel)
echo  O endereco https://....trycloudflare.com aparece abaixo, no quadro do cloudflared.
echo  Fechar esta janela derruba o tunel.
echo.
if exist GeradorCIOT.exe (
  start "Gerador de CIOT" GeradorCIOT.exe
) else (
  start "Gerador de CIOT" cmd /k uv run python -m app
)
"%CLOUDFLARED%" tunnel --no-autoupdate --url http://127.0.0.1:8765
pause
