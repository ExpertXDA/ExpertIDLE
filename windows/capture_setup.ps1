param([string]$Output='')
$ErrorActionPreference='Stop'
if(-not $Output){$Output=Join-Path $env:TEMP 'ExpertIDLE-native-visual-check'}
[void][IO.Directory]::CreateDirectory($Output)
$process=Start-Process -FilePath (Join-Path $PSScriptRoot 'ExpertIDLE.SetupHost.exe') -ArgumentList @('--self-test',('"'+$Output+'"')) -Wait -PassThru
exit $process.ExitCode
