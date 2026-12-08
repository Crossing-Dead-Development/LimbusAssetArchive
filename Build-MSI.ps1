# v1.0.3 installer hotfix: three small localized MSI databases, one shared CAB, one Setup EXE. No transforms.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$log = Join-Path $PSScriptRoot 'Build-MSI.log'
Start-Transcript -Path $log -Force | Out-Null
$stageDir = $null
$success = $false
try {
    if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) {
        throw 'Install the .NET 10 SDK on the build computer, then run again.'
    }
    $sdk = & dotnet --version
    if ($LASTEXITCODE -ne 0) { throw 'No usable .NET SDK found.' }
    Write-Host "SDK: $sdk"
    $toolDir = Join-Path $PSScriptRoot '.build-tools\wix-5.0.2'
    $wix = Join-Path $toolDir 'wix.exe'
    if (-not (Test-Path -LiteralPath $wix)) {
        & dotnet tool install wix --tool-path $toolDir --version 5.0.2 --allow-roll-forward
        if ($LASTEXITCODE -ne 0) { throw 'WiX tool installation failed.' }
    }
    $env:DOTNET_ROLL_FORWARD = 'Major'
    & $wix --version
    if ($LASTEXITCODE -ne 0) { throw 'WiX failed to start.' }
    $uiExtension = Join-Path $PSScriptRoot '.wix\extensions\WixToolset.UI.wixext\5.0.2\wixext5\WixToolset.UI.wixext.dll'
    if (-not (Test-Path -LiteralPath $uiExtension)) {
        & $wix extension add 'WixToolset.UI.wixext/5.0.2'
        if ($LASTEXITCODE -ne 0) { throw 'WiX UI extension setup failed.' }
    }
    $python = Join-Path $PSScriptRoot 'app\python\python.exe'
    $helper = Join-Path $PSScriptRoot 'installer\msi-unify.py'
    [xml]$source = Get-Content -LiteralPath 'Installer.wxs' -Raw -Encoding UTF8
    foreach ($file in $source.SelectNodes("//*[local-name()='File']")) {
        if (-not (Test-Path -LiteralPath $file.Source -PathType Leaf)) {
            throw "Missing payload: $($file.Source)"
        }
    }
    # Content-keyed cache also prevents stale CAB reuse after an in-place update.
    $fingerprint = & $python $helper fingerprint (Join-Path $PSScriptRoot 'Installer.wxs')
    if ($LASTEXITCODE -ne 0 -or $fingerprint -notmatch '^[a-f0-9]{64}$') { throw 'Cannot fingerprint installer payload.' }
    $cache = Join-Path $PSScriptRoot ".build-tools\cabcache\$fingerprint"
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $outDir = Join-Path $PSScriptRoot 'dist'
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $stageDir = Join-Path $PSScriptRoot ('.build-tools\unified-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stageDir -Force | Out-Null
    $productCode = '848A53A0-ABF7-5224-9D9F-56C12E16CAD0'
    $packages = @{}
    $sharedCab = $null
    $cabHash = $null
    foreach ($culture in @('en-US','zh-TW','zh-CN')) {
        $lcid = @{'en-US'='1033';'zh-TW'='1028';'zh-CN'='2052'}[$culture]
        $cultureDir = Join-Path $stageDir $culture
        New-Item -ItemType Directory -Force -Path $cultureDir | Out-Null
        $dest = Join-Path $cultureDir 'reference.msi'
        $notice = "installer\notice-$culture.rtf"
        $locale = "installer\$culture.wxl"
        if ($culture -eq 'en-US') { Write-Host 'Building base database and shared payload CAB ...' }
        else { Write-Host "Building $culture language reference (reuse CAB cache) ..." }
        & $wix build -arch x64 -ext WixToolset.UI.wixext -culture $culture -loc $locale -cabcache $cache -pdbtype none -d "ProductLanguage=$lcid" -d "ProductCode=$productCode" -d "NoticeFile=$notice" Installer.wxs -o $dest
        $cab = Join-Path $cultureDir 'payload.cab'
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $dest -PathType Leaf) -or -not (Test-Path -LiteralPath $cab -PathType Leaf)) {
            throw "WiX reference build failed: $culture"
        }
        $hash = (Get-FileHash -LiteralPath $cab -Algorithm SHA256).Hash
        if ($culture -eq 'en-US') {
            $sharedCab = $cab
            $cabHash = $hash
        } else {
            if ($cabHash -ne $hash) { throw "Localized build changed application cabinet: $culture" }
            Remove-Item -LiteralPath $cab -Force
        }
        $packages[$culture] = $dest
    }
    Write-Host 'Verifying localized MSI databases against the shared CAB (no transforms) ...'
    & $python $helper verify $packages['en-US'] $packages['zh-TW'] $packages['zh-CN'] $sharedCab
    if ($LASTEXITCODE -ne 0) { throw 'Shared CAB / localized MSI verification failed.' }
    $setup = Join-Path $outDir 'LimbusAssetArchive-1.0.3-Setup-x64.exe'
    & $python (Join-Path $PSScriptRoot 'installer\pack-setup.py') (Join-Path $PSScriptRoot 'installer\SetupLauncher.exe') $setup $sharedCab $packages['en-US'] $packages['zh-TW'] $packages['zh-CN']
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $setup -PathType Leaf)) { throw 'Shared CAB setup packaging failed.' }
    Get-FileHash -LiteralPath $setup -Algorithm SHA256 | Format-List
    Write-Host "Output: $setup" -ForegroundColor Green
    $success = $true
} finally {
    if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
        if ($success) { Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue }
        else { Write-Host "Failed build work files retained: $stageDir" }
    }
    Stop-Transcript | Out-Null
}
