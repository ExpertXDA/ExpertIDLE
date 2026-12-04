param([string]$Output='')
$ErrorActionPreference='Stop'
if(-not $Output){$Output=Join-Path $env:LOCALAPPDATA ('ExpertIDLE\verification\windows-'+(Get-Date -Format 'yyyyMMdd-HHmmss'))}
[void][IO.Directory]::CreateDirectory($Output)
try {
    $root=Join-Path $env:LOCALAPPDATA 'Programs\ExpertIDLE'
    if($env:EXPERTIDLE_INSTALL_ROOT){$root=$env:EXPERTIDLE_INSTALL_ROOT}
    $state=Get-Content -LiteralPath (Join-Path $root 'current.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $release=Join-Path $root $state.release
    $python=Join-Path (Join-Path $root $state.runtime) 'Scripts\python.exe'
    if(-not (Test-Path -LiteralPath $python)){throw 'Не найдено окружение установленной программы.'}
    $env:PYTHONUTF8='1';$env:PYTHONIOENCODING='utf-8'
    $env:EXPERTIDLE_BASE_PYTHON=$state.base_python
    & $python (Join-Path $release 'tools\native_visual_check.py') --output (Join-Path $Output 'qt')
    $qtExit=$LASTEXITCODE
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $release 'windows\setup.ps1') -VisualCheck -Evidence (Join-Path $Output 'setup')
    $native=Get-Content -LiteralPath (Join-Path $Output 'setup\native-ui-report.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    @{qt_exit=$qtExit;setup_status=$native.status;native_visual_review='NOT_RUN';presented_fps='NOT_RUN';output=$Output} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Output 'summary.json') -Encoding UTF8
    Write-Host "Материалы проверки: $Output"
    Write-Host 'Снимки и DPI-проверки не заменяют оценку чёткости и измерение FPS дисплея.'
    if($qtExit -ne 0 -or $native.status -eq 'FAIL'){exit 1}
    exit 0
} catch {
    @{status='BLOCKED';reason=$_.Exception.Message} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Output 'blocked.json') -Encoding UTF8
    Write-Host $_.Exception.Message;Write-Host "Отчёт: $Output";exit 2
}
