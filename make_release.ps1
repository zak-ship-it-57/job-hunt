# Builds job-hunt-windows.zip (the committed app plus a portable Python) in the given folder.
# Publish it with: gh release create vX.Y <folder>\job-hunt-windows.zip
param([Parameter(Mandatory)][string]$Out, [string]$Version = '3.14.5')
$ErrorActionPreference = 'Stop'
$stage = Join-Path $Out 'stage'; $app = Join-Path $stage 'job-hunt'
if (Test-Path $stage) { throw "$stage already exists; pick an empty folder" }
New-Item -ItemType Directory -Force $app | Out-Null
git -C $PSScriptRoot archive --format=zip -o "$stage\src.zip" HEAD
Expand-Archive "$stage\src.zip" $app
Invoke-WebRequest "https://www.python.org/ftp/python/$Version/python-$Version-embed-amd64.zip" -OutFile "$stage\py.zip" -UseBasicParsing
Expand-Archive "$stage\py.zip" "$app\python"
$sig = Get-AuthenticodeSignature "$app\python\pythonw.exe"
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notlike '*Python Software Foundation*') { throw 'Python signature check failed' }
Add-Content (Get-Item "$app\python\python*._pth").FullName '..'   # so the app can import its own files
Compress-Archive $app (Join-Path $Out 'job-hunt-windows.zip') -Force
