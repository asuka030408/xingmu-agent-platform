@echo off
wsl.exe --cd "%~dp0." -- bash ./local_ai/start_cli.sh %*
