@echo off
cd /d C:\Users\ghfan\WorkBuddy
set PYTHONIOENCODING=utf-8
cmd /c ".\.venv\Scripts\python.exe -u harvest_docs.py >>data\logs\harvest.log 2>&1"
