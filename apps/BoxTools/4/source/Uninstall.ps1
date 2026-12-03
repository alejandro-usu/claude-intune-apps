<#
.SYNOPSIS
    Intune Win32 uninstall script for Box Tools (machine-wide), any version.

.DESCRIPTION
    Runs as SYSTEM. Box Tools updates itself (the Box Edit Upgrade Service), and each release is an
    MSI with a new product code, so a device may no longer have the version this package installed.
    An update can also be running at the moment this script starts: halfway through, the old
    version is already unregistered and the new one not yet, so a plain lookup finds nothing.
    This script:
      1. stops the Box Edit Upgrade Service, so it can't start an update while Box Tools goes
      2. waits for any Windows Installer installation in progress (such as an update it started)
      3. finds every installed Box Tools release by the upgrade code they share, and uninstalls it
      4. checks that none is left and that the registry value the Intune detection rule reads is
         gone, and goes round again from step 2 if not (an update finished in between)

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
$UpgradeService = 'Box Edit Upgrade Service'
# What the Intune detection rule reads (64-bit registry; this script runs as 64-bit PowerShell).
$DetectionKey = 'HKLM:\SOFTWARE\Box\Box Local Com Service'
$Rounds = 3
$LogDir = Join-Path $env:ProgramData 'Microsoft\IntuneManagementExtension\Logs'
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
Start-Transcript -Path (Join-Path $LogDir "$AppLogName-Uninstall.log") -Append | Out-Null

function Get-BoxToolsProductCodes {
    $installer = New-Object -ComObject WindowsInstaller.Installer
    $related = $installer.GetType().InvokeMember('RelatedProducts', 'GetProperty', $null, $installer, @($UpgradeCode))
    @($related | ForEach-Object { $_ })
}

function Get-DetectedVersion {
    (Get-ItemProperty -LiteralPath $DetectionKey -Name Version -ErrorAction SilentlyContinue).Version
}

function Test-InstallInProgress {
    # Windows Installer holds this mutex while any installation runs.
    $mutex = $null
    try {
        if ([System.Threading.Mutex]::TryOpenExisting('Global\_MSIExecute', [ref]$mutex)) {
            $mutex.Dispose()
            return $true
        }
        return $false
    } catch {
        return $true  # it exists, but can't be opened (access denied)
    }
}

function Wait-InstallInProgress([int]$TimeoutSeconds = 900) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $said = $false
    while (Test-InstallInProgress) {
        if ((Get-Date) -gt $deadline) { throw "Another installation is still running after $TimeoutSeconds seconds" }
        if (-not $said) { Write-Output 'Another installation is in progress (a Box Tools update?); waiting for it.'; $said = $true }
        Start-Sleep -Seconds 5
    }
}

# Writes its progress as output, so it doesn't return a value: it sets $script:exitCode for a
# restart instead.
function Uninstall-Product([string]$Code) {
    $log = Join-Path $LogDir "$AppLogName-Uninstall-$($Code.Trim('{}')).log"
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        Write-Output "Uninstalling $Code"
        $process = Start-Process "$env:SystemRoot\System32\msiexec.exe" -Wait -PassThru -ArgumentList (
            "/x $Code /qn /norestart /l*v `"$log`"")
        Write-Output "msiexec exit code: $($process.ExitCode)"
        if ($process.ExitCode -ne 1618) { break }  # 1618: another installation started first
        Wait-InstallInProgress
    }
    if ($process.ExitCode -eq 3010) { $script:exitCode = 3010; return }
    if ($process.ExitCode -notin 0, 1605) {  # 1605: already gone (removed by an update)
        throw "msiexec failed with exit code $($process.ExitCode); see $log"
    }
}

$exitCode = 0
try {
    $service = Get-Service -Name $UpgradeService -ErrorAction SilentlyContinue
    if ($service -and $service.Status -ne 'Stopped') {
        Write-Output "Stopping the $UpgradeService"
        # Not fatal: uninstalling stops and removes it anyway; this only closes the window for an update.
        try { Stop-Service -Name $UpgradeService -Force } catch { Write-Output "Couldn't stop it ($_); carrying on." }
    }

    for ($round = 1; $round -le $Rounds; $round++) {
        Wait-InstallInProgress
        $productCodes = Get-BoxToolsProductCodes
        if ($round -eq 1 -and -not $productCodes) { Write-Output 'No Box Tools product is installed.' }
        foreach ($code in $productCodes) { Uninstall-Product $code }

        Start-Sleep -Seconds 5  # let an update launched just before the service stopped show itself
        Wait-InstallInProgress
        $left = Get-BoxToolsProductCodes
        $version = Get-DetectedVersion
        if (-not $left -and -not $version) { break }
        $state = "products: $(if ($left) { $left -join ', ' } else { 'none' }); detection value: $(if ($version) { $version } else { 'none' })"
        if ($round -eq $Rounds) { throw "Box Tools is still installed after $Rounds rounds ($state)" }
        Write-Output "Box Tools is still there ($state), probably an update that finished meanwhile; going again."
    }

    Write-Output 'Uninstall complete.'
} catch {
    Write-Error $_ -ErrorAction Continue
    $exitCode = 1
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
