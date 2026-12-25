# install-cadforge.ps1 - set up the CadForge text-to-CAD worker on the AI desktop.
# Run in PowerShell from this folder:   powershell -ExecutionPolicy Bypass -File .\install-cadforge.ps1
# Re-running is safe: it keeps cadforge.json (and its token) and the jobs folder.
$ErrorActionPreference = "Stop"
$Root = "$env:USERPROFILE\CadForge"
$App  = "$Root\app"
# your own settings, if you made a my-setup.conf (see my-setup.conf.example)
$mine = @{}
$mySetup = "$PSScriptRoot\..\my-setup.conf"
if (Test-Path $mySetup) {
  foreach ($l in [IO.File]::ReadAllLines($mySetup)) {
    if ($l -match '^\s*([A-Z_]+)\s*=\s*"?([^"]*?)"?\s*$' -and $Matches[2]) { $mine[$Matches[1]] = $Matches[2] }
  }
}
New-Item -ItemType Directory -Force $App, "$Root\jobs" | Out-Null

Write-Host "== Copying the app to $App"
Copy-Item "$PSScriptRoot\cadforge\*.py", "$PSScriptRoot\..\laptop\voice.py", "$PSScriptRoot\..\laptop\backup.py" $App -Force
New-Item -ItemType Directory -Force "$App\runners" | Out-Null
Copy-Item "$PSScriptRoot\cadforge\runners\*" "$App\runners" -Force
Copy-Item "$PSScriptRoot\start-cadforge.pyw", "$PSScriptRoot\run-tests.ps1" $Root -Force

Write-Host "== Python environment (CadQuery needs Python 3.10-3.13; using 3.12)"
if (-not (Test-Path "$Root\venv\Scripts\python.exe")) { py -3.12 -m venv "$Root\venv" }
& "$Root\venv\Scripts\python.exe" -m pip install -q --upgrade pip
& "$Root\venv\Scripts\python.exe" -m pip install -q "cadquery==2.8.*" "matplotlib==3.*" "scipy==1.*" "pypdfium2==5.*"
& "$Root\venv\Scripts\python.exe" -c "import cadquery; print('  CadQuery', cadquery.__version__)"

if (-not (Test-Path "$Root\voice\hear\READY") -and -not (Test-Path "$Root\no-voice")) {
  Write-Host "== Voice"
  $a = Read-Host "Let this PC do the voice while it is awake? Faster than the laptop. It downloads 800 MB once. [Y/n]"
  if ($a -match '^[Nn]') { New-Item -ItemType File -Force "$Root\no-voice" | Out-Null; Write-Host "  Later: & `"$Root\venv\Scripts\python.exe`" desktop\voice_setup.py" }
  else { & "$Root\venv\Scripts\python.exe" "$PSScriptRoot\voice_setup.py"; if ($LASTEXITCODE) { Write-Host "  [!!] Embron works without it: the laptop does the voice" } }
}

Write-Host "== Settings"
$conf = "$App\cadforge.json"
$c = if (Test-Path $conf) { Get-Content $conf -Raw | ConvertFrom-Json } else { [pscustomobject]@{} }
if ("$($c.token)".Length -lt 16) {
  $b = New-Object byte[] 24
  $rng = [Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($b); $rng.Dispose()
  $tok = -join ($b | ForEach-Object { $_.ToString("x2") })
  $c | Add-Member -Force token $tok
}
foreach ($kv in @{ bind = "0.0.0.0"; port = 6710; model = "qwen/qwen3.5-9b"; vision_model = "qwen/qwen3.5-9b";
                   lmstudio_url = "http://127.0.0.1:1234/v1"; allow_sleep = $true }.GetEnumerator()) {
  if ($null -eq $c.($kv.Key) -or $kv.Key -eq "bind") { $c | Add-Member -Force $kv.Key $kv.Value }
}
foreach ($kv in @{ comfy_dir = $mine.COMFY_DIR; lightrag_dir = $mine.LIGHTRAG_DIR; lightcraft_dir = $mine.LIGHTCRAFT_DIR }.GetEnumerator()) {
  if ($kv.Value -and -not $c.($kv.Key)) { $c | Add-Member -Force $kv.Key $kv.Value }
}
if ($mine.PHOTO_ROOTS -and -not $c.photo_roots) { $c | Add-Member -Force photo_roots @($mine.PHOTO_ROOTS -split ";" | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
# written without a BOM: Python's json refuses a file that starts with one
[IO.File]::WriteAllText($conf, ($c | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
Write-Host "  $conf  (it holds the token: keep it to yourself)"

Write-Host "== Firewall: port 6710 only from Tailscale and the home network (needs admin; skipped otherwise)"
try {
  Remove-NetFirewallRule -DisplayName "CadForge worker" -ErrorAction SilentlyContinue
  New-NetFirewallRule -DisplayName "CadForge worker" -Direction Inbound -Protocol TCP -LocalPort 6710 `
    -RemoteAddress 100.64.0.0/10,LocalSubnet -Action Allow -Profile Any | Out-Null
  Write-Host "  rule added"
} catch { Write-Host "  [!!] run this script once as Administrator to add the firewall rule" }

Write-Host "== Start at logon (Task Scheduler, no window)"
$action  = New-ScheduledTaskAction -Execute "$Root\venv\Scripts\pythonw.exe" -Argument "`"$Root\start-cadforge.pyw`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set     = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "CadForge worker" -Action $action -Trigger $trigger -Settings $set -Force | Out-Null
Remove-Item "$Root\start-cadforge.ps1" -ErrorAction SilentlyContinue   # older version, ran in a window
# an older worker may still be running: stop it so the new version can take the port
Stop-ScheduledTask -TaskName "CadForge worker" -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalPort 6710 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
  $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.OwningProcess)"
  if ($p.CommandLine -match "server\.py") { Stop-Process -Id $p.ProcessId -Force }
}
Start-ScheduledTask -TaskName "CadForge worker"
Start-Sleep 6
try {
  $h = Invoke-RestMethod http://127.0.0.1:6710/health -Headers @{Authorization = "Bearer $($c.token)"} -TimeoutSec 5
  Write-Host "  CadForge answers. LM Studio reachable: $($h.lmstudio)"
} catch { Write-Host "  [!!] CadForge did not answer yet - see $Root\cadforge.log" }

Write-Host ""
Write-Host "Next: double-click install-on-laptop.cmd in the kit folder. It copies Embron to the laptop."
Write-Host "Test it:  $Root\venv\Scripts\python.exe $App\cadforge.py `"L bracket 2 mm, legs 50 and 40, 30 wide`""
