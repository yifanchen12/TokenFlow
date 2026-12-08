param(
    [string]$Executable = (Join-Path $PSScriptRoot '../dist/TokenFlow.exe'),
    [string]$PreviousSetup,
    [switch]$ExerciseApp
)
# Use a disposable Windows account or CI runner. Refuse to touch an existing installation.
$ErrorActionPreference = 'Stop'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TokenFlow.Desktop_is1'
if (Test-Path -LiteralPath $key) { throw 'Existing installation detected. Use a clean test account.' }
$release = Get-Item -LiteralPath $Executable
$setup = (Get-Item -LiteralPath (Join-Path $release.DirectoryName 'TokenFlow-Setup.exe')).FullName
if (!$PreviousSetup) { $PreviousSetup = $setup }
$parent = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
$id = 'TokenFlow-test-' + [Guid]::NewGuid().ToString('N')
$root = Join-Path $parent $id
$dir = Join-Path $root 'Test install'
$exe = Join-Path $dir 'TokenFlow.exe'
$sentinel = Join-Path $dir 'user.db'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) "$id\TokenFlow.lnk"
$uninstaller = Join-Path $dir 'unins000.exe'
function Run-Setup($file, $options) {
    $proc = Start-Process -FilePath $file -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART $options" -Wait -PassThru -WindowStyle Hidden
    if ($proc.ExitCode -ne 0) { throw "Installer exit code $($proc.ExitCode)" }
}
function Check-Install {
    $location = (Get-ItemProperty -LiteralPath $key).InstallLocation
    if ($location.TrimEnd('\') -ne $dir) { throw 'Wrong install location' }
    if (!(Test-Path -LiteralPath $link)) { throw 'No Start menu shortcut' }
    if ((New-Object -ComObject WScript.Shell).CreateShortcut($link).TargetPath -ne $exe) { throw 'Incorrect shortcut target' }
}
New-Item -ItemType Directory -Path $root | Out-Null
try {
    Run-Setup $PreviousSetup "/LANG=en /DIR=`"$dir`" /GROUP=$id /TASKS=`"!desktopicon`""
    Check-Install
    Set-Content -LiteralPath $sentinel -Value $id
    # Upgrade without specifying the directory or shortcut group.
    Run-Setup $setup "/LANG=zh /TASKS=`"!desktopicon`""
    Check-Install
    if ((Get-FileHash -LiteralPath $exe).Hash -ne (Get-FileHash -LiteralPath $release.FullName).Hash) { throw 'Installed binary differs' }
    if ((Get-Content -LiteralPath $sentinel) -ne $id) { throw 'Upgrade touched user files' }
    if ($ExerciseApp) { & (Join-Path $PSScriptRoot 'smoke_exe.ps1') -Executable $exe }
} finally {
    if (Test-Path -LiteralPath $uninstaller) { Run-Setup $uninstaller '' }
}
if ((Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath $link) -or (Test-Path -LiteralPath $exe)) { throw 'Uninstall left registered files' }
if ((Get-Content -LiteralPath $sentinel) -ne $id) { throw 'Uninstall touched user files' }
if ((Resolve-Path -LiteralPath $root).Path -ne (Join-Path $parent $id)) { throw 'Unexpected test directory' }
Remove-Item -LiteralPath $root -Recurse -Force
Write-Output 'Installer PASS: registration, shortcut, upgrade, binary hash, uninstall and user-file preservation'
