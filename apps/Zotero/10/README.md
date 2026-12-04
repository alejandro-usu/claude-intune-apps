# Zotero 10 (Intune Win32 app)

Installs Zotero 10.0.8 for all users on x64 Windows with Zotero's own silent installer. A fresh
installation uses `C:\Program Files\Zotero`. The browser connector is a separate extension.

| Component | Source | SHA-256 |
|---|---|---|
| `Zotero-10.0.8_x64_setup.exe` | https://download.zotero.org/client/release/10.0.8/Zotero-10.0.8_x64_setup.exe | `1ba5d091fd24b50db1159c71650f55303d99c82e66494dc09eddab76a4179d73` |

The checksum comes from the [WinGet `DigitalScholar.Zotero` installer manifest](https://github.com/microsoft/winget-pkgs/blob/master/manifests/d/DigitalScholar/Zotero/10.0.8/DigitalScholar.Zotero.installer.yaml).
Zotero's [version history](https://www.zotero.org/support/changelog#changes_in_1008_november_6_2026)
lists 10.0.8 as the latest Windows release checked on December 4, 2026. Version 10.0.9 is Mac-only.

`tools/store_check.py Zotero` found no Microsoft Store listing on December 4, 2026. The WinGet manifest
points to Zotero's installer. The package is available as a CI artifact. Public GitHub Release
publishing is disabled while redistribution terms for this package are unverified.

Logo ([`logo.png`](logo.png)): the `zotero.exe` icon from `Zotero-10.0.8_x64_setup.exe`, 256×256
frame, retrieved 2026-12-04.

## Build the package

```sh
python3 tools/build.py Zotero/10
# -> out/Zotero/10/Zotero-10.0.8_x64_setup.intunewin
```

GitHub Actions builds the package as **Zotero-10.0.8** and tests install, detection and uninstall
as SYSTEM on Windows.

## Intune app settings

| Setting | Value |
|---|---|
| App type | Windows app (Win32) |
| Package file | `Zotero-10.0.8_x64_setup.intunewin` |
| Name | Zotero |
| Publisher | Corporation for Digital Scholarship |
| Install command | `Zotero-10.0.8_x64_setup.exe /S` |
| Uninstall command | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1` |
| Install behavior | System |
| Device restart behavior | Determine behavior based on return codes |
| Return codes | defaults |
| OS architecture | x64 |
| Minimum OS | Windows 10 21H2 or later |
| Disk space required | 500 MB |
| Detection rules | Custom script: [`Detect.ps1`](Detect.ps1), "Run script as 32-bit process" = **No** |
| Dependencies | None |
| Supersedence | For an older Zotero Win32 app, set **Uninstall previous version** to **No** |

### Detection

`Detect.ps1` reads Zotero's x64 uninstall registrations from the 64-bit HKLM registry and
requires `DisplayVersion` at least `10.0.8` and `zotero.exe` in the registered install location.
Zotero's [post-update code](https://github.com/zotero/zotero/blob/10.0.8/app/win/installer/shared.nsh)
refreshes the registrations as versions change. The minimum version lets already updated
devices pass detection.

## Install and uninstall

The vendor installer upgrades older copies in place and can close running Zotero processes
during silent installation. Schedule upgrades outside active sessions on shared devices.
On a fresh install, check `C:\Program Files\Zotero\install.log` for installer diagnostics.

The uninstall script runs the installed copy's `uninstall\helper.exe /S` and checks that
the program files it tracks are gone. It reports a soft reboot if Zotero marks cleanup for
restart. User libraries and profiles stay on disk. The transcript is
`C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\Zotero-Uninstall.log`.

## Updating

For a new 10.x release, update the installer URL, SHA-256, version and setup file in `app.json`,
and the installer filename and detection floor in this folder. Upload the new package to the
existing Intune app and replace the install command and uploaded detection script. Zotero
below the new floor will be upgraded.

## Pilot test

- Install as SYSTEM on one x64 device and use `tools/Find-UninstallEntry.ps1 -Name 'Zotero'` to check the machine registration.
- Sign in as a standard user, launch Zotero and check the Word integration if used.
- Confirm detection, uninstall and reinstall in Company Portal as applicable. Check that the test user's library survives uninstall and reinstall.
- When replacing a previous Zotero app, confirm that an older copy upgrades and a newer copy passes detection.
