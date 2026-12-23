@echo off
cd /d C:\Users\ghfan\WorkBuddy
cmd /c ".\.venv\Scripts\python.exe -u -m backend.main 1>data\logs\backend_out.log 2>>data\logs\backend_err.log"

