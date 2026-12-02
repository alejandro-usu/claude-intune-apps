<#
.SYNOPSIS
    Intune Win32 uninstall script for Box Tools (machine-wide), any version.

.DESCRIPTION
    Runs as SYSTEM. Box Tools updates itself, and each release is an MSI with a new product code,
    so a device may no longer have the version this package installed. This script finds every
    installed Box Tools release by the upgrade code they share and uninstalls it, then checks
    that none is left.

    Log: C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\BoxTools-Uninstall.log
    (msiexec's own logs: BoxTools-Uninstall-<product code>.log, next to it)
#>
$ErrorActionPreference = 'Stop'

if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    $powershell64 = Join-Path $env:SystemRoot 'Sysnative\WindowsPowerShell\v1.0\powershell.exe'
    & $powershell64 -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @args
    exit $LASTEXITCODE
}

$AppLogName = 'BoxTools'
$UpgradeCode = '{BA743183-92C2-4F8F-B27E-B7822CAD2095}'  # shared by every Box Tools machine-wide MSI
$LogDir = Join-Path $env:ProgramData 'Microsoft\IntuneManagementExtension\Logs'
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
Start-Transcript -Path (Join-Path $LogDir "$AppLogName-Uninstall.log") -Append | Out-Null

function Get-BoxToolsProductCodes {
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $related = $installer.GetType().InvokeMember('RelatedProducts', 'GetProperty', $null, $installer, @($UpgradeCode))
    @($related | ForEach-Object { $_ })
}

$exitCode = 0
try {
    $productCodes = Get-BoxToolsProductCodes
    if (-not $productCodes) {
        Write-Output 'Box Tools is not installed; nothing to do.'
    }
    foreach ($code in $productCodes) {
        Write-Output "Uninstalling $code"
        $log = Join-Path $LogDir "$AppLogName-Uninstall-$($code.Trim('{}')).log"
        $process = Start-Process "$env:SystemRoot\System32\msiexec.exe" -Wait -PassThru -ArgumentList (
            "/x $code /qn /norestart /l*v `"$log`"")
        Write-Output "msiexec exit code: $($process.ExitCode)"
        if ($process.ExitCode -eq 3010) { $exitCode = 3010 }
        elseif ($process.ExitCode -notin 0, 1605) { throw "msiexec failed with exit code $($process.ExitCode); see $log" }
    }

    $left = Get-BoxToolsProductCodes
    if ($left) { throw "Box Tools is still installed after uninstalling: $($left -join ', ')" }

    Write-Output 'Uninstall complete.'
} catch {
    Write-Error $_ -ErrorAction Continue
    $exitCode = 1
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
