# Compatibility entry for local developer bundles. No dynamic compilation.
param([string]$Package='', [string]$Destination='', [switch]$VisualCheck, [string]$Evidence='')
$ErrorActionPreference='Stop'
$hostExe=Join-Path $PSScriptRoot 'ExpertIDLE.SetupHost.exe'
if(-not (Test-Path -LiteralPath $hostExe)){throw 'Нет готового GUI-host. Запустите новый компактный Setup.exe.'}
if($VisualCheck){
    if(-not $Evidence){$Evidence=Join-Path $env:TEMP ('ExpertIDLE-Visual-'+[Guid]::NewGuid().ToString('N'))}
    $process=Start-Process -FilePath $hostExe -ArgumentList ('--self-test "'+$Evidence+'"') -PassThru -Wait
}else{
    if(-not $Package){$Package=Split-Path -Parent $PSScriptRoot}
    if(-not (Test-Path -LiteralPath $Package -PathType Container)){throw 'Для обновления файлом .eidupdate используйте меню ExpertIDLE или компактный Setup.exe.'}
    $process=Start-Process -FilePath $hostExe -ArgumentList ('--package "'+$Package+'"') -PassThru -Wait
}
$global:EIDHostExitCode=$process.ExitCode
if($process.ExitCode -ne 0){exit $process.ExitCode}
