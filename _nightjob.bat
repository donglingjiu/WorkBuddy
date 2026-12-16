@echo off
cd /d C:\Users\ghfan\WorkBuddy
set PY=.venv\Scripts\python.exe
if not exist data\logs mkdir data\logs
%PY% tools\transcribe.py --model small >> data\logs\night.log 2>&1
%PY% tools\digest.py >> data\logs\night.log 2>&1
