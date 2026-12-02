# Box Tools 4.32.0.1324 (Intune Win32 app)

Installs Box Tools (Box Edit, which opens Box files in desktop apps and saves them back to Box)
for all users, with Box's machine-wide MSI. Box Tools starts for each user at sign-in, so users
who are signed in during the install need to sign out and back in before it works.

Intune runs the MSI directly to install. Uninstalling uses a script, [`source/Uninstall.ps1`](source/Uninstall.ps1),
because Box Tools updates itself and the installed version's product code changes (see
[Uninstall](#uninstall)).

| Component | Source | SHA-256 |
|---|---|---|
| `BoxToolsInstaller-AdminInstall.msi` (Box Tools 4.32.0.1324, x64, per machine) | https://e3.boxcdn.net/box-installers/boxedit/win/currentrelease/BoxToolsInstaller-AdminInstall.msi | `9f59584911be7cf4c28b923154f02dd2b6d6fd8b67f14ddd7f708591c96c5066` |

Box doesn't publish a checksum. The hash matches the one in winget's `Box.BoxTools` 4.32.0.1324
manifest, which was taken independently from the same URL.

**The URL always serves Box's current release**, and Box doesn't offer versioned links. When Box
ships a new version, this app no longer builds: `build.py` stops with a SHA-256 mismatch. That's
the signal to update it (see [Updating](#updating)). Until then, the package already uploaded
to Intune keeps working.

Not in the Microsoft Store (checked December 2026 with `tools/store_check.py`).

Box's license doesn't allow redistributing the installer, so there's no public release, only CI
builds.

Logo ([`logo.png`](logo.png)): the `boxedit.exe` icon from the MSI's Icon table, 256×256 frame,
retrieved 2026-12-02.

## Build the package

```sh
python3 tools/build.py BoxTools/4
# -> out/BoxTools/4/BoxToolsInstaller-AdminInstall.intunewin
```

GitHub Actions also builds it whenever a push changes this folder, and publishes it as the
**BoxTools-4.32.0.1324** artifact. See the [repo README](../../../README.md).

## Intune app settings

| Setting | Value |
|---|---|
| App type | Windows app (Win32) |
| Package file | `BoxToolsInstaller-AdminInstall.intunewin` |
| Name | Box Tools |
| Publisher | Box |
| Install command | `msiexec /i "BoxToolsInstaller-AdminInstall.msi" /qn /norestart /l*v "C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\BoxTools-4.32.0.1324-Install.log"` |
| Uninstall command | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Uninstall.ps1` |
| Install behavior | System |
| Device restart behavior | Determine behavior based on return codes |
| Return codes | defaults |
| OS architecture | x64 |
| Minimum OS | Windows 10 21H2 or later |
| Disk space required | 200 MB |
| Requirement rule (.NET Framework 4.8) | Registry. Key path `HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full`, Value name `Release`, Requirement: Integer comparison, Greater than or equal to `528040`, Associated with a 32-bit app on 64-bit clients: No |
| Detection rules | Registry rule, below |

The name has no version, because Box Tools updates itself (see [Detection rule](#detection-rule)),
so the version a device runs soon differs from the package's.

### Detection rule

| Field | Value |
|---|---|
| Rule type | Registry |
| Key path | `HKEY_LOCAL_MACHINE\SOFTWARE\Box\Box Local Com Service` |
| Value name | `Version` (Intune doesn't require this field, but leave it blank and the rule checks the key's empty default value, so detection fails even though Box Tools installed) |
| Detection method | Version comparison |
| Operator | Greater than or equal to |
| Value | `4.32.0.1324` |
| Associated with a 32-bit app on 64-bit clients | No |

The MSI writes `Version` = its product version to this key, in the 64-bit registry (the
component is flagged 64-bit).

**Greater than or equal, not Equals, and not an MSI product code rule.** The MSI installs and
starts the **Box Edit Upgrade Service**, which keeps Box Tools up to date on its own. Each Box
release is a new MSI with a new product code that replaces the old one (they share the upgrade
code `{BA743183-92C2-4F8F-B27E-B7822CAD2095}`). After a device updates itself, an exact-version
or product-code rule would say Box Tools isn't installed, and Intune would reinstall this older
MSI, which the newer one blocks. The registry value is rewritten by every release, so this rule
keeps working. See [Detection](../../../README.md#detection) in the repo README.

## .NET Framework 4.8

Box Tools 4.23 and later need .NET Framework 4.8 or later. The MSI checks it itself (launch
condition `NETFRAMEWORK480 >= "#528040"`, "Microsoft .NET Framework 4.8 or greater is
required") and won't install without it.

**Don't package or deploy .NET for this.** Every Windows 10 and 11 version Intune and Box still
support ships with .NET Framework 4.8 or 4.8.1 built in: Windows 10 has had 4.8 since 1903, and
Windows 11 has 4.8.1. It's part of Windows and is serviced by Windows Update, so there's nothing
to install, update or remove. Only Windows Server 2019 and older lack it.

The **requirement rule** in the settings above handles any device that doesn't have it anyway:
Intune reports the app as **Not applicable** there, with the reason, instead of running the MSI
and recording an install failure (exit code 1603). `Release` 528040 is the lowest value .NET
Framework 4.8 writes; 4.8.1 is 533320 or higher, so it passes too.

If you ever need Box Tools on a device without 4.8 (an old Windows Server, for example), install
.NET Framework 4.8 there first, outside this app. Don't make it an Intune dependency of this app:
its installer needs a restart and fails on Windows versions that already include it.

This is .NET **Framework**, part of Windows, not the separately installed .NET (5 and later)
runtime. Box Tools needs no .NET runtime app.

## Before rolling out

- **Users who installed Box Tools themselves** (Box's per-user installer, from the Box web app's
  prompt) have it under their own profile. The MSI finds and removes the per-user copy of the
  user it can see, but Box documents an install failure, "Box Tools per-user was found in
  another local user session", when another user signed in to the device has one. See
  [Box's troubleshooting article](https://support.box.com/hc/en-us/articles/15657323986323)
  for that case, and check the install log on any device where the install fails.
- **Pilot** on one device: install, then run `tools/Find-UninstallEntry.ps1` and
  `reg query "HKLM\SOFTWARE\Box\Box Local Com Service" /v Version`, sign in as a user, and open
  a file from Box in a desktop app. Also confirm the **Box Edit Upgrade Service** is running.
- **Arm devices:** the MSI also carries Arm64 builds and installs them on Arm64 Windows. To use
  it there, add ARM64 under OS architecture after piloting on one.

## Updating

Since Box Tools updates itself, there's no rush. Update the package now and then, so new devices
start closer to Box's current version, or as soon as a build fails with a SHA-256 mismatch.

1. Download the new MSI and run `python3 tools/inspect_installer.py <file>.msi` (it prints the
   version, product code and SHA-256). Download it with a browser or `curl`, or with
   `inspect_installer.py <URL>`. Compare the hash with winget's `Box.BoxTools` manifest for that
   version.
2. Update `app.json` (name, version, sha256) and the version strings in this README: the title,
   component table, install log name and detection value. Check that the upgrade code is still
   `{BA743183-92C2-4F8F-B27E-B7822CAD2095}` (the `Upgrade` table, or winget's manifest);
   `Uninstall.ps1` relies on it.
3. In Intune, edit the existing app in place: upload the new `.intunewin`, change the install
   command's log name and the detection rule's value. Devices already on that version or
   newer still pass detection, so nothing reinstalls.

The folder stays `BoxTools/4` for every 4.x release, since each one upgrades the last in place.

## Uninstall

`Uninstall.ps1` asks Windows Installer for every product with Box Tools' upgrade code
(`{BA743183-92C2-4F8F-B27E-B7822CAD2095}`), uninstalls each one with msiexec, and then checks that
none is left, so it removes whatever version the device updated itself to. A plain
`msiexec /x {product code}` would only remove 4.32.0.1324 and fail with 1605 on a device that has
updated.

Logs, in `C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\`:
- `BoxTools-Uninstall.log`, the script's transcript
- `BoxTools-Uninstall-<product code>.log`, msiexec's log for each version it removed

## Troubleshooting

| Symptom | Check |
|---|---|
| Not applicable | The device doesn't have .NET Framework 4.8: `reg query "HKLM\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" /v Release` should print 528040 or higher. See [.NET Framework 4.8](#net-framework-48). |
| Install fails with 1603 | Open `BoxTools-4.32.0.1324-Install.log` and search for `Return value 3`. A per-user Box Tools in another session or a missing .NET Framework 4.8 are the usual causes. |
| Install shows as failed but Box Tools is there | Detection. `reg query "HKLM\SOFTWARE\Box\Box Local Com Service" /v Version` should print 4.32.0.1324 or later. |
| Box Tools doesn't open files for a user | They were signed in during the install. Sign out and back in. |
