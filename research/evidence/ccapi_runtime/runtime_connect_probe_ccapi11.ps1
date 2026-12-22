# Read-only runtime probe: connect to the local Demo (simulated) 793 supervisor via Coops/CCAPI.
# Loads managed assemblies from the install dir (32-bit PowerShell). Does not send any control/write command.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi11"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.RSystem")
$sys = [Activator]::CreateInstance($t)
$target = "127.0.0.1"

function Dump-Exc($ex) {
  $e = $ex
  while ($e -ne $null) {
    $msg = $e.Message
    if ($e.InnerException -and $e -is [Reflection.TargetInvocationException]) { $e = $e.InnerException; continue }
    Write-Output ("  EXC " + $e.GetType().FullName + ": " + $msg)
    if ($e.StackTrace) { Write-Output ("    at " + (($e.StackTrace -split "`n")[0]).Trim()) }
    $e = $e.InnerException
  }
}

Write-Output ("target=" + $target + " time=" + (Get-Date -Format o))
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
  $t.GetMethod("ConnectToController").Invoke($sys, @($target))
  Write-Output ("CONNECT_OK elapsed_ms=" + $sw.ElapsedMilliseconds)
} catch {
  Write-Output ("CONNECT_FAIL elapsed_ms=" + $sw.ElapsedMilliseconds)
  Dump-Exc $_.Exception
}

try { Write-Output ("IsConnected=" + $t.GetMethod("IsConnected").Invoke($sys, @())) } catch { Write-Output "IsConnected FAIL"; Dump-Exc $_.Exception }
try { Write-Output ("Simulation=" + $t.GetMethod("Simulation").Invoke($sys, @())) } catch { Write-Output "Simulation FAIL"; Dump-Exc $_.Exception }
try { Write-Output ("UniqueID=" + $t.GetMethod("get_UniqueID").Invoke($sys, @())) } catch { Write-Output "UniqueID FAIL"; Dump-Exc $_.Exception }
try {
  $list = $t.GetMethod("GetStationNameList").Invoke($sys, @())
  Write-Output ("StationCount=" + $list.Count)
  foreach ($n in $list) { Write-Output ("  Station: " + $n) }
} catch { Write-Output "GetStationNameList FAIL"; Dump-Exc $_.Exception }
try { $r = $t.GetMethod("DisconnectFromController").Invoke($sys, @()); Write-Output "DISCONNECT_OK" } catch { Write-Output "DISCONNECT_FAIL"; Dump-Exc $_.Exception }
