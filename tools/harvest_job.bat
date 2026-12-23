@echo off
cd /d C:\Users\ghfan\WorkBuddy
cmd /c ".\.venv\Scripts\python.exe harvest_docs.py 1>>data\logs\harvest.log 2>>data\logs\harvest.log"
