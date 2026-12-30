# Runs the smoke test of the script or of the .exe, with a time limit:
#   tests\smoketest.ps1 python wireproxy_ui.py
#   tests\smoketest.ps1 dist\WireproxyUI.exe
param([string]$Program, [string]$Script)
$python = (Get-Command python).Source
$browser = @("$env:LOCALAPPDATA\Vivaldi\Application\vivaldi.exe",
             "$env:ProgramFiles\Vivaldi\Application\vivaldi.exe",
             "$env:ProgramFiles\Google\Chrome\Application\chrome.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
$arguments = @($Script, "--smoketest", "`"$python`"", "`"$browser`"", "`"$edge`"") | Where-Object { $_ }
Remove-Item smoketest-errors.txt -ErrorAction SilentlyContinue
$p = Start-Process -FilePath $Program -ArgumentList $arguments -PassThru
$null = $p.Handle   # keeps the exit code readable
$ended = $p.WaitForExit(300000)
if (-not $ended) { $p.Kill() }
if (Test-Path smoketest-errors.txt) { Get-Content smoketest-errors.txt }
if (-not $ended) { Write-Error "smoke test hung (a dialog may be open)"; exit 1 }
if ($p.ExitCode -ne 0) { Write-Error "smoke test failed ($($p.ExitCode))"; exit 1 }
Write-Host "Smoke test passed with $browser and Edge"
