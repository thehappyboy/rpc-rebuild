# Runtime read-only probe against the local Demo (simulated) 793 supervisor.
# Connects via Coops/CCAPI, enumerates station state. Sends NO control commands and changes NO application type.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.RSystem")
$sys = [Activator]::CreateInstance($t)
$target = "127.0.0.1"

function Show($label, [scriptblock]$sb) {
  try { $v = & $sb; if ($null -eq $v) { $v = "<null>" }; Write-Output ("{0} = {1}" -f $label, $v) }
  catch { $e = $_.Exception; while ($e.InnerException -and -not $e.Message) { $e = $e.InnerException }; Write-Output ("{0} !! {1}: {2}" -f $label, $e.GetType().Name, $e.Message) }
}

Write-Output ("time=" + (Get-Date -Format o) + " target=" + $target)
$t.GetMethod("ConnectToController").Invoke($sys, @($target))
Show "IsConnected" { $sys.IsConnected() }
Show "Simulation" { $sys.Simulation() }
Show "UniqueID" { $sys.UniqueID }
$names = $sys.GetStationNameList()
Write-Output ("StationCount=" + $names.Count + " Stations=" + ($names -join ","))
if ($names.Count -gt 1) { foreach ($n in $names) { Write-Output ("  candidate: " + $n) } }

$station = $null
foreach ($n in $names) {
  try { $s = $sys.FindStationByName($n) } catch { Write-Output ("FindStationByName(" + $n + ") !! " + $_.Exception.InnerException.Message); continue }
  if ($s -ne $null) {
    $station = $s; $foundName = $n
    Write-Output ("Found station object for: " + $n + " (type=" + $s.GetType().FullName + ")")
  }
}

if ($station -ne $null) {
  $s = $station
  Write-Output "--- station identity / state ---"
  Show "StationName" { $s.get_StationName() }
  Show "ApplicationName" { $s.get_ApplicationName() }
  Show "ApplicationType" { $s.get_ApplicationType() }
  Show "LoadState" { $s.get_LoadState() }
  Show "TestState" { $s.get_TestState() }
  Show "RequestedTestState" { $null = $null; $msg = $null; $s.RequestedTestState([ref]$msg) }
  Show "ProgramState" { $s.get_ProgramState() }
  Show "ProgramStateParameter" { $p = $s.get_ProgramStateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "TestStateParameter" { $p = $s.get_TestStateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "RequestedTestStateParameter" { $p = $s.get_RequestedTestStateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "ControllingApplicationParameter" { $p = $s.get_ControllingApplicationParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "MinHydraulicPowerState" { $s.get_MinHydraulicPowerState() }
  Show "MaxHydraulicPowerState" { $s.get_MaxHydraulicPowerState() }
  Show "MinPowerStateParameter" { $p = $s.get_MinPowerStateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "MaxPowerStateParameter" { $p = $s.get_MaxPowerStateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "TestControlChangeLock" { $s.get_TestControlChangeLock() }
  Show "OverrunCount" { $s.get_OverrunCount() }
  Show "CStopsEnabled" { $s.get_CStopsEnabled() }
  Show "CStopInterlocks.Count" { $s.get_CStopInterlocks().Count }
  Show "MasterSpan.Target" { $s.get_MasterSpan().get_Target().Value }
  Show "LocalControlEnableParm.State" { $s.get_LocalControlEnableParm().State }
  Show "PowerInterlock.StateParameter.State" { $s.get_PowerInterlock().get_StateParameter().State }
  Show "ProgramStopInterlock.StateParameter.State" { $s.get_ProgramStopInterlock().get_StateParameter().State }
  Show "ProgramHoldInterlock.StateParameter.State" { $s.get_ProgramHoldInterlock().get_StateParameter().State }
  Show "GateInterlock.StateParameter.State" { $s.get_GateInterlock().get_StateParameter().State }

  Write-Output "--- main power ---"
  $mp = $s.get_MainPower()
  Show "MainPower.Type" { $mp.GetType().FullName }
  Show "MainPower.Name" { $mp.Name }
  Show "MainPower.IsReadOnly" { $mp.get_IsReadOnly() }
  Show "MainPower.NumStates" { $mp.get_NumStates() }
  Show "MainPower.PowerType" { $mp.get_PowerType() }
  Show "MainPower.StateParameter" { $p = $mp.get_StateParameter(); "Name=" + $p.Name + " Count=" + $p.Count + " Keys=" + (@($p.Keys) -join "|") + " Values=" + (@($p.Values) -join "|") }
  Show "MainPower.IsConnectedToMainPower" { $mp.get_IsConnectedToMainPower() }
  Show "MainPower.Properties" { ($mp.GetType().GetProperties() | %{ $_.Name }) -join "," }

  Write-Output "--- objects / signals ---"
  Show "Signals.Count" { $s.get_Signals().Count }
  Show "Signals.Keys(first 40)" { (@($s.get_Signals().Keys) | Select-Object -First 40) -join "," }
  Show "Channels.Total" { $s.GetAllObjects([MTS.Controller.ICCAPI.IChannel]).Count }
  Show "ControlModes.Total" { $s.GetAllObjects([MTS.Controller.ICCAPI.IControlMode]).Count }
  Show "SetpointGroups.Total" { $s.GetAllObjects([MTS.Controller.ICCAPI.ISetpointGroup]).Count }
  Show "Powers.Total" { $s.GetAllObjects([MTS.Controller.ICCAPI.IPower]).Count }
  Show "Interlocks.Total" { $s.GetAllObjects([MTS.Controller.ICCAPI.IInterlock]).Count }
  try {
    $chans = $s.GetAllObjects([MTS.Controller.ICCAPI.IChannel])
    $i = 0
    foreach ($k in $chans.Keys) {
      foreach ($c in $chans[$k]) { if ($i -lt 8) { Write-Output ("  Channel: " + $k + " -> " + $c.GetType().Name + " name=" + $c.Name) }; $i++ }
    }
    Write-Output ("  Channel entries enumerated=" + $i)
  } catch { Write-Output ("  channel enum !! " + $_.Exception.Message) }
  try {
    $cms = $s.GetAllObjects([MTS.Controller.ICCAPI.IControlMode])
    $i = 0
    foreach ($k in $cms.Keys) {
      foreach ($cm in $cms[$k]) {
        if ($i -lt 12) {
          $sp = $null; $span = $null
          try { $sp = $cm.get_Setpoint().Value } catch {}
          try { $span = $cm.get_Span().Value } catch {}
          Write-Output ("  ControlMode: " + $k + " name=" + $cm.Name + " setpoint=" + $sp + " span=" + $span + " modeId=" + $cm.get_ModeId() + " spLocked=" + $cm.get_SetpointIsLocked() + " spanLocked=" + $cm.get_SpanIsLocked())
        }
        $i++
      }
    }
    Write-Output ("  ControlMode entries enumerated=" + $i)
  } catch { Write-Output ("  controlmode enum !! " + $_.Exception.Message) }
} else {
  Write-Output "No station object found."
}
try { $sys.DisconnectFromController(); Write-Output "DISCONNECT_OK" } catch { Write-Output ("DISCONNECT !! " + $_.Exception.InnerException.Message) }
