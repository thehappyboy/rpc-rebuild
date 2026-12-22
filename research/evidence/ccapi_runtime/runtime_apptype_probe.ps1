# Runtime ApplicationType probe against the local Demo (simulated) 793 supervisor.
# Tests switching the client station application's ApplicationType (Monitor/Summary/Control) and whether a
# minimal setpoint jam (current value 0.0) is accepted or rejected in each role. Local simulator only.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.RSystem")
$sys = [Activator]::CreateInstance($t)

function Show($label, [scriptblock]$sb) {
  try { $v = & $sb; if ($null -eq $v) { $v = "<null>" }; Write-Output ("{0} = {1}" -f $label, $v) }
  catch { $e = $_.Exception; while ($e.InnerException -and ($e -is [Reflection.TargetInvocationException] -or $e -is [Management.Automation.MethodInvocationException])) { $e = $e.InnerException }; Write-Output ("{0} !! {1}: {2}" -f $label, $e.GetType().Name, $e.Message) }
}

Write-Output ("time=" + (Get-Date -Format o))
$sys.ConnectToController("127.0.0.1")
Show "Simulation" { $sys.Simulation() }
$st = $sys.FindStationByName("demo.cfg")
Write-Output ("Found station: " + ($null -ne $st) + " initial ApplicationType=" + $st.get_ApplicationType())

$a = $st.GetAllObjects([MTS.Controller.ICCAPI.IObject], $true)
$ch = $null
foreach ($k in $a.Keys) { foreach ($o in $a[$k]) { if (($o -is [MTS.Controller.ICCAPI.IChannel]) -and ($k -eq "Ch 1")) { $ch = $o } } }
Write-Output ("Chosen channel: " + $k + " type=" + $ch.GetType().Name)

$at = [MTS.Controller.ICCAPI.ApplicationType]
$roles = @([MTS.Controller.ICCAPI.ApplicationType]::Monitor, [MTS.Controller.ICCAPI.ApplicationType]::Summary, [MTS.Controller.ICCAPI.ApplicationType]::Control)
foreach ($role in $roles) {
  Write-Output ("=== set ApplicationType " + $role + " (" + [int]$role + ") ===")
  Show "set_ApplicationType" { $st.set_ApplicationType($role); "ok" }
  Show "get_ApplicationType" { $st.get_ApplicationType() }
  Show "IsConnected" { $sys.IsConnected() }
  Show "LoadState" { $st.get_LoadState() }
  Show "TestState" { $st.get_TestState() }
  Show "ProgramState" { $st.get_ProgramState() }
  Show "ActiveMode.Setpoint" { $ch.get_ActiveMode().get_Setpoint().Value }
  Show "ActiveMode.Span" { $ch.get_ActiveMode().get_Span().Value }
  Show "ActiveMode.SpLocked/SpanLocked" { "sp=" + $ch.get_ActiveMode().get_SetpointIsLocked() + " span=" + $ch.get_ActiveMode().get_SpanIsLocked() }
  Show "Command.Value" { $ch.get_Command().Value }
  Show "JamSetpointToValue(0.0) [current value]" { $ch.get_ActiveMode().JamSetpointToValue([double]0.0).ToString() }
  Show "Setpoint after jam" { $ch.get_ActiveMode().get_Setpoint().Value }
  Show "JamSpanToValue(1.0) [current value]" { $ch.get_ActiveMode().JamSpanToValue([double]1.0); "returned" }
  Show "Span after jam" { $ch.get_ActiveMode().get_Span().Value }
  Show "Signal Ch 1 Command" { $st.get_Signals()["Ch 1 Command"].Value }
  Show "GetHighCommand on LocalPower" { $lp=$ch.get_LocalPower(); if($null -eq $lp){"<null>"}else{$lp.GetHighCommand().Name.ToString() + " type=" + $lp.GetHighCommand().GetType().Name} }
}
Write-Output "=== restore ApplicationType Control ==="
Show "set Control" { $st.set_ApplicationType([MTS.Controller.ICCAPI.ApplicationType]::Control); "ok" }
Show "get_ApplicationType" { $st.get_ApplicationType() }
$sys.DisconnectFromController()
Write-Output "DISCONNECT_OK"
