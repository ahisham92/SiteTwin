# SiteTwin Renderer: asks the website for free films every 20 seconds and makes them here.
# Started by the shortcut in your Startup folder. Close this window to stop it.

$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Site = '__SITETWIN_SITE__'
$Host.UI.RawUI.WindowTitle = 'SiteTwin Renderer'

$created = $false
$mutex = New-Object System.Threading.Mutex($true, 'Local\SiteTwinRenderer', [ref]$created)
if (-not $created) { Write-Host 'SiteTwin Renderer is already running.'; Start-Sleep 5; exit }

function Read-Secret($name) {
    $file = Join-Path $Dir "$name.secret"
    if (-not (Test-Path $file)) { return '' }
    $secure = Get-Content $file | ConvertTo-SecureString
    return [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

$env:SITETWIN_WORKER_TOKEN = Read-Secret 'token'
$env:SITETWIN_SKETCHFAB_TOKEN = Read-Secret 'sketchfab'
$env:SITETWIN_GOOGLE_KEY = Read-Secret 'google'
$env:PATH = (Join-Path $Dir 'ffmpeg') + ';' + $env:PATH
$env:PYTHONPATH = Join-Path $Dir 'code'
$env:SITETWIN_WORK_DIR = Join-Path $Dir 'work'
$env:SITETWIN_ASSET_CACHE = Join-Path $Dir 'assets'
$env:PYTHONUNBUFFERED = '1'

# the newest SiteTwin, each time it starts (it keeps the copy it has if GitHub cannot be reached)
try {
    $ProgressPreference = 'SilentlyContinue'
    $zip = Join-Path $env:TEMP 'sitetwin-code.zip'
    Invoke-WebRequest 'https://github.com/ahisham92/SiteTwin/archive/refs/heads/main.zip' -OutFile $zip -UseBasicParsing
    $tmp = Join-Path $Dir 'code-dl'
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive $zip $tmp
    $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
    Remove-Item -Recurse -Force (Join-Path $Dir 'code')
    Move-Item $inner.FullName (Join-Path $Dir 'code')
    Remove-Item -Recurse -Force $tmp, $zip
} catch { Write-Host 'Could not update SiteTwin; using the copy already here.' }

$python = Join-Path $Dir 'venv\Scripts\python.exe'
while ($true) {
    & $python -m sitetwin_worker serve --site $Site --engine free
    Write-Host 'SiteTwin Renderer stopped; starting again in 30 seconds (close this window to stop it).'
    Start-Sleep 30
}
