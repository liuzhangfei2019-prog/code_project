@echo off
setlocal

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$pids = @(); " ^
  "if (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue) { " ^
  "  $pids = Get-NetTCPConnection -LocalPort 8501 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique " ^
  "} " ^
  "if (-not $pids -or $pids.Count -eq 0) { " ^
  "  $lines = netstat -ano | Select-String ':8501'; " ^
  "  foreach ($line in $lines) { " ^
  "    $parts = ($line.ToString() -split '\s+') | Where-Object { $_ }; " ^
  "    if ($parts.Length -ge 5) { $pids += [int]$parts[-1] } " ^
  "  } " ^
  "} " ^
  "$pids = $pids | Sort-Object -Unique; " ^
  "foreach ($procId in $pids) { try { Stop-Process -Id $procId -Force -ErrorAction Stop } catch {} }; " ^
  "Write-Output 'Web UI server on port 8501 has been stopped.'"

exit /b 0
