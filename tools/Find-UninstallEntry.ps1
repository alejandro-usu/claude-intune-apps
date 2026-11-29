<#
.SYNOPSIS
    Shows what an installed app registered for uninstalling, to fill in its README: its version,
    whether it's 64- or 32-bit, its uninstall command, and a detection rule.

.DESCRIPTION
    Copy it to a test device and run it there after installing the app. It doesn't need to be
    elevated:
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Find-UninstallEntry.ps1 -Name 'Notepad++'

    Windows lists every installed program under an Uninstall key in the registry. This searches
    those keys for display names that contain -Name, and for each match shows:
      - its name, version, publisher and install folder
      - where it registered: the 64-bit registry (a 64-bit app), the 32-bit registry (a 32-bit
        app), or HKEY_CURRENT_USER (installed for that user only, which an Intune app installed
        as System doesn't do)
      - the uninstall command it registered, and its silent one if it has that too
      - a "### Detection rule" table in the format the README and the website use

    It opens the 64-bit and 32-bit registry views explicitly. A plain Get-ItemProperty on
    HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\* sees only one of them, and in
    32-bit PowerShell (which the Intune agent starts) that's the 32-bit one, so 64-bit apps would
    be missing.

.PARAMETER Name
    Part of the app's name as Settings > Apps shows it, for example 'Python 3.15'.

.EXAMPLE
    .\Find-UninstallEntry.ps1 -Name 'Python 3.15'
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Name
)

$UninstallKey = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
$LogDir = 'C:\ProgramData\Microsoft\IntuneManagementExtension\Logs'

function Get-UninstallEntry([string]$Name) {
    # A 32-bit Windows has a single registry view.
    $places = @()
    if ([Environment]::Is64BitOperatingSystem) {
        $places += @{ Hive = 'LocalMachine'; View = 'Registry64'; Bits = 64 }
        $places += @{ Hive = 'LocalMachine'; View = 'Registry32'; Bits = 32 }
    } else {
        $places += @{ Hive = 'LocalMachine'; View = 'Default'; Bits = 32 }
    }
    $places += @{ Hive = 'CurrentUser'; View = 'Default'; Bits = 0 }

    foreach ($place in $places) {
        $base = [Microsoft.Win32.RegistryKey]::OpenBaseKey($place.Hive, $place.View)
        $uninstall = $base.OpenSubKey($UninstallKey)
        if ($uninstall) {
            foreach ($keyName in $uninstall.GetSubKeyNames()) {
                $key = $uninstall.OpenSubKey($keyName)
                if (-not $key) { continue }
                $displayName = [string]$key.GetValue('DisplayName')
                if ($displayName -and $displayName.IndexOf($Name, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
                    [pscustomobject]@{
                        DisplayName          = $displayName
                        DisplayVersion       = [string]$key.GetValue('DisplayVersion')
                        Publisher            = [string]$key.GetValue('Publisher')
                        InstallLocation      = [string]$key.GetValue('InstallLocation')
                        # Unexpanded, to show any environment variables: Intune doesn't expand
                        # them in uninstall commands.
                        UninstallString      = [string]$key.GetValue('UninstallString', $null, 'DoNotExpandEnvironmentNames')
                        QuietUninstallString = [string]$key.GetValue('QuietUninstallString', $null, 'DoNotExpandEnvironmentNames')
                        WindowsInstaller     = ($key.GetValue('WindowsInstaller') -eq 1)
                        SystemComponent      = ($key.GetValue('SystemComponent') -eq 1)
                        Bits                 = $place.Bits
                        KeyName              = $keyName
                    }
                }
                $key.Close()
            }
            $uninstall.Close()
        }
        $base.Close()
    }
}

function Format-UninstallEntry($Entry) {
    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add('')
    $lines.Add(('== {0} {1}' -f $Entry.DisplayName, $Entry.DisplayVersion))
    $lines.Add(('Publisher:          {0}' -f $Entry.Publisher))
    if ($Entry.InstallLocation) { $lines.Add(('Install folder:     {0}' -f $Entry.InstallLocation)) }
    if ($Entry.Bits -eq 64) {
        $lines.Add('Registered in:      HKEY_LOCAL_MACHINE, 64-bit registry: a 64-bit app')
    } elseif ($Entry.Bits -eq 32) {
        $lines.Add('Registered in:      HKEY_LOCAL_MACHINE, 32-bit registry (WOW6432Node on 64-bit Windows): a 32-bit app')
    } else {
        $lines.Add('Registered in:      HKEY_CURRENT_USER: installed for this user only')
    }
    $lines.Add(('Uninstall string:   {0}' -f $Entry.UninstallString))
    if ($Entry.QuietUninstallString) { $lines.Add(('Quiet uninstall:    {0}' -f $Entry.QuietUninstallString)) }
    if ($Entry.SystemComponent) {
        $lines.Add('Hidden from Settings > Apps (SystemComponent = 1): usually a part of another app.')
    }

    if ($Entry.Bits -eq 0) {
        $lines.Add('')
        $lines.Add('An Intune app installed as System can''t produce or detect a per-user install. Look for the')
        $lines.Add('installer''s all-users option, or set the Intune app''s install behavior to User.')
        return $lines
    }

    $isMsi = $Entry.WindowsInstaller -and ($Entry.KeyName -match '^\{[0-9A-Fa-f-]{36}\}$')
    $lines.Add('')
    $lines.Add('Uninstall command:')
    if ($isMsi) {
        $lines.Add(('    msiexec /x {0} /qn /norestart /l*v "{1}\<App>-<version>-Uninstall.log"' -f $Entry.KeyName, $LogDir))
    } elseif ($Entry.QuietUninstallString) {
        $lines.Add(('    {0}' -f $Entry.QuietUninstallString))
    } else {
        $lines.Add(('    {0}  plus its silent switch (tools/inspect_installer.py names the installer type)' -f $Entry.UninstallString))
    }
    if (($Entry.UninstallString + $Entry.QuietUninstallString) -match '%') {
        $lines.Add('    It contains environment variables, which Intune doesn''t expand in uninstall commands:')
        $lines.Add('    write the path out in full.')
    }

    $lines.Add('')
    $lines.Add('### Detection rule')
    $lines.Add('')
    $lines.Add('| Field | Value |')
    $lines.Add('|---|---|')
    if ($isMsi) {
        $lines.Add('| Rule type | MSI |')
        $lines.Add(('| MSI product code | `{0}` |' -f $Entry.KeyName))
        $lines.Add('| MSI product version check | Yes |')
        $lines.Add('| Operator | Equals |')
        $lines.Add(('| Value | `{0}` |' -f $Entry.DisplayVersion))
        $lines.Add('')
        $lines.Add('Intune compares the MSI''s ProductVersion, which tools/inspect_installer.py shows; the version')
        $lines.Add('above is what Settings > Apps shows, which is usually the same.')
    } else {
        $associated = 'No'
        if ($Entry.Bits -eq 32) { $associated = 'Yes' }
        $lines.Add('| Rule type | Registry |')
        $lines.Add(('| Key path | `HKEY_LOCAL_MACHINE\{0}\{1}` |' -f $UninstallKey, $Entry.KeyName))
        $lines.Add('| Value name | `DisplayVersion` |')
        $lines.Add('| Detection method | String comparison |')
        $lines.Add('| Operator | Equals |')
        $lines.Add(('| Value | `{0}` |' -f $Entry.DisplayVersion))
        $lines.Add(('| Associated with a 32-bit app on 64-bit clients | {0} |' -f $associated))
    }
    $lines.Add('')
    $lines.Add('For an app that updates itself, compare versions with "Greater than or equal to" instead;')
    $lines.Add('see Detection in the repo README.')
    return $lines
}

$entries = @(Get-UninstallEntry -Name $Name)
if ($entries.Count -eq 0) {
    Write-Output ("No installed app's name contains '{0}'. Try part of the name as Settings > Apps shows it." -f $Name)
    exit 1
}
foreach ($entry in $entries) {
    Format-UninstallEntry $entry | Write-Output
}
