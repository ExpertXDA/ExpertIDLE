# Read-only discovery for the prebuilt native installer. No WPF, Add-Type or csc.
param([Parameter(Mandatory=$true)][string]$Output,[string]$Python='',[string]$Destination='',[switch]$Managed)
$ErrorActionPreference='Stop'
$source=Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'discovery.ps1')
$lines=New-Object 'System.Collections.Generic.List[string]'
function Put([string]$key,[object]$value){$s=[string]$value;$lines.Add($key+'='+$s.Replace("`r",' ').Replace("`n",' '))}
function Quote([string]$value){return '"'+$value.Replace('"','\"')+'"'}
try {
    $manifest=Get-Content -LiteralPath (Join-Path $source 'release.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if($manifest.product -ne 'ExpertIDLE'){throw 'Неверный пакет'}
    $found=@(Find-ExpertInstallations $Destination)
    $lines.Add('[Discovery]');Put 'status' 'ready';Put 'version' $manifest.version;Put 'count' $found.Count
    Put 'default' (Join-Path $env:LOCALAPPDATA 'Programs\ExpertIDLE')
    for($i=0;$i -lt $found.Count;$i++){
        $entry=$found[$i];$lines.Add('[Install'+$i+']');Put 'root' $entry.Root;Put 'version' $(if($entry.Partial){'не завершена'}else{$entry.Version})
        Put 'desktop' ([int][bool]$entry.State.desktop_shortcut)
        $order=Compare-ExpertVersions $manifest.version $entry.Version
        Put 'mode' $(if($entry.Partial){'repair'}elseif($order -lt 0){'downgrade'}elseif($order -eq 0){'repair'}else{'update'})
    }
    if($Managed){
        $lines.Add('[Python]');Put 'path' '';Put 'message' 'Установщик подготовит собственный Python.'
        [IO.File]::WriteAllLines($Output,$lines,[Text.Encoding]::Unicode)
        exit 0
    }
    $candidates=New-Object 'System.Collections.Generic.List[string]'
    if($Python){$candidates.Add($Python)}
    else {
        foreach($entry in $found){if($entry.State.base_python){$candidates.Add([string]$entry.State.base_python)}}
        foreach($hive in @('HKCU:\Software\Python','HKLM:\Software\Python','HKLM:\Software\WOW6432Node\Python')){
            if(Test-Path $hive){
                foreach($company in @(Get-ChildItem $hive -ErrorAction SilentlyContinue)){
                    foreach($tag in @(Get-ChildItem $company.PSPath -ErrorAction SilentlyContinue)){
                        $key=Join-Path $tag.PSPath 'InstallPath'
                        if(Test-Path $key){$p=Get-ItemProperty $key -ErrorAction SilentlyContinue
                            if($p.ExecutablePath){$candidates.Add([string]$p.ExecutablePath)}
                            if($p.'(default)'){$candidates.Add((Join-Path $p.'(default)' 'python.exe'))}
                        }
                    }
                }
            }
        }
        foreach($pattern in @((Join-Path $env:LOCALAPPDATA 'Python\pythoncore-*-64\python.exe'),(Join-Path $env:LOCALAPPDATA 'Programs\Python\Python*\python.exe'),(Join-Path $env:ProgramFiles 'Python*\python.exe'))){
            foreach($file in @(Get-Item $pattern -ErrorAction SilentlyContinue)){$candidates.Add($file.FullName)}
        }
        $command=Get-Command python.exe -ErrorAction SilentlyContinue;if($command -and $command.Source){$candidates.Add($command.Source)}
    }
    $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $best='';$version='';$reason='Не найден подходящий CPython x64. Выберите python.exe.'
    $probe=Join-Path $PSScriptRoot 'setup_python_probe.py'
    foreach($candidate in $candidates){
        if($seen.Count -ge 20){break}
        if(-not $seen.Add($candidate) -or $candidate -match '\\WindowsApps\\' -or -not (Test-Path -LiteralPath $candidate -PathType Leaf)){continue}
        $process=$null
        try{
            $info=New-Object Diagnostics.ProcessStartInfo;$info.FileName=$candidate
            $info.Arguments='-I -S -X utf8 '+(Quote $probe)
            $info.UseShellExecute=$false;$info.CreateNoWindow=$true;$info.RedirectStandardOutput=$true;$info.RedirectStandardError=$true
            $process=[Diagnostics.Process]::Start($info)
            $stdout=$process.StandardOutput.ReadToEndAsync();$stderr=$process.StandardError.ReadToEndAsync()
            if(-not $process.WaitForExit(5000)){$process.Kill();$reason='Python не ответил на проверку.';continue}
            if($process.ExitCode -eq 0){$result=$stdout.Result | ConvertFrom-Json
                if($result.ok){$best=[string]$result.executable;$version=[string]$result.version;break}
            }
            $reason='Нужен обычный CPython x64 3.11–3.15, не free-threaded.'
        }catch{$reason='Не удалось проверить выбранный Python.'}finally{if($process){$process.Dispose()}}
    }
    $lines.Add('[Python]');Put 'path' $best;Put 'version' $version;Put 'message' $reason
    [IO.File]::WriteAllLines($Output,$lines,[Text.Encoding]::Unicode)
    exit 0
}catch{
    [IO.File]::WriteAllText($Output,('[Discovery]'+"`r`nstatus=error`r`nmessage="+$_.Exception.Message.Replace("`r",' ').Replace("`n",' ')),[Text.Encoding]::Unicode)
    $folder=Join-Path $env:LOCALAPPDATA 'ExpertIDLE';[void][IO.Directory]::CreateDirectory($folder)
    [Console]::Error.WriteLine('[discovery] '+($_ | Out-String).Replace($env:USERPROFILE,'%USERPROFILE%'))
    [IO.File]::AppendAllText((Join-Path $folder 'setup-error.log'),([DateTime]::UtcNow.ToString('o')+" [discovery] "+($_ | Out-String).Replace($env:USERPROFILE,'%USERPROFILE%')),[Text.Encoding]::UTF8)
    exit 1
}
