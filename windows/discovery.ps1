# Read-only discovery before Python or installation is started.
# Registration is only a hint. Validate product markers and current.json.
function Read-ExpertInstallation([string]$Root,[string]$Source) {
    if(-not $Root -or -not (Test-Path -LiteralPath $Root -PathType Container)){return $null}
    $Root=[IO.Path]::GetFullPath($Root).TrimEnd('\')
    $marker=Get-Content -LiteralPath (Join-Path $Root '.expertidle-install.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if($marker.product -ne 'ExpertIDLE' -or $marker.schema -ne 1){throw 'Папка не является установкой ExpertIDLE: '+$Root}
    if(-not (Test-Path -LiteralPath (Join-Path $Root 'current.json'))){
        # Valid product marker, but no committed release: resume a failed first install.
        return [pscustomobject]@{Root=$Root;Source=$Source;Version='0.0.0';Partial=$true;State=[pscustomobject]@{};Label=('Незавершённая установка · '+$Root)}
    }
    $state=Get-Content -LiteralPath (Join-Path $Root 'current.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if($marker.product -ne 'ExpertIDLE' -or $marker.schema -ne 1 -or $state.product -ne 'ExpertIDLE' -or $state.schema -ne 1){throw 'Папка не является установкой ExpertIDLE: '+$Root}
    if($state.version -notmatch '^\d+\.\d+\.\d+(-[a-zA-Z0-9.]+)?$'){throw 'Повреждён номер установленной версии.'}
    if($state.release -notmatch '^versions/[a-zA-Z0-9.-]+$' -or $state.runtime -notmatch '^runtimes/[a-zA-Z0-9.-]+$'){throw 'Повреждены пути установленной версии.'}
    return [pscustomobject]@{Root=$Root;Source=$Source;Version=[string]$state.version;State=$state;Label=([string]$state.version+' · '+$Root)}
}
function Find-ExpertInstallations([string]$ExplicitDestination='') {
    $candidates=New-Object 'System.Collections.Generic.List[object]'
    if($ExplicitDestination){$candidates.Add(@{Root=$ExplicitDestination;Source='explicit'})}
    else {
        $reg=Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ExpertIDLE' -ErrorAction SilentlyContinue
        if($reg.InstallLocation){$candidates.Add(@{Root=[string]$reg.InstallLocation;Source='registry'})}
        $hint=Join-Path $env:LOCALAPPDATA 'ExpertIDLE\installation.json'
        if(Test-Path -LiteralPath $hint){
            try{$data=Get-Content -LiteralPath $hint -Raw -Encoding UTF8 | ConvertFrom-Json
                if($data.product -eq 'ExpertIDLE' -and $data.root){$candidates.Add(@{Root=[string]$data.root;Source='profile'})}
            }catch{Write-Warning 'Не удалось прочитать указатель установки.'}
        }
        $candidates.Add(@{Root=(Join-Path $env:LOCALAPPDATA 'Programs\ExpertIDLE');Source='default'})
    }
    $seen=New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach($candidate in $candidates){
        if(-not $candidate.Root){continue}
        $full=[IO.Path]::GetFullPath($candidate.Root).TrimEnd('\')
        if(-not $seen.Add($full)){continue}
        if(-not (Test-Path -LiteralPath $full -PathType Container)){continue}
        if($candidate.Source -eq 'explicit' -and -not @(Get-ChildItem -LiteralPath $full -Force).Count){continue}
        # Do not install a second copy if registered state is damaged.
        if($candidate.Source -in @('registry','profile','explicit') -or (Test-Path -LiteralPath (Join-Path $full '.expertidle-install.json'))){
            $entry=Read-ExpertInstallation $full $candidate.Source
            if($entry){$entry}
        }
    }
}
function Compare-ExpertVersions([string]$Left,[string]$Right) {
    $a=$Left.Split('-',2);$b=$Right.Split('-',2)
    $order=([Version]$a[0]).CompareTo([Version]$b[0]);if($order -ne 0){return $order}
    if($a.Count -eq 1 -or $b.Count -eq 1){if($a.Count -eq $b.Count){return 0};if($a.Count -eq 1){return 1};return -1}
    $x=$a[1].Split('.');$y=$b[1].Split('.')
    for($i=0;$i -lt [Math]::Min($x.Count,$y.Count);$i++){
        if($x[$i] -ceq $y[$i]){continue}
        $xn=$x[$i] -match '^\d+$';$yn=$y[$i] -match '^\d+$'
        if($xn -and $yn){return ([decimal]$x[$i]).CompareTo([decimal]$y[$i])}
        if($xn -ne $yn){if($xn){return -1};return 1}
        return [StringComparer]::Ordinal.Compare($x[$i],$y[$i])
    }
    return $x.Count.CompareTo($y.Count)
}
