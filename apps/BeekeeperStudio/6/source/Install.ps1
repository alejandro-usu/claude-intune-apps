<#
.SYNOPSIS
    Intune Win32 install script: Beekeeper Studio 6.3.5, for all users, from the vendor's MSI.

.DESCRIPTION
    Runs as SYSTEM. Steps:
      1. Install the Microsoft Visual C++ Redistributable (x64) packaged with this script, if
         the device doesn't have it or has an older one. The MSI refuses to install without it,
         and Beekeeper Studio's database drivers need it.
      2. Install Beekeeper-Studio-6.3.5.msi (C:\Program Files\Beekeeper Studio). An MSI install
         never updates itself; Intune deploys each new version.

    Exit codes: 0 on success, 3010 if either installer asked for a restart, 1618 if another
    installation was in progress (Intune retries), 1 on any other failure.

    Logs, in C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\:
      BeekeeperStudio-Install.log           this script
      BeekeeperStudio-VCRedist-Install.log  the Visual C++ Redistributable, if it ran
      BeekeeperStudio-6.3.5-Install.log     msiexec
#>
$ErrorActionPreference = 'Stop'

# The Intune Management Extension can start a 32-bit PowerShell. Relaunch as 64-bit so that
# Program Files and HKLM are not redirected to their WOW64 copies.
if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    $powershell64 = Join-Path $env:SystemRoot 'Sysnative\WindowsPowerShell\v1.0\powershell.exe'
    & $powershell64 -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @args
    exit $LASTEXITCODE
}

$Msi = Join-Path $PSScriptRoot 'Beekeeper-Studio-6.3.5.msi'
$AppExe = Join-Path $env:ProgramFiles 'Beekeeper Studio\Beekeeper Studio.exe'

$VCRedist = Join-Path $PSScriptRoot 'VC_redist.x64.exe'
# The version of VC_redist.x64.exe in app.json. Devices with an older runtime get this one:
# libraries built with a newer Visual C++ can crash on an older runtime.
$VCRedistVersion = [version]'14.52.37029.0'

$LogDir = Join-Path $env:ProgramData 'Microsoft\IntuneManagementExtension\Logs'
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
Start-Transcript -Path (Join-Path $LogDir 'BeekeeperStudio-Install.log') -Append | Out-Null

# The registry entry the runtime's installer writes, and the MSI's launch condition checks
# (Installed = 1, in either registry view). Returns its version, or $null if it's not installed.
function Get-VCRuntimeVersion {
    foreach ($view in 'Registry64', 'Registry32') {
        $hklm = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', $view)
        $key = $hklm.OpenSubKey('SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64')
        if ($key -and $key.GetValue('Installed') -eq 1) {
            $v = [version]::new([int]$key.GetValue('Major', 0), [int]$key.GetValue('Minor', 0),
                [int]$key.GetValue('Bld', 0), [int]$key.GetValue('Rbld', 0))
            $key.Close()
            return $v
        }
        if ($key) { $key.Close() }
    }
    return $null
}

# The exit code of an installer that failed, for the catch block below.
$script:FailedCode = $null

function Invoke-Installer([string]$FilePath, [string]$Arguments, [int[]]$SuccessCodes) {
    # Write-Host, not Write-Output: this function's output is its exit code. The transcript still logs it.
    Write-Host "Running: `"$FilePath`" $Arguments"
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden
    Write-Host "Exit code: $($process.ExitCode)"
    if ($SuccessCodes -notcontains $process.ExitCode) {
        $script:FailedCode = $process.ExitCode
        throw "'$FilePath' failed with exit code $($process.ExitCode)"
    }
    return $process.ExitCode
}

$exitCode = 0
try {
    # --- 1. Visual C++ Redistributable ---------------------------------------------------------
    $runtime = Get-VCRuntimeVersion
    if ($runtime -and $runtime -ge $VCRedistVersion) {
        Write-Output "Visual C++ Redistributable (x64) $runtime is installed."
    } else {
        Write-Output "Visual C++ Redistributable (x64): $(if ($runtime) { $runtime } else { 'not installed' }). Installing $VCRedistVersion."
        # 1638: a newer version is already installed.
        $code = Invoke-Installer $VCRedist ("/install /quiet /norestart /log " +
            "`"$(Join-Path $LogDir 'BeekeeperStudio-VCRedist-Install.log')`"") @(0, 1638, 3010)
        if ($code -eq 3010) { $exitCode = 3010 }
        if (-not (Get-VCRuntimeVersion)) {
            throw 'The Visual C++ Redistributable installer finished, but the runtime is not registered.'
        }
    }

    # --- 2. Beekeeper Studio -------------------------------------------------------------------
    $code = Invoke-Installer "$env:SystemRoot\System32\msiexec.exe" ("/i `"$Msi`" /qn /norestart " +
        "/l*v `"$(Join-Path $LogDir 'BeekeeperStudio-6.3.5-Install.log')`"") @(0, 1641, 3010)
    if ($code -ne 0) { $exitCode = 3010 }
    if (-not (Test-Path -LiteralPath $AppExe -PathType Leaf)) {
        throw "The MSI finished, but '$AppExe' is missing."
    }

    Write-Output 'Install complete.'
} catch {
    Write-Error $_ -ErrorAction Continue
    # Pass "another installation is in progress" through, so Intune retries.
    $exitCode = if ($script:FailedCode -eq 1618) { 1618 } else { 1 }
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
