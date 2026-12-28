$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
$icon = Join-Path $root 'hbr\feiyu.ico'
$source = Join-Path $PSScriptRoot 'Launcher.cs'
$exe = Join-Path $root '绯雨小助手.exe'
& $compiler /nologo /codepage:65001 /target:winexe /optimize+ /platform:anycpu /reference:System.Windows.Forms.dll "/win32icon:$icon" "/out:$exe" $source
if ($LASTEXITCODE -ne 0) { throw "Launcher build failed ($LASTEXITCODE)" }
Get-Item -LiteralPath $exe
