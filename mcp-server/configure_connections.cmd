@echo off
chcp 65001 >nul
title CRM and DeepSeek Setup
"%~dp0.venv\Scripts\python.exe" "%~dp0configure_deepseek.py"
"%~dp0.venv\Scripts\python.exe" "%~dp0configure.py"
pause
