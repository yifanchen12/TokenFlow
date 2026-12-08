param(
    [string]$Executable = (Join-Path $PSScriptRoot '../dist/TokenFlow.exe'),
    [string]$Version,
    [string]$Compiler = 'ISCC.exe'
)
$ErrorActionPreference = 'Stop'
$exe = Get-Item -LiteralPath $Executable
if ($exe.Name -ne 'TokenFlow.exe') { throw 'Expected a TokenFlow.exe release binary.' }
$embeddedVersion = $exe.VersionInfo.ProductVersion
if (!$Version) { $Version = $embeddedVersion }
if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw 'Build a versioned binary or supply -Version x.y.z.' }
if ($embeddedVersion -and $embeddedVersion -ne $Version) { throw 'Installer and application versions differ.' }
if ($Compiler -eq 'ISCC.exe' -and !(Get-Command $Compiler -ErrorAction SilentlyContinue)) {
    foreach ($base in @(${env:ProgramFiles(x86)}, "$env:LOCALAPPDATA\Programs", $env:ProgramFiles)) {
        $candidate = Join-Path $base 'Inno Setup 6\ISCC.exe'
        if (Test-Path -LiteralPath $candidate) { $Compiler = $candidate; break }
    }
}
if (!(Get-Command $Compiler -ErrorAction SilentlyContinue)) {
    throw 'Install Inno Setup 6.7.4 or supply -Compiler with the full path to ISCC.exe.'
}
& $Compiler /Qp "/DTFExecutable=$($exe.FullName)" "/DTFVersion=$Version" "/O$($exe.DirectoryName)" (Join-Path $PSScriptRoot 'tokenflow.iss')
if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $exe.DirectoryName 'TokenFlow-Setup.exe')
