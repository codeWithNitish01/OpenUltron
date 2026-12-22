@echo off
rem Opens Ultron in its own window. Starts the background app first if it is not running
rem (tray icon near the clock + floating orb; right-click either for options).
cd /d "%~dp0"
start "" "C:\Users\DELL\AppData\Local\Programs\Python\Python313\pythonw.exe" -m ultron.ultron_desktop --open
