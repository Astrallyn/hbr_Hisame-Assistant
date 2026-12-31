$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
$icon = Join-Path $root 'hbr\feiyu.ico'
$source = Join-Path $PSScriptRoot 'Launcher.cs'
$manifest = Join-Path $PSScriptRoot 'app.manifest'
$exe = Join-Path $root '绯雨小助手.exe'
$metadata = Get-Content -LiteralPath (Join-Path $root 'hbr\__init__.py') -Raw -Encoding UTF8
if ($metadata -notmatch '(?m)^APP_VERSION = "(\d+\.\d+\.\d+)"\r?$') { throw 'Invalid APP_VERSION' }
$version = $Matches[1]
$info = [System.IO.Path]::GetTempFileName()
try {
    $attribute = '[assembly: System.Reflection.AssemblyVersion("' + $version + '.0")]'
    Set-Content -LiteralPath $info -Value $attribute -Encoding ASCII
    & $compiler /nologo /codepage:65001 /target:winexe /optimize+ /platform:anycpu /reference:System.Windows.Forms.dll "/win32icon:$icon" "/win32manifest:$manifest" "/out:$exe" $source $info
    if ($LASTEXITCODE -ne 0) { throw "Launcher build failed ($LASTEXITCODE)" }
} finally {
    Remove-Item -LiteralPath $info
}
Get-Item -LiteralPath $exe
