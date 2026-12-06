@echo off
chcp 65001 >nul
title Wukong CRM Local Login
"%~dp0.venv\Scripts\python.exe" "%~dp0configure.py"
pause
