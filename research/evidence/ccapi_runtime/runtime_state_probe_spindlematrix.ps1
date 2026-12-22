# Runtime read-only state probe against the local Demo (simulated) 793 supervisor.
# Reads station/channel/power/interlock state objects. Sends NO control commands and sets NO parameters.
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
  catch { $e = $_.Exception; if ($e.InnerException) { $e = $e.InnerException }; Write-Output ("{0} !! {1}: {2}" -f $label, $e.GetType().Name, $e.Message) }
}
function ListVals($p) { if ($null -eq $p) { return "<null>" }; try { return (@($p.Values) | %{ $_.ToString() }) -join "|" } catch { return "ERR " + $_.Exception.Message } }

Write-Output ("time=" + (Get-Date -Format o))
$sys.ConnectToController("127.0.0.1")
Show "Simulation" { $sys.Simulation() }
$st = $sys.FindStationByName("Spindle Matrix.cfg")
Write-Output "--- station summary ---"
Show "ApplicationType" { $st.get_ApplicationType() }
Show "LoadState" { $st.get_LoadState() }
Show "TestState" { $st.get_TestState() }
Show "RequestedTestState" { $m=$null; $st.RequestedTestState([ref]$m) }
Show "ProgramState" { $st.get_ProgramState() }
Show "ProgramStateParameter" { ListVals $st.get_ProgramStateParameter() }
Show "TestStateParameter" { ListVals $st.get_TestStateParameter() }
Show "RequestedTestStateParameter" { ListVals $st.get_RequestedTestStateParameter() }
Show "ControllingApplicationParameter" { ListVals $st.get_ControllingApplicationParameter() }
Show "MinHydraulicPowerState" { $st.get_MinHydraulicPowerState() }
Show "MaxHydraulicPowerState" { $st.get_MaxHydraulicPowerState() }
Show "MinPowerStateParameter" { ListVals $st.get_MinPowerStateParameter() }
Show "MaxPowerStateParameter" { ListVals $st.get_MaxPowerStateParameter() }
Show "TestControlChangeLock" { $st.get_TestControlChangeLock() }
Show "CStopsEnabled" { $st.get_CStopsEnabled() }
Show "LocalControlEnableParm.State" { $st.get_LocalControlEnableParm().State }
Show "PowerInterlock" { $i=$st.get_PowerInterlock(); "state=" + $i.get_StateParameter().State + " override=" + $i.get_OverrideParameter().State + " signal=" + $i.get_InterlockSignal().Value }
Show "ProgramStopInterlock" { $i=$st.get_ProgramStopInterlock(); "state=" + $i.get_StateParameter().State + " override=" + $i.get_OverrideParameter().State + " signal=" + $i.get_InterlockSignal().Value }
Show "ProgramHoldInterlock" { $i=$st.get_ProgramHoldInterlock(); "state=" + $i.get_StateParameter().State + " override=" + $i.get_OverrideParameter().State + " signal=" + $i.get_InterlockSignal().Value }
Show "GateInterlock" { $i=$st.get_GateInterlock(); if($null -eq $i){"<null>"}else{"state=" + $i.get_StateParameter().State} }
Show "MainPower" { $mp=$st.get_MainPower(); if($null -eq $mp){"<null>"}else{"type=" + $mp.GetType().Name + " readonly=" + $mp.get_IsReadOnly() + " states=" + (ListVals $mp.get_StateParameter())} }
Show "MasterSpan" { $ms=$st.get_MasterSpan(); if($null -eq $ms){"<null>"}else{"target=" + $ms.get_Target().Value} }
Show "CStopInterlocks" {
  $l = $st.get_CStopInterlocks(); $out = @(); foreach($i in $l){ $out += ("state=" + $i.get_StateParameter().State + ",override=" + $i.get_OverrideParameter().State + ",signal=" + $i.get_InterlockSignal().Value) }; ($out -join "; ")
}

$all = $st.GetAllObjects([MTS.Controller.ICCAPI.IObject], $true)
Write-Output ("--- objects total=" + $all.Count + " ---")
foreach ($k in $all.Keys) {
  foreach ($o in $all[$k]) {
    $tn = $o.GetType().Name
    if ($o -is [MTS.Controller.ICCAPI.IChannel]) {
      Write-Output ("CHANNEL key=" + $k + " type=" + $tn + " channelType=" + $o.get_Type() + " rtRate=" + $o.get_RTExecutionRate() + " rwSG=" + $o.get_HasReadWriteSegmentGenerator())
      Show ("  " + $k + ".ActiveMode") { $am=$o.get_ActiveMode(); if($null -eq $am){"<null>"}else{"name=" + $am.Name + " modeId=" + $am.get_ModeId() + " setpoint=" + $am.get_Setpoint().Value + " span=" + $am.get_Span().Value + " spLocked=" + $am.get_SetpointIsLocked() + " spanLocked=" + $am.get_SpanIsLocked() + " spRamp=" + $am.get_SetpointRampTime() + " spanRamp=" + $am.get_SpanRampTime()} }
      Show ("  " + $k + ".ControlModes") { $cms=$o.get_ControlModes(); $out=@(); foreach($ck in $cms.Keys){ foreach($cm in $cms[$ck]){ $out += ($ck + ":" + $cm.GetType().Name + ":modeId=" + $cm.get_ModeId() + ":sp=" + $cm.get_Setpoint().Value + ":span=" + $cm.get_Span().Value + ":locked=" + $cm.get_SetpointIsLocked() + "/" + $cm.get_SpanIsLocked()) } }; ($out -join "; ") }
      Show ("  " + $k + ".LocalPower") { $lp=$o.get_LocalPower(); if($null -eq $lp){"<null>"}else{"type=" + $lp.GetType().Name + " readonly=" + $lp.get_IsReadOnly() + " numStates=" + $lp.get_NumStates() + " powerType=" + $lp.get_PowerType() + " connectedToMain=" + $lp.get_IsConnectedToMainPower() + " states=" + (ListVals $lp.get_StateParameter())} }
      Show ("  " + $k + ".Command/ActiveFeedback/Error") { "cmd=" + $o.get_Command().Value + " fb=" + $o.get_ActiveFeedback().Value + " err=" + $o.get_Error().Value }
      Show ("  " + $k + ".SetpointIsLocked/SpanIsLocked") { "sp=" + $o.get_SetpointIsLocked() + " span=" + $o.get_SpanIsLocked() }
    }
    elseif ($o -is [MTS.Controller.ICCAPI.IMainPower]) {
      Write-Output ("MAINPOWER key=" + $k + " type=" + $tn + " readonly=" + $o.get_IsReadOnly() + " numStates=" + $o.get_NumStates() + " powerType=" + $o.get_PowerType() + " states=" + (ListVals $o.get_StateParameter()))
    }
    elseif ($o -is [MTS.Controller.ICCAPI.ILocalPower]) {
      Write-Output ("LOCALPOWER key=" + $k + " type=" + $tn + " readonly=" + $o.get_IsReadOnly() + " numStates=" + $o.get_NumStates() + " powerType=" + $o.get_PowerType() + " connectedToMain=" + $o.get_IsConnectedToMainPower() + " states=" + (ListVals $o.get_StateParameter()))
    }
    elseif ($o -is [MTS.Controller.ICCAPI.IPower]) {
      Write-Output ("POWER key=" + $k + " type=" + $tn + " readonly=" + $o.get_IsReadOnly() + " numStates=" + $o.get_NumStates() + " powerType=" + $o.get_PowerType() + " states=" + (ListVals $o.get_StateParameter()))
    }
    elseif ($o -is [MTS.Controller.ICCAPI.IInterlock]) {
      Write-Output ("INTERLOCK key=" + $k + " type=" + $tn + " state=" + $o.get_StateParameter().State + " override=" + $o.get_OverrideParameter().State + " signal=" + $o.get_InterlockSignal().Value)
    }
    elseif ($o -is [MTS.Controller.ICCAPI.ISetpointGroup]) {
      Show ("SETPOINTGROUP key=" + $k) { "type=" + $tn + " target=" + $o.get_Target().Value + " min=" + $o.get_MinTarget().Value + " max=" + $o.get_MaxTarget().Value + " modes=" + ((@($o.get_ControlModes()) | %{ $_.Name }) -join "|") }
    }
    elseif ($o -is [MTS.Controller.ICCAPI.IControlMode]) {
      Show ("CONTROLMODE key=" + $k) { "type=" + $tn + " modeId=" + $o.get_ModeId() + " sp=" + $o.get_Setpoint().Value + " span=" + $o.get_Span().Value + " spLocked=" + $o.get_SetpointIsLocked() + " spanLocked=" + $o.get_SpanIsLocked() }
    }
  }
}
Write-Output "--- signals (name = value) ---"
$sigs = $st.get_Signals()
foreach ($sk in $sigs.Keys) {
  try { $v = $sigs[$sk].Value; Write-Output ("  " + $sk + " = " + $v) } catch { Write-Output ("  " + $sk + " !! " + $_.Exception.Message) }
}
$sys.DisconnectFromController()
Write-Output "DISCONNECT_OK"
