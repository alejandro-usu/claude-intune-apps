$ErrorActionPreference = 'Stop'

if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
    $powershell64 = Join-Path $env:SystemRoot 'Sysnative\WindowsPowerShell\v1.0\powershell.exe'
    & $powershell64 -NoProfile -ExecutionPolicy Bypass -File $PSCommandPath @args
    exit $LASTEXITCODE
}

$minimumVersion = [version]'10.0.8'
$registrations = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Zotero * (x64 en-US)'
foreach ($entry in Get-ItemProperty -Path $registrations) {
    [version]$installedVersion = $null
    if ($entry.InstallLocation -and
        [version]::TryParse($entry.DisplayVersion, [ref]$installedVersion) -and
        $installedVersion -ge $minimumVersion -and
        (Test-Path -LiteralPath (Join-Path $entry.InstallLocation 'zotero.exe') -PathType Leaf)) {
        Write-Output "Zotero $installedVersion (x64)"
        exit 0
    }
}
exit 1
