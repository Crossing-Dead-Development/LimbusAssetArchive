param(
    [ValidateSet('Both','zh-TW','en-US')][string]$Language = 'Both'
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$log = Join-Path $PSScriptRoot 'Build-MSI.log'
Start-Transcript -Path $log -Force | Out-Null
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
    & $wix extension add 'WixToolset.UI.wixext/5.0.2'
    if ($LASTEXITCODE -ne 0) { throw 'WiX UI extension setup failed.' }
    [xml]$source = Get-Content -LiteralPath 'Installer.wxs' -Raw -Encoding UTF8
    foreach ($file in $source.SelectNodes("//*[local-name()='File']")) {
        if (-not (Test-Path -LiteralPath $file.Source -PathType Leaf)) {
            throw "Missing payload: $($file.Source)"
        }
    }
    $outDir = Join-Path $PSScriptRoot 'dist'
    New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    $targets = if ($Language -eq 'Both') { @('zh-TW','en-US') } else { @($Language) }
    foreach ($culture in $targets) {
        if ($culture -eq 'zh-TW') {
            $lcid = '1028'
            $productCode = 'E0AF14B9-4208-5248-A5A4-7FE4E60AD710'
        } else {
            $lcid = '1033'
            $productCode = '8D61B28E-60E3-5F4D-B5CB-F05D2914D8E4'
        }
        $dest = Join-Path $outDir "LimbusAssetArchive-0.3.7-$culture-x64.msi"
        $notice = "installer\notice-$culture.rtf"
        $locale = "installer\$culture.wxl"
        Write-Host "Building $culture ..."
        & $wix build -arch x64 -ext WixToolset.UI.wixext -culture $culture -loc $locale -d "ProductLanguage=$lcid" -d "ProductCode=$productCode" -d "NoticeFile=$notice" Installer.wxs -o $dest
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $dest -PathType Leaf)) {
            throw "MSI build failed: $culture"
        }
        Write-Host "Created: $dest" -ForegroundColor Green
        Get-FileHash -LiteralPath $dest -Algorithm SHA256 | Format-List
    }
    Write-Host "Output: $outDir" -ForegroundColor Green
} finally {
    Stop-Transcript | Out-Null
}
