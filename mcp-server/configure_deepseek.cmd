@echo off
chcp 65001 >nul
title DeepSeek API Setup
"%~dp0.venv\Scripts\python.exe" "%~dp0configure_deepseek.py"
pause
