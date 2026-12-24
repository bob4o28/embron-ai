# install-on-laptop.ps1 - copy Embron from this PC to the laptop and install it there.
# Started by install-on-laptop.cmd. Uses the ssh and scp that come with Windows. Safe to run again (it updates).
param([string]$User, [string]$Laptop)
$ErrorActionPreference = "Stop"
$saved = "$env:LOCALAPPDATA\embron-laptop.txt"
$old = if (Test-Path $saved) { (Get-Content $saved -Raw).Trim() -split "@" } else { @("", "") }

# your own settings, if you made a my-setup.conf (see my-setup.conf.example)
$mine = @{}
$mySetup = "$PSScriptRoot\my-setup.conf"
if (Test-Path $mySetup) {
  foreach ($l in [IO.File]::ReadAllLines($mySetup)) {
    if ($l -match '^\s*([A-Z_]+)\s*=\s*"?([^"]*?)"?\s*$' -and $Matches[2]) { $mine[$Matches[1]] = $Matches[2] }
  }
}

Write-Host ""
Write-Host "Embron: copy to the laptop and install" -ForegroundColor Cyan
Write-Host ""
if (-not (Test-Path "$PSScriptRoot\laptop\embron-setup.sh")) {
  Write-Host "The 'laptop' folder is not next to this file. Unzip the whole ZIP file first (right-click, Extract All)." -ForegroundColor Red; exit 1
}
foreach ($exe in "ssh", "scp") {
  if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) {
    Write-Host "Windows' '$exe' is missing. Settings > System > Optional features > add 'OpenSSH Client', then run this again." -ForegroundColor Red; exit 1
  }
}

# 1. where the laptop is
if (-not $Laptop) {
  foreach ($h in (@($old[1]) + ("$($mine.LAPTOP)" -split "[,;\s]+") | Where-Object { $_ } | Select-Object -Unique)) {
    Write-Host "Looking for the laptop at $h ... " -NoNewline
    $t = New-Object Net.Sockets.TcpClient
    try { $up = $t.ConnectAsync($h, 22).Wait(4000) } catch { $up = $false } finally { $t.Dispose() }
    if ($up) { Write-Host "found" -ForegroundColor Green; $Laptop = $h; break } else { Write-Host "no answer" }
  }
}
if (-not $Laptop -and -not $old[1] -and -not $mine.LAPTOP) {
  $Laptop = (Read-Host "The laptop's Tailscale name or its address on your network (for example my-laptop or 192.168.1.20)").Trim()
}
if (-not $Laptop) {
  Write-Host "The laptop did not answer on SSH. Check that it is on, then on the laptop run:  sudo systemctl enable --now ssh" -ForegroundColor Red; exit 1
}

if ($Laptop -notmatch '^[A-Za-z0-9][A-Za-z0-9.:-]*$') { Write-Host "'$Laptop' is not a computer name or address." -ForegroundColor Red; exit 1 }

# 2. who you are there
if (-not $User) {
  $hint = if ($old[0]) { " [Enter = $($old[0])]" } else { "" }
  $User = Read-Host "Your user name on the laptop (type 'whoami' in its terminal to see it)$hint"
  if (-not $User) { $User = $old[0] }
}
if ($User -notmatch '^[a-z_][a-z0-9_.-]*$') { Write-Host "'$User' is not a Linux user name (small letters, no spaces)." -ForegroundColor Red; exit 1 }

# 3. pack: the laptop folder, the worker's token, this PC's address (used to reach and wake it) and your own settings
$tmp = Join-Path $env:TEMP "embron-kit-$PID"
$kit = "$tmp\embron-kit"
New-Item -ItemType Directory -Force $tmp | Out-Null
try {
  Copy-Item "$PSScriptRoot\laptop" $kit -Recurse
  $lines = @()
  $cf = "$env:USERPROFILE\CadForge\app\cadforge.json"
  if (Test-Path $cf) { $lines += "CADFORGE_TOKEN=" + (Get-Content $cf -Raw | ConvertFrom-Json).token }
  else { Write-Host "[!!] The desktop part is not installed yet (install-cadforge.ps1), so there is no token to pass on." -ForegroundColor Yellow }
  foreach ($k in $mine.Keys) { if ($k -notin "LAPTOP", "COMFY_DIR", "LIGHTRAG_DIR", "LIGHTCRAFT_DIR", "PHOTO_ROOTS", "CADFORGE_TOKEN") { $lines += "$k=$($mine[$k])" } }
  # the network card that leads to the router; a cable goes before Wi-Fi, because only a cable can wake the PC
  $net = Get-NetIPConfiguration -ErrorAction SilentlyContinue |
    Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq "Up" -and $_.InterfaceDescription -notmatch "Tailscale|WireGuard|TAP-|Hyper-V|VirtualBox|VMware" } |
    Sort-Object { $_.NetAdapter.PhysicalMediaType -ne "802.3" } | Select-Object -First 1
  if ($net) {
    $ip = $net.IPv4Address | Select-Object -First 1
    $bytes = [Net.IPAddress]::Parse($ip.IPAddress).GetAddressBytes()
    foreach ($i in 0..3) { $bytes[$i] = $bytes[$i] -bor (255 -shr [Math]::Min(8, [Math]::Max(0, $ip.PrefixLength - 8 * $i))) }
    $found = [ordered]@{ DESKTOP_IP = $ip.IPAddress; DESKTOP_MAC = $net.NetAdapter.MacAddress -replace "-", ":"; WOL_BROADCAST = $bytes -join "." }
    foreach ($k in $found.Keys) { if (-not $mine[$k]) { $lines += "$k=$($found[$k])" } }
  }
  [IO.File]::WriteAllText("$kit\from-desktop.txt", (($lines -join "`n") + "`n"))

  # 4. copy, then install
  Write-Host ""
  Write-Host "Step 1 of 2: copying to $User@$Laptop" -ForegroundColor Cyan
  Write-Host "Type your laptop password when asked. Nothing shows while you type; that is normal."
  Write-Host "The first time it asks 'Are you sure you want to continue connecting?': type yes."
  & scp -q -r $kit "${User}@${Laptop}:"
  if ($LASTEXITCODE) { Write-Host "Copying did not work (see the line above). Usually a wrong user name or password: run this again." -ForegroundColor Red; exit 1 }
  [IO.File]::WriteAllText("$env:LOCALAPPDATA\embron-laptop.txt", "$User@$Laptop")
  Write-Host "Copied to the folder embron-kit in your home folder." -ForegroundColor Green
  Write-Host ""
  Write-Host "Step 2 of 2: installing on the laptop" -ForegroundColor Cyan
  Write-Host "Type the same password again (once to connect, once for sudo)."
  & ssh -t "${User}@${Laptop}" "cd embron-kit && chmod 600 from-desktop.txt && sudo bash embron-setup.sh"
  if ($LASTEXITCODE) { Write-Host "The install stopped early (see above). You can run this again." -ForegroundColor Red; exit 1 }
} finally {
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
