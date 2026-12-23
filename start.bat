@echo off
rem Opens AI Collaborator in its own window. Closing the window closes the hub once its tasks are done.
rem Without Edge or Chrome it opens in your browser. Close it then with: python hub.py stop
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 hub.py start --app & exit /b)
where pythonw >nul 2>nul && (start "" pythonw hub.py start --app & exit /b)
echo AI Collaborator needs Python 3.10 or newer: https://www.python.org/downloads/
pause
