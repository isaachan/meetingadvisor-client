param([string]$Python = "py", [string]$Stamp = "")
$ErrorActionPreference = "Stop"
if (-not $Stamp) { $Stamp = Get-Date -Format "yyyyMMdd-HHmmss" }
$gui = Split-Path -Parent $PSScriptRoot
$root = Split-Path -Parent $gui
$venv = Join-Path $gui ".venv"
$pythonExe = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $pythonExe)) {
    & $Python -3.12 -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw "Cannot create Python 3.12 environment" }
}
& $pythonExe -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
& $pythonExe -m pip install -e "$root\recorder[windows]" -e "$gui[ui]" pyinstaller
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }

# Freeze the version into the bundle as code so startup never depends on the
# extracted gui-*.dist-info being discoverable at runtime.
$version = & $pythonExe -c "import sys,tomllib; print(tomllib.load(open(sys.argv[1],'rb'))['project']['version'])" "$gui\pyproject.toml"
if ($LASTEXITCODE -ne 0 -or -not $version) { throw "Cannot read gui version" }
$version = "$version".Trim()
Set-Content -Path "$gui\src\gui\_build_version.py" -Value "VERSION = '$version'" -Encoding ascii

# Embed the shared logo instead of PyInstaller's default Python icon. Derive a
# multi-resolution .ico from assets/icon.png, matching the macOS build.
& $pythonExe "$gui\windows\make_ico.py" "$root\assets\icon.png" "$gui\build\MeetingAdvisor.ico"
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

& $pythonExe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name MeetingAdvisor `
    --icon "$gui\build\MeetingAdvisor.ico" `
    --distpath "$gui\dist\windows\MeetingAdvisor" --workpath "$gui\build\pyinstaller" `
    --specpath "$gui\build" `
    --collect-all process_audio_capture --collect-all soundcard `
    --collect-all uiautomation --collect-all keyring `
    --collect-data certifi `
    --copy-metadata gui `
    --hidden-import gui._build_version `
    --hidden-import recorder.audio.windows_loopback `
    --hidden-import recorder.audio.windows_mic `
    --hidden-import recorder.audio.windows_mute `
    --add-data "$root\assets\icon.png;assets" `
    "$gui\launcher.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$builtExe = Join-Path $gui "dist\windows\MeetingAdvisor\MeetingAdvisor.exe"
$stampedExe = Join-Path $gui "dist\windows\MeetingAdvisor\MeetingAdvisor-$Stamp.exe"
Move-Item -Force $builtExe $stampedExe
Write-Host "Built: $stampedExe"
