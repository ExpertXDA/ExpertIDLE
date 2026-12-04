# Legacy developer-only entry. Starts a precompiled native executable.
$ErrorActionPreference='Stop'
$source=$env:EXPERTIDLE_SETUP_PACKAGE
if(-not $source){$source=Split-Path -Parent $PSScriptRoot}
& (Join-Path $source 'windows\setup.ps1') -Package $source
