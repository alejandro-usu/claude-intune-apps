$ErrorActionPreference = 'Stop'

if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    $powershell64 = Join-Path $env:SystemRoot 'Sysnative\WindowsPowerShell\v1.0\powershell.exe'
    & $powershell64 -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @args
    exit $LASTEXITCODE
}

$logDir = Join-Path $env:ProgramData 'Microsoft\IntuneManagementExtension\Logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
Start-Transcript -Path (Join-Path $logDir 'Zotero-Uninstall.log') -Append | Out-Null

$exitCode = 0
try {
    $registrations = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Zotero * (x64 en-US)'
    $installLocations = Get-ItemProperty -Path $registrations |
        Select-Object -ExpandProperty InstallLocation -ErrorAction SilentlyContinue |
        Where-Object { $_ } | Sort-Object -Unique

    foreach ($installLocation in $installLocations) {
        $app = Join-Path $installLocation 'zotero.exe'
        $helper = Join-Path $installLocation 'uninstall\helper.exe'
        $restartMarker = "$app.moz-delete"
        if ((Test-Path -LiteralPath $app -PathType Leaf) -and
            -not (Test-Path -LiteralPath $helper -PathType Leaf)) {
            throw "Zotero is installed in $installLocation but uninstall\helper.exe is missing."
        }
        if (Test-Path -LiteralPath $helper -PathType Leaf) {
            Write-Output "Uninstalling Zotero from $installLocation."
            $process = Start-Process -FilePath $helper -ArgumentList '/S' -PassThru
            if (-not $process.WaitForExit(120000)) {
                throw 'Zotero uninstall helper did not exit within two minutes.'
            }
            # NSIS runs a temporary copy of the uninstaller. Check the files after the helper exits.
            $timer = [Diagnostics.Stopwatch]::StartNew()
            while (((Test-Path -LiteralPath $app) -or (Test-Path -LiteralPath $helper)) -and
                -not (Test-Path -LiteralPath $restartMarker) -and $timer.Elapsed.TotalSeconds -lt 120) {
                Start-Sleep -Seconds 2
            }
        }
        if (Test-Path -LiteralPath $restartMarker) {
            Write-Output "Zotero requested a restart to finish cleanup in $installLocation."
            $exitCode = 3010
        } elseif ((Test-Path -LiteralPath $app) -or (Test-Path -LiteralPath $helper)) {
            throw "Zotero uninstall did not finish in $installLocation. Close Zotero and retry."
        }
    }
} catch {
    Write-Error $_ -ErrorAction Continue
    $exitCode = 1
} finally {
    Stop-Transcript | Out-Null
}
exit $exitCode
