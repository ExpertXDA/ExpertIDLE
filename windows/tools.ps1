param([ValidateSet('tests','visual','diagnostics')][string]$Mode='diagnostics')
$ErrorActionPreference='Stop'
try {
    $root=Join-Path $env:LOCALAPPDATA 'Programs\ExpertIDLE'
    if($env:EXPERTIDLE_INSTALL_ROOT){$root=$env:EXPERTIDLE_INSTALL_ROOT}
    $state=Get-Content -LiteralPath (Join-Path $root 'current.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $release=Join-Path $root $state.release; $python=Join-Path (Join-Path $root $state.runtime) 'Scripts\python.exe'
    $env:PYTHONUTF8='1';$env:PYTHONIOENCODING='utf-8';$env:EXPERTIDLE_BASE_PYTHON=$state.base_python
    Set-Location -LiteralPath $release
    switch($Mode){
        'tests' {& $python 'tools\run_tests.py' '--gui'}
        'visual' {
            & $python -c 'import PIL' 2>$null
            if($LASTEXITCODE -ne 0){
                Write-Host 'Для GIF нужна библиотека Pillow в окружении приложения.'
                $answer=Read-Host 'Установить Pillow из PyPI? [Y/N]'
                if($answer -notin @('Y','y','Д','д')){exit 2}
                & $python -m pip install --only-binary=:all: -r requirements-test.txt
                if($LASTEXITCODE -ne 0){exit $LASTEXITCODE}
            }
            & $python 'tools\visual_check.py'
        }
        'diagnostics' {& $python 'diagnostics.py'}
    }
    exit $LASTEXITCODE
} catch {Write-Host 'Сначала установите ExpertIDLE через ExpertIDLE-Setup.exe.';Write-Host $_.Exception.Message;exit 1}
