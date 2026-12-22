# Runtime controller-name probe against the local Demo (simulated) 793 supervisor.
# Tries the local simulated supervisor under different host names; never targets 148.150.203.* addresses.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.RSystem")

function Dump-Exc($ex) {
  $e = $ex; $msgs = @()
  while ($e -ne $null) {
    if (-not ($e -is [Reflection.TargetInvocationException] -or $e -is [Management.Automation.MethodInvocationException]) -or $e.InnerException -eq $null) { $msgs += ($e.GetType().Name + ": " + $e.Message) }
    $e = $e.InnerException
  }
  return ($msgs -join " <- ")
}

foreach ($name in @("localhost", "127.0.0.1", "10.69.35.180", "no-such-controller.invalid")) {
  Write-Output ("=== target " + $name + " ===")
  $sys = [Activator]::CreateInstance($t)
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try {
    $t.GetMethod("ConnectToController").Invoke($sys, @($name))
    Write-Output ("CONNECT_OK elapsed_ms=" + $sw.ElapsedMilliseconds + " Simulation=" + $sys.Simulation() + " IsConnected=" + $sys.IsConnected() + " Stations=" + ($sys.GetStationNameList() -join ","))
    try { $sys.DisconnectFromController(); Write-Output "DISCONNECT_OK" } catch {}
  } catch {
    Write-Output ("CONNECT_FAIL elapsed_ms=" + $sw.ElapsedMilliseconds + " :: " + (Dump-Exc $_.Exception))
  }
}
