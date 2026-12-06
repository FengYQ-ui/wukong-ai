@echo off
chcp 65001 >nul
title Model Provider Setup
"%~dp0.venv\Scripts\python.exe" "%~dp0configure_provider.py"
pause
