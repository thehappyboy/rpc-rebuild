# Offline, read-only reflection probe of 793 CCAPI assemblies (32-bit PowerShell).
# Loads managed assemblies from the install dir; makes NO network connections and changes no files/settings.
$ErrorActionPreference = "Stop"
$dir = "C:\Program Files (x86)\MTS 793\ntbin\CCApi"
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Core.dll"))
[void][Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll"))
$asm = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.CCAPI.Oliver.Coops.dll"))
$t = $asm.GetType("MTS.Controller.CCAPI.Oliver.Coops.AppLinkContext")
$obj = [Activator]::CreateInstance($t)
$m = $t.GetMethod("ipFromBoxId")
foreach($sim in @($false,$true)){
  foreach($id in @(0,1,2,15,16,-1)){
    $ip = $null
    $args2 = @([long]$id, [bool]$sim, $ip)
    try { $null = $m.Invoke($obj, $args2); Write-Output ("ipFromBoxId(" + $id + "," + $sim + ") -> " + $args2[2]) }
    catch { $inner = $_.Exception.InnerException; if($inner){ Write-Output ("ipFromBoxId(" + $id + "," + $sim + ") -> EXC " + $inner.GetType().Name + ": " + $inner.Message) } else { Write-Output ("ipFromBoxId(" + $id + "," + $sim + ") -> EXC " + $_.Exception.Message) } }
  }
}
$sd = $asm.GetType("MTS.Controller.CCAPI.Oliver.Coops.SocketDownlink")
foreach($f in @("CoopsPort","SocketPortSize","CHECK_SUM_LEADING","CHECK_SUM_TRAINLING","CHECKSUM_BYTE_LENGTH")){
  $fi = $sd.GetField($f, [Reflection.BindingFlags]"Static,Public,NonPublic")
  Write-Output ("SocketDownlink." + $f + " = " + $fi.GetRawConstantValue())
}
$fi = $t.GetField("MTS_REALTIME_NET_1", [Reflection.BindingFlags]"Static,NonPublic")
Write-Output ("AppLinkContext.MTS_REALTIME_NET_1 = " + $fi.GetRawConstantValue())
$e = [Reflection.Assembly]::LoadFrom((Join-Path $dir "MTS.Controller.ICCAPI.dll")).GetType("MTS.Controller.ICCAPI.ApplicationType")
[Enum]::GetNames($e) | ForEach-Object { Write-Output ("ApplicationType." + $_ + " = " + [int][Enum]::Parse($e,$_)) }
