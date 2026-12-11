param(
    [Parameter(Mandatory)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string] $Version,
    [Parameter(Mandatory)]
    [string] $AssetDirectory
)

$ErrorActionPreference = 'Stop'
$stem = "ExpertIDLE-$Version"
$tag = "v$Version"
$directory = (Resolve-Path -LiteralPath $AssetDirectory).Path
$installers = @("$stem-Setup-Offline.exe", "$stem-Setup-Online.exe")
$assets = @("$stem.eidupdate", "$stem-Sources.zip") + $installers
foreach ($name in $assets) {
    if (-not (Test-Path -LiteralPath (Join-Path $directory $name) -PathType Leaf)) {
        throw "Missing release file: $name"
    }
}
foreach ($name in $installers) {
    $path = Join-Path $directory $name
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate) {
        throw "$name does not have a valid timestamped Authenticode signature: $($signature.StatusMessage)"
    }
    $publisher = $signature.SignerCertificate.GetNameInfo('SimpleName', $false)
    if ($publisher -ne 'SignPath Foundation') { throw "Unexpected publisher on $name`: $publisher" }
    $metadata = (Get-Item -LiteralPath $path).VersionInfo
    if ($metadata.ProductName -ne 'ExpertIDLE' -or $metadata.ProductVersion -ne $Version) {
        throw "Unexpected product or version on $name"
    }
}

$checksums = foreach ($name in $assets) {
    $hash = (Get-FileHash -LiteralPath (Join-Path $directory $name) -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $name"
}
$checksumFile = "$stem-SHA256.txt"
$checksums | Set-Content -LiteralPath (Join-Path $directory $checksumFile) -Encoding ascii
$assetPaths = ($assets + $checksumFile) | ForEach-Object { Join-Path $directory $_ }

$changelog = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $PSScriptRoot '../CHANGELOG.md')
$heading = [regex]::Escape($Version)
$entry = [regex]::Match($changelog, "(?ms)^## $heading\s*\r?\n(.*?)(?=^## |\z)")
if (-not $entry.Success -or -not $entry.Groups[1].Value.Trim()) { throw "No changelog entry for $Version." }
$notes = Join-Path $env:RUNNER_TEMP "$stem-release-notes.md"
$policyUrl = "https://github.com/$env:GITHUB_REPOSITORY/blob/$env:GITHUB_SHA/docs/CODE_SIGNING.md"
@($entry.Groups[1].Value.Trim(), '', '## Code signing policy', '', "[ExpertIDLE code signing policy]($policyUrl)") |
    Set-Content -LiteralPath $notes -Encoding utf8

$releases = gh api --paginate "repos/$env:GITHUB_REPOSITORY/releases" --jq '.[].tag_name'
if ($LASTEXITCODE -ne 0) { throw 'Could not check existing releases.' }
if ($releases -contains $tag) { throw "A release for $tag already exists." }

$existingTag = git ls-remote origin "refs/tags/$tag" "refs/tags/$tag^{}"
if ($LASTEXITCODE -ne 0) { throw "Could not check the tag $tag." }
$tagOptions = @('--target', $env:GITHUB_SHA)
if ($existingTag) {
    # Annotated tags include a peeled ref, which points directly to the commit.
    $tagCommit = (($existingTag | Select-Object -Last 1) -split '\s+')[0]
    if ($tagCommit -ne $env:GITHUB_SHA) { throw "Tag $tag points to a different commit." }
    $tagOptions = @('--verify-tag')
}
gh release create $tag @assetPaths @tagOptions --repo $env:GITHUB_REPOSITORY --title "ExpertIDLE $Version" --notes-file $notes --draft
if ($LASTEXITCODE -ne 0) { throw 'Could not create the draft release and upload its assets.' }
gh release edit $tag --repo $env:GITHUB_REPOSITORY --draft=false --latest
if ($LASTEXITCODE -ne 0) { throw 'Could not publish the signed release draft.' }
