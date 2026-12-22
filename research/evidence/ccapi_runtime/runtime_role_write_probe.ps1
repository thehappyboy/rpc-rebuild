# Runtime ApplicationType / write-role probe against the local Demo (simulated) 793 supervisor.
# On the local simulator only: rotates ApplicationType and checks whether a non-zero setpoint jam
# (0.1 then back to 0.0) is accepted by the controller for Monitor/Summary/Control roles.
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
Write-Output ("Initial ApplicationType after FindStationByName = " + $st.get_ApplicationType())
$a = $st.GetAllObjects([MTS.Controller.ICCAPI.IObject], $true)
$ch = $null; $chKey = $null
foreach ($k in $a.Keys) { foreach ($o in $a[$k]) { if (($o -is [MTS.Controller.ICCAPI.IChannel]) -and ($k -eq "Ch 1")) { $ch = $o; $chKey = $k } } }
Write-Output ("Chosen channel: " + $chKey + " type=" + $ch.GetType().Name)

foreach ($role in @([MTS.Controller.ICCAPI.ApplicationType]::Monitor, [MTS.Controller.ICCAPI.ApplicationType]::Summary, [MTS.Controller.ICCAPI.ApplicationType]::Control)) {
  Write-Output ("=== role " + $role + " (" + [int]$role + ") ===")
  Show "set_ApplicationType" { $st.set_ApplicationType($role); "ok" }
  Show "get_ApplicationType" { $st.get_ApplicationType() }
  Show "setpoint before" { $ch.get_ActiveMode().get_Setpoint().Value }
  Show "JamSetpointToValue(0.1)" { $ch.get_ActiveMode().JamSetpointToValue([double]0.1).ToString() }
  Start-Sleep -Milliseconds 400
  Show "setpoint after jam 0.1" { $ch.get_ActiveMode().get_Setpoint().Value }
  Show "Ch 1 Command signal" { $st.get_Signals()["Ch 1 Command"].Value }
  Show "Ch 1 Active Feedback" { $ch.get_ActiveFeedback().Value }
  Show "JamSetpointToValue(0.0) restore" { $ch.get_ActiveMode().JamSetpointToValue([double]0.0).ToString() }
  Start-Sleep -Milliseconds 400
  Show "setpoint after restore" { $ch.get_ActiveMode().get_Setpoint().Value }
}

Write-Output "=== enum acceptance check (Unknown, Manager) ==="
foreach ($role in @([MTS.Controller.ICCAPI.ApplicationType]::Unknown, [MTS.Controller.ICCAPI.ApplicationType]::Manager)) {
  Show ("set " + $role) { $st.set_ApplicationType($role); "ok -> " + $st.get_ApplicationType() }
}
Show "restore Control" { $st.set_ApplicationType([MTS.Controller.ICCAPI.ApplicationType]::Control); "now " + $st.get_ApplicationType() }
Show "setpoint final" { $ch.get_ActiveMode().get_Setpoint().Value }
$sys.DisconnectFromController()
Write-Output "DISCONNECT_OK"
