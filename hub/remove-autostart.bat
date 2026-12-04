@echo off
powershell -NoProfile -Command "Remove-Item -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Startup')+'\SCODE Hub.lnk')"
echo SCODE Hub autostart removed.
pause
