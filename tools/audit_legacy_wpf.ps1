# BUILD-MACHINE audit only. NEVER executed by Setup.exe or install_worker.py.
# This keeps the old compiler failure reproducible with the correct reference set.
param([Parameter(Mandatory=$true)][string]$ReferenceAssemblies,[Parameter(Mandatory=$true)][string]$Compiler,[Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$references=@('mscorlib.dll','System.dll','System.Core.dll','WindowsBase.dll','PresentationCore.dll','PresentationFramework.dll','System.Xaml.dll')
$args=@('/nologo','/target:library','/warn:4','/warnaserror+','/out:'+$Output)
foreach($name in $references){$path=Join-Path $ReferenceAssemblies $name;if(-not (Test-Path $path)){throw ('Missing build-time reference: '+$path)};$args+='/reference:'+$path}
$args+=(Join-Path $root 'docs\legacy-wpf\setup_visual.cs')
& $Compiler @args
if($LASTEXITCODE -ne 0){throw 'Legacy WPF source audit failed'}
