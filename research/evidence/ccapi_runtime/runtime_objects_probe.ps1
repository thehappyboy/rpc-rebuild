# Runtime read-only object enumeration probe against the local Demo (simulated) 793 supervisor.
# Connects via Coops/CCAPI, enumerates station objects and reads state. Sends NO control commands.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.dll"))
$icc = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.RSystem")
$sys = [Activator]::CreateInstance($t)

function Show($label, [scriptblock]$sb) {
  try { $v = & $sb; if ($null -eq $v) { $v = "<null>" }; Write-Output ("{0} = {1}" -f $label, $v) }
  catch { $e = $_.Exception; if ($e.InnerException) { $e = $e.InnerException }; Write-Output ("{0} !! {1}: {2}" -f $label, $e.GetType().Name, $e.Message) }
}
function Call-Generic($obj, [string]$name, [type]$argType, [object[]]$extraArgs) {
  $ms = $obj.GetType().GetMethods() | ?{ $_.Name -eq $name -and $_.IsGenericMethodDefinition }
  foreach ($m in $ms) {
    if ($m.GetGenericArguments().Count -eq 1) {
      $p = $m.GetParameters()
      if ($p.Count -eq $extraArgs.Count -and (-not ($p.Count -gt 0 -and $p[0].ParameterType -ne [bool]))) {
        $g = $m.MakeGenericMethod($argType)
        return $g.Invoke($obj, $extraArgs)
      }
    }
  }
  throw ("no matching generic overload for " + $name + "(" + $argType.Name + ")")
}
function Enum-List($obj, [string]$label, [type]$itype, [scriptblock]$fmt) {
  try {
    $res = Call-Generic $obj "GetAllObjects" $itype @()
    $total = 0; $shown = 0
    foreach ($k in $res.Keys) {
      foreach ($item in $res[$k]) {
        $total++
        if ($shown -lt 24) { Write-Output ("  [{0}] key={1} :: {2}" -f $itype.Name, $k, (& $fmt $item)); $shown++ }
      }
    }
    Write-Output ("{0}: total={1}" -f $label, $total)
  } catch { Write-Output ("{0} !! {1}" -f $label, $_.Exception.Message) }
}

$sys.ConnectToController("127.0.0.1")
Write-Output ("Simulation=" + $sys.Simulation() + " Stations=" + ($sys.GetStationNameList() -join ","))
$st = $sys.FindStationByName("demo.cfg")
if ($null -eq $st) { Write-Output "station not found"; $sys.DisconnectFromController(); return }

Write-Output "--- IObject dictionary (non-generic) ---"
Show "GetAllObjects(IObject,true).Count" { $d = $st.GetAllObjects([MTS.Controller.ICCAPI.IObject], $true); $script:allobj = $d; $d.Count }
Show "GetAllObjects(IObject,false).Count" { $st.GetAllObjects([MTS.Controller.ICCAPI.IObject], $false).Count }
if ($script:allobj) {
  $i = 0
  foreach ($k in $script:allobj.Keys) {
    foreach ($o in $script:allobj[$k]) {
      if ($i -lt 70) { Write-Output ("  obj key={0} type={1} name={2}" -f $k, $o.GetType().Name, $o.Name) }
      $i++
    }
  }
  Write-Output ("  total objects=" + $i)
}

Write-Output "--- typed lists ---"
Enum-List $st "IChannel" ([MTS.Controller.ICCAPI.IChannel]) { param($c) "type=" + $c.GetType().Name + " name=" + $c.Name + " fullName=" + $c.FullName }
Enum-List $st "IControlMode" ([MTS.Controller.ICCAPI.IControlMode]) { param($cm) $sp=$null; $span=$null; try{$sp=$cm.get_Setpoint().Value}catch{}; try{$span=$cm.get_Span().Value}catch{}; "name=" + $cm.Name + " setpoint=" + $sp + " span=" + $span + " modeId=" + $cm.get_ModeId() + " spLocked=" + $cm.get_SetpointIsLocked() + " spanLocked=" + $cm.get_SpanIsLocked() + " type=" + $cm.GetType().Name }
Enum-List $st "ISetpointGroup" ([MTS.Controller.ICCAPI.ISetpointGroup]) { param($g) $tg=$null;$mn=$null;$mx=$null; try{$tg=$g.get_Target().Value}catch{}; try{$mn=$g.get_MinTarget().Value}catch{}; try{$mx=$g.get_MaxTarget().Value}catch{}; "name=" + $g.Name + " target=" + $tg + " min=" + $mn + " max=" + $mx + " modes=" + ((@($g.get_ControlModes()) | %{ $_.Name }) -join "|") + " type=" + $g.GetType().Name }
Enum-List $st "IPower" ([MTS.Controller.ICCAPI.IPower]) { param($pw) $p=$pw.get_StateParameter(); "name=" + $pw.Name + " type=" + $pw.GetType().Name + " isReadOnly=" + $pw.get_IsReadOnly() + " numStates=" + $pw.get_NumStates() + " powerType=" + $pw.get_PowerType() + " stateKeys=" + (@($p.Keys) -join "|") + " stateValues=" + (@($p.Values) -join "|") }
Enum-List $st "IInterlock" ([MTS.Controller.ICCAPI.IInterlock]) { param($il) "name=" + $il.Name + " type=" + $il.GetType().Name + " state=" + $il.get_StateParameter().State + " override=" + $il.get_OverrideParameter().State + " signal=" + $il.get_InterlockSignal().Value }
Enum-List $st "IMainPower" ([MTS.Controller.ICCAPI.IMainPower]) { param($mp) "name=" + $mp.Name + " isReadOnly=" + $mp.get_IsReadOnly() + " numStates=" + $mp.get_NumStates() + " state=" + (@($mp.get_StateParameter().Values) -join "|") }
Enum-List $st "ILocalPower" ([MTS.Controller.ICCAPI.ILocalPower]) { param($lp) "name=" + $lp.Name + " isReadOnly=" + $lp.get_IsReadOnly() + " connectedToMain=" + $lp.get_IsConnectedToMainPower() + " state=" + (@($lp.get_StateParameter().Values) -join "|") }
Enum-List $st "ISequence" ([MTS.Controller.ICCAPI.ISequence]) { param($sq) "name=" + $sq.Name + " type=" + $sq.GetType().Name }
Enum-List $st "ISignal" ([MTS.Controller.ICCAPI.ISignal]) { param($sg) "name=" + $sg.Name }

Write-Output "--- station fields via reflection ---"
foreach ($f in $st.GetType().GetFields([Reflection.BindingFlags]"Instance,NonPublic,Public")) {
  if ($f.Name -match "power|interlock|span|main|gate") {
    try { $v = $f.GetValue($st); Write-Output ("  field " + $f.Name + " (" + $f.FieldType.Name + ") = " + $(if($null -eq $v){"<null>"}else{$v.GetType().Name})) } catch { Write-Output ("  field " + $f.Name + " !! " + $_.Exception.Message) }
  }
}
$sys.DisconnectFromController()
Write-Output "DISCONNECT_OK"
