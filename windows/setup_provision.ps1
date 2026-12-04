param(
    [Parameter(Mandatory=$true)][string]$Package,
    [Parameter(Mandatory=$true)][string]$Destination,
    [Parameter(Mandatory=$true)][string]$Status,
    [Parameter(Mandatory=$true)][string]$NativeStatus,
    [Parameter(Mandatory=$true)][string]$CancelFile,
    [Parameter(Mandatory=$true)][ValidateSet('Online','Offline')][string]$Mode,
    [string]$Bundle,
    [switch]$Desktop,
    [switch]$PrepareOnly
)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$profileRoot = if ($env:EXPERTIDLE_CONFIG_DIR) { $env:EXPERTIDLE_CONFIG_DIR } else { Join-Path $env:LOCALAPPDATA 'ExpertIDLE' }
$profileRoot = [IO.Path]::GetFullPath($profileRoot)
$log = Join-Path $profileRoot 'install.log'
$tempRoot = Split-Path -Parent $NativeStatus
$runtimeSpec = Join-Path $Package 'windows\managed-python.json'
$mutex = $null
$locked = $false
$stage = $null
function Publish([string]$state,[string]$message,[int]$percent) {
    $clean = $message -replace '[\x00\r\n]',' '
    $path = $NativeStatus + '.pending'
    $cancellable = [int]($state -eq 'working')
    [IO.File]::WriteAllText($path,"[Worker]`r`nstatus=$state`r`nmessage=$clean`r`nphase=prepare`r`npercent=$percent`r`nlog=$log`r`ncancellable=$cancellable`r`n",[Text.Encoding]::Unicode)
    if ([IO.File]::Exists($NativeStatus)) { [IO.File]::Replace($path,$NativeStatus,[NullString]::Value) } else { [IO.File]::Move($path,$NativeStatus) }
}
function CheckCancel {
    if (Test-Path -LiteralPath $CancelFile -PathType Leaf) { throw [OperationCanceledException]::new('Установка отменена.') }
}
try {
    CheckCancel
    Publish 'working' 'Подготовка встроенного окружения Python' 4
    [void][Reflection.Assembly]::Load('System.IO.Compression.FileSystem, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089')
    $spec = Get-Content -LiteralPath $runtimeSpec -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($spec.version -cnotmatch '^3\.13\.\d+$' -or $spec.sha256 -cnotmatch '^[a-f0-9]{64}$' -or
        $spec.url -cne "https://www.python.org/ftp/python/$($spec.version)/python-$($spec.version)-amd64.zip") {
        throw 'Некорректный манифест Python.'
    }
    $wheelhouse = $null
    if ($Mode -eq 'Offline') {
        if (-not (Test-Path -LiteralPath $Bundle -PathType Leaf)) { throw 'Отсутствует встроенный офлайн-комплект.' }
        $expanded = Join-Path $tempRoot ('deps-' + [Guid]::NewGuid().ToString('N'))
        [IO.Compression.ZipFile]::ExtractToDirectory($Bundle,$expanded)
        $archive = Join-Path $expanded 'python.zip'
        $wheelhouse = Join-Path $expanded 'wheelhouse'
        if (-not (Test-Path -LiteralPath $wheelhouse -PathType Container)) { throw 'В офлайн-комплекте нет зависимостей.' }
    } else {
        $archive = Join-Path $tempRoot 'python-download.zip'
    }
    $parent = Join-Path $profileRoot 'managed-python'
    [void][IO.Directory]::CreateDirectory($parent)
    $runtime = Join-Path $parent ('cpython-' + $spec.version + '-x64-' + $spec.sha256.Substring(0,12))
    $python = Join-Path $runtime 'python.exe'
    $ready = Join-Path $runtime 'expertidle-runtime.sha256'
    $mutex = [Threading.Mutex]::new($false,('Local\ExpertIDLE-Python-' + $spec.sha256.Substring(0,20)))
    $limit = [DateTime]::UtcNow.AddMinutes(3)
    while (-not $locked) {
        CheckCancel
        if ([DateTime]::UtcNow -gt $limit) { throw 'Не удалось дождаться подготовки Python другим установщиком.' }
        try { $locked = $mutex.WaitOne(200) } catch [Threading.AbandonedMutexException] { $locked = $true }
    }
    if (-not ((Test-Path -LiteralPath $python -PathType Leaf) -and (Test-Path -LiteralPath $ready -PathType Leaf) -and
              ([IO.File]::ReadAllText($ready) -ceq $spec.sha256))) {
        if (Test-Path -LiteralPath $runtime) { throw 'Папка собственного Python занята повреждённой или незавершённой копией.' }
        if ($Mode -eq 'Online') {
            Publish 'working' "Загрузка Python $($spec.version) с python.org" 7
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -UseBasicParsing -Uri $spec.url -OutFile $archive -TimeoutSec 120
        }
        CheckCancel
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -cne $spec.sha256) {
            throw 'Проверка SHA-256 дистрибутива Python не прошла.'
        }
        Publish 'working' "Распаковка Python $($spec.version)" 13
        $stage = Join-Path $parent ('stage-' + [Guid]::NewGuid().ToString('N'))
        [IO.Compression.ZipFile]::ExtractToDirectory($archive,$stage)
        foreach ($file in @('python.exe','pythonw.exe','python313.dll','Lib\venv\__init__.py')) {
            if (-not (Test-Path -LiteralPath (Join-Path $stage $file) -PathType Leaf)) { throw 'Неполный дистрибутив Python.' }
        }
        CheckCancel
        [IO.File]::WriteAllText((Join-Path $stage 'expertidle-runtime.sha256'),$spec.sha256)
        [IO.Directory]::Move($stage,$runtime)
        $stage = $null
    }
    $mutex.ReleaseMutex()
    $locked = $false
    CheckCancel
    if ($PrepareOnly) { [Console]::WriteLine($python); exit 0 }
    $arguments = @('-I','-X','utf8',(Join-Path $Package 'windows\install_worker.py'),
        '--package',$Package,'--destination',$Destination,'--status',$Status,
        '--native-status',$NativeStatus,'--cancel-file',$CancelFile,'--managed-runtime')
    if ($Desktop) { $arguments += '--desktop' }
    if ($wheelhouse) { $arguments += @('--wheelhouse',$wheelhouse) }
    & $python @arguments
    exit $LASTEXITCODE
} catch [OperationCanceledException] {
    Publish 'cancelled' 'Установка отменена.' 0
    exit 1223
} catch {
    Publish 'error' $_.Exception.Message 0
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    if ($stage -and [IO.Directory]::Exists($stage) -and
        [IO.Path]::GetFullPath($stage).StartsWith(([IO.Path]::GetFullPath($parent) + '\'),[StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($locked) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
