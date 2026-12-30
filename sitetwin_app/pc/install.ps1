# SiteTwin Renderer: makes SiteTwin's free films on this PC.
# Needs no admin rights: everything goes in your own user folder (%LOCALAPPDATA%\SiteTwinRenderer).
# Run it by double-clicking "Install SiteTwin Renderer.bat". Running it again updates it.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Site = '__SITETWIN_SITE__'
$Dir = Join-Path $env:LOCALAPPDATA 'SiteTwinRenderer'
New-Item -ItemType Directory -Force $Dir | Out-Null
$Host.UI.RawUI.WindowTitle = 'Installing SiteTwin Renderer'

function Say($text) { Write-Host ''; Write-Host $text -ForegroundColor Cyan }

function Get-Zip($url, $dest) {
    $zip = Join-Path $env:TEMP ([IO.Path]::GetRandomFileName() + '.zip')
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Expand-Archive $zip $dest
    Remove-Item $zip
}

function Save-Secret($name, $prompt, $optional) {
    $file = Join-Path $Dir "$name.secret"
    if (Test-Path $file) {
        $again = Read-Host "$prompt is already saved. Press Enter to keep it, or type C to change it"
        if ($again -ne 'C' -and $again -ne 'c') { return }
    }
    $hint = if ($optional) { ' (press Enter to skip)' } else { '' }
    $secure = Read-Host "$prompt$hint" -AsSecureString
    if ($secure.Length -eq 0) {
        if (-not $optional) { throw "$prompt is needed." }
        return
    }
    # encrypted for this Windows user only (Windows' own data protection)
    $secure | ConvertFrom-SecureString | Set-Content $file
}

Write-Host 'SiteTwin Renderer' -ForegroundColor Green
Write-Host "It will make the free films asked for on $Site"
Write-Host "Everything goes in $Dir (no admin rights needed). The first install downloads about 1 GB."

Say '1/6  The settings'
Save-Secret 'token' 'The SiteTwin worker token (SITETWIN_WORKER_TOKEN on the website)' $false
Save-Secret 'sketchfab' 'The Sketchfab token, for the real trucks, cranes and workers' $true
Save-Secret 'google' 'The Google Map Tiles key, for the Google 3D city surroundings' $true

Say '2/6  The Python installer (uv)'
Get-Zip 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' (Join-Path $Dir 'uv')
$uv = Get-ChildItem (Join-Path $Dir 'uv') -Recurse -Filter uv.exe | Select-Object -First 1 -ExpandProperty FullName
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Dir 'python'
$env:UV_CACHE_DIR = Join-Path $Dir 'cache'

Say '3/6  Python and Blender (the biggest step: a few minutes)'
$venv = Join-Path $Dir 'venv'
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) { & $uv venv --python 3.13 $venv; if ($LASTEXITCODE) { throw 'Python could not be installed.' } }
& $uv pip install --python (Join-Path $venv 'Scripts\python.exe') 'bpy==5.2.3' 'ifcopenshell>=0.8' numpy pillow flask
if ($LASTEXITCODE) { throw 'Blender could not be installed.' }

Say '4/6  ffmpeg (joins the frames into the film)'
$ff = Join-Path $Dir 'ffmpeg'
if (-not (Test-Path (Join-Path $ff 'ffmpeg.exe'))) {
    Get-Zip 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' (Join-Path $Dir 'ffmpeg-dl')
    New-Item -ItemType Directory -Force $ff | Out-Null
    Get-ChildItem (Join-Path $Dir 'ffmpeg-dl') -Recurse -Filter *.exe | Where-Object { $_.Name -in 'ffmpeg.exe', 'ffprobe.exe' } | Copy-Item -Destination $ff
    Remove-Item -Recurse -Force (Join-Path $Dir 'ffmpeg-dl')
}

Say '5/6  SiteTwin itself'
Get-Zip 'https://github.com/ahisham92/SiteTwin/archive/refs/heads/main.zip' (Join-Path $Dir 'code-dl')
$inner = Get-ChildItem (Join-Path $Dir 'code-dl') -Directory | Select-Object -First 1
if (Test-Path (Join-Path $Dir 'code')) { Remove-Item -Recurse -Force (Join-Path $Dir 'code') }
Move-Item $inner.FullName (Join-Path $Dir 'code')
Remove-Item -Recurse -Force (Join-Path $Dir 'code-dl')
Copy-Item (Join-Path $PSScriptRoot 'start.ps1') (Join-Path $Dir 'start.ps1') -Force
(Get-Content (Join-Path $Dir 'start.ps1')) -replace '__SITETWIN_SITE__', $Site | Set-Content (Join-Path $Dir 'start.ps1')

Say '6/6  Starting by itself when you sign in to Windows'
$shell = New-Object -ComObject WScript.Shell
$runArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$(Join-Path $Dir 'start.ps1')`""
foreach ($folder in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('Desktop'))) {
    $link = $shell.CreateShortcut((Join-Path $folder 'SiteTwin Renderer.lnk'))
    $link.TargetPath = (Get-Command powershell.exe).Source
    $link.Arguments = $runArgs
    $link.WorkingDirectory = $Dir
    $link.WindowStyle = 7
    $link.Description = 'Makes SiteTwin free films on this PC'
    $link.Save()
}

Say 'Done. SiteTwin Renderer is starting now (a small window in the taskbar).'
Write-Host 'It starts by itself whenever you sign in. Keep the PC on (and not asleep) while a film is made.'
Write-Host 'To stop it, close its window. To remove it, delete the "SiteTwin Renderer" shortcuts and the folder above.'
Start-Process powershell.exe -ArgumentList $runArgs -WindowStyle Minimized
