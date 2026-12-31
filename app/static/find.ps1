# ReSpark gateway finder — run in PowerShell (Windows 10/11) on your home Wi-Fi.
$sn = "__SN__"
$tk = "__TK__"
$api = "https://respark.cc"
$gw = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
       Sort-Object RouteMetric | Select-Object -First 1).NextHop
$subs = @()
if ($gw) {
  $p = (($gw -split '\.')[0..2] -join '.')
  $subs += $p
  if ($p -ne '10.9.8') { $subs += '10.9.8' }
} else {
  $subs = @('10.9.8')
}
foreach ($sub in $subs) {
  Write-Host "Searching network $sub.0/24 for the gateway (usually under a minute)..."
  $found = $null
  for ($i = 1; $i -le 254; $i++) {
    $ip = "$sub.$i"
    $c = New-Object System.Net.Sockets.TcpClient
    try {
      $r = $c.BeginConnect($ip, 34522, $null, $null)
      if ($r.AsyncWaitHandle.WaitOne(300) -and $c.Connected) { $found = $ip; $c.Close(); break }
    } catch {}
    $c.Close()
  }
  if ($found) {
    Write-Host ""
    Write-Host "  GATEWAY FOUND - $found" -ForegroundColor Green
    Write-Host "  Reported to respark.cc - step 3 on the setup page now has your IP ready."
    try { Invoke-RestMethod -Method Post -Uri "$api/api/gwip?sn=$sn&ip=$found" -Headers @{ 'X-Respark-Token' = $tk } -TimeoutSec 10 | Out-Null } catch {}
    Write-Host ""
    Write-Host "  Next: open https://respark.cc/start and copy the step 3 command."
    exit 0
  }
}
Write-Host ""
Write-Host "  Gateway not found. Checklist:" -ForegroundColor Yellow
Write-Host "   1. The gateway has power and is connected to your home internet (cable or Wi-Fi)."
Write-Host "   2. This computer is on your home Wi-Fi - not a guest network or phone hotspot."
Write-Host "   3. If your router isolates devices (IoT VLAN / AP isolation), join the Wi-Fi the"
Write-Host "      gateway itself broadcasts (its name and password are the serial number on the"
Write-Host "      label) and run this command again."
Write-Host "   Still stuck? Take a screenshot and message us - a human will answer."
exit 1
