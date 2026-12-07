@echo off
powershell -NoProfile -Command "$p = (Get-NetTCPConnection -LocalPort 8800 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique; if ($p) { $p | ForEach-Object { Stop-Process -Id $_ -Force }; 'Panel parado.' } else { 'El panel no estaba en marcha.' }"
timeout /t 3 >nul
