# Beekeeper Studio 6.3.5 (Intune Win32 app)

Installs Beekeeper Studio 6.3.5, the SQL editor and database manager, for all users on x64
Windows, from the vendor's MSI for IT administrators. It installs to
`C:\Program Files\Beekeeper Studio` with a Start menu shortcut for all users, and never updates
itself: Intune deploys each new version. Installs the Microsoft Visual C++ Redistributable (x64)
first if the device doesn't have it, since the MSI refuses to install without it.

| Component | Source | SHA-256 |
|---|---|---|
| `Beekeeper-Studio-6.3.5.msi` (x64, per machine) | https://github.com/beekeeper-studio/beekeeper-studio/releases/download/v6.3.5/Beekeeper-Studio-6.3.5.msi | `174f761359306b89c7ac47234914be8d5232409bc7bcfd0657b9db8a78338629` |
| `VC_redist.x64.exe` (Microsoft Visual C++ 2015-2022 Redistributable 14.52.37029.0) | https://download.visualstudio.microsoft.com/download/pr/78d061c5-9ef3-42ab-98ed-3309d1095dc4/9C02C9ED120F671B900E6B9471D890E3B2414117A7E53F4AE2E855466FA2B7C9/VC_redist.x64.exe | `9c02c9ed120f671b900e6b9471d890e3b2414117a7e53f4ae2e855466fa2b7c9` |

Where the hashes come from, checked December 5, 2026:
- **The MSI:** the SHA-256 GitHub shows for the file on the
  [v6.3.5 release](https://github.com/beekeeper-studio/beekeeper-studio/releases/tag/v6.3.5)
  (GitHub computes it when the asset is uploaded). The vendor's own `latest.yml` and winget's
  `beekeeper-studio.beekeeper-studio` 6.3.5 manifest cover only the `.exe` installer, but the
  `.exe`'s hash on the same release page matches both of them. The downloaded MSI matched.
- **The Visual C++ Redistributable:** the hash is part of Microsoft's own download URL, and
  winget's `Microsoft.VCRedist.2015+.x64` 14.52.37029.0 manifest has the same URL and hash.

6.3.5 (December 3, 2026) is the latest release on December 5, 2026.

**Why the MSI, not the `.exe` installer:** Beekeeper Studio's
[Windows enterprise deployment guide](https://docs.beekeeperstudio.io/installation/windows-enterprise/)
makes the MSI for Intune and similar tools. The `.exe` installs per user by default and updates
itself; an MSI install is per machine, has a fixed version, and only tells users when a new
release is out (see [Update notice](#update-notice)).

Microsoft Store: not checked. `tools/store_check.py` couldn't reach the Store from the session
that added this app. The vendor lists no Store edition, only the `.exe`, the MSI and winget.

No public release (`release` is off): the app is GPLv3, but the binaries include Beekeeper
Studio's commercial code (`src-commercial`, under its commercial EULA), and the package also
carries Microsoft's Visual C++ Redistributable. Redistributing those hasn't been confirmed.

Logo ([`logo.png`](logo.png)): `apps/studio/public/icons/png/512x512.png` from the
beekeeper-studio repository at tag v6.3.5 (the app's Windows icon), resized to 256×256,
retrieved 2026-12-05.

## Build

```sh
python3 tools/build.py BeekeeperStudio/6
# -> out/BeekeeperStudio/6/Install.intunewin
```

GitHub Actions builds it as the **BeekeeperStudio-6.3.5** artifact and tests install, detection
and uninstall on a Windows runner. The runner already has the Visual C++ Redistributable, so
the test doesn't exercise step 1 of the install; the [pilot](#pilot-test) does.

## Intune app settings

| Setting | Value |
|---|---|
| App type | Windows app (Win32) |
| Package file | `Install.intunewin` |
| Name | Beekeeper Studio 6.3.5 |
| Publisher | Beekeeper Studio Team |
| Install command | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Install.ps1` |
| Uninstall command | `msiexec /x {AEE6FBCF-9BC7-4304-BC1F-9B85F2FB9D25} /qn /norestart /l*v "C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\BeekeeperStudio-6.3.5-Uninstall.log"` |
| Install behavior | System |
| Device restart behavior | Determine behavior based on return codes |
| Return codes | defaults |
| OS architecture | x64 |
| Minimum OS | Windows 10 21H2 or later |
| Disk space required | 1500 MB |
| Detection rules | MSI rule, below |
| Dependencies | None |
| Supersedence | None. For a Beekeeper Studio Win32 app made from the `.exe` installer, see [Before rolling out](#before-rolling-out). |

The install command runs a script, because the Visual C++ Redistributable has to go on first.
It uses plain `powershell.exe` (Intune starts it as 32-bit PowerShell, and the script relaunches
itself as 64-bit). See [Intune conventions](../../../README.md#intune-conventions).

Disk space: the installed app is 1.25 GB.

### Detection rule

| Field | Value |
|---|---|
| Rule type | MSI |
| MSI product code | `{AEE6FBCF-9BC7-4304-BC1F-9B85F2FB9D25}` |
| MSI product version check | Yes |
| Operator | Equals |
| Value | `6.3.5.0` |

**Every Beekeeper Studio MSI has a new product code**, so the uninstall command and this rule
change with every version (see [Updating](#updating)). All versions share the upgrade code
`{D5B3EEEB-1754-55D1-A12B-C0245BF59784}`, which is how a new MSI replaces the old one.

## What the install does

[`source/Install.ps1`](source/Install.ps1):

1. Checks for the Microsoft Visual C++ Redistributable (x64), as the MSI does: the `Installed`
   value under `HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64`, in either registry
   view. If it's missing, or older than the packaged 14.52.37029.0, it runs
   `VC_redist.x64.exe /install /quiet /norestart`. The newer-runtime check is there because
   libraries built with a newer Visual C++, like the app's DuckDB, libSQL and Snowflake
   drivers, can crash on an older runtime.
2. Runs `msiexec /i "Beekeeper-Studio-6.3.5.msi" /qn /norestart`, then checks that
   `C:\Program Files\Beekeeper Studio\Beekeeper Studio.exe` is there.

The script exits with 3010 (soft restart in Intune) if either installer asks for a restart. The
runtime installer does that when it replaces DLLs that are in use; Beekeeper Studio works without
waiting for it. A 1618 from either installer (another installation in progress) is passed on, so
Intune retries.

Logs, in `C:\ProgramData\Microsoft\IntuneManagementExtension\Logs\`:
- `BeekeeperStudio-Install.log`, the script's transcript
- `BeekeeperStudio-VCRedist-Install.log` (and logs it names next to it), if the runtime was installed
- `BeekeeperStudio-6.3.5-Install.log`, msiexec's log

Users' connections, saved queries and settings are in their own `%APPDATA%\beekeeper-studio`,
and stay across upgrades and uninstalls.

### Update notice

The MSI puts `msi-install.txt` next to `Beekeeper Studio.exe`. When the app sees it, it never
downloads or installs updates, and doesn't offer beta releases. It still checks GitHub at
startup and once a day, and when a new stable release is out, tells users to contact their
administrator. To turn the notice off, deploy
`C:\ProgramData\beekeeper-studio\system.config.ini` with:

```ini
[general]
checkForUpdatesDisabled = true
```

Settings in that file apply to every user and override their own. This package doesn't create
it; see the vendor's [Managing Settings](https://docs.beekeeperstudio.io/installation/windows-enterprise/#managing-settings)
for what else it can set.

## Uninstall

The uninstall command removes Beekeeper Studio with msiexec. It leaves:
- the Visual C++ Redistributable, which other apps use too
- users' data in `%APPDATA%\beekeeper-studio`
- `C:\ProgramData\beekeeper-studio\system.config.ini`, if you deployed one

## Before rolling out

- **Copies installed with the `.exe` installer.** Beekeeper Studio says not to mix them with the
  MSI. A per-user `.exe` install (the default, in the user's profile) stays, keeps updating
  itself and adds a second Start menu entry: have users uninstall it from **Settings → Apps**.
  An all-users `.exe` install uses the same `C:\Program Files\Beekeeper Studio` folder: remove
  it before the MSI goes on. If it was a Win32 app in Intune, supersede it with this one,
  **Uninstall previous version = Yes**, after checking its uninstall command works.
- **Arm devices:** this x64 MSI installs on Windows on Arm too and runs under emulation. The
  vendor also publishes `Beekeeper-Studio-<version>-arm64.msi`, which needs the ARM64 runtime;
  that would be a separate app here. Assign only one of the two to a device: each replaces the
  other.

## Updating

Each 6.x release upgrades the last in place, so the folder stays `BeekeeperStudio/6`.

1. Download the new `Beekeeper-Studio-<version>.msi` from the release and compare its SHA-256
   with the one on the release page. `python3 tools/inspect_installer.py <file>.msi` prints the
   hash, the product code and the version.
2. Update `app.json` (name, version, URL, sha256), the MSI's file name in
   `source/Install.ps1`, and this README: the title, component table, Name, uninstall command
   (product code and log name) and detection rule (product code and version).
3. Optionally move the Visual C++ Redistributable to the newest version in winget's
   `Microsoft.VCRedist.2015+.x64` manifests: its URL and sha256 in `app.json`, and
   `$VCRedistVersion` in `Install.ps1`.
4. In Intune, edit the existing app in place: upload the new `Install.intunewin`, and change the
   name, uninstall command and detection rule. Devices on the old version fail the new rule and
   get the new MSI, which replaces the old version.

## Troubleshooting

| Symptom | Check |
|---|---|
| Install fails, exit code 1 | `BeekeeperStudio-Install.log` names the step and exit code. For msiexec, search `BeekeeperStudio-6.3.5-Install.log` for `Return value 3`. |
| MSI log: "requires the Microsoft Visual C++ Redistributable" | Step 1 didn't leave the runtime registered. Open `BeekeeperStudio-VCRedist-Install.log`. |
| MSI log: "A newer version of Beekeeper Studio is already installed" | The device has a newer MSI from somewhere else. Uninstall it, or update this app. |
| Install shows as failed, but Beekeeper Studio is there | Detection. `tools/Find-UninstallEntry.ps1 -Name 'Beekeeper Studio'` shows the installed product code and version. |
| Two Beekeeper Studio entries in the Start menu | A user also has the `.exe` version in their profile. See [Before rolling out](#before-rolling-out). |

## Pilot test

Tested on <device>, <date>:
- [ ] Install from Intune succeeds, and the transcript's `Host Application` is the `Sysnative` PowerShell
- [ ] On a device without the Visual C++ Redistributable (or with an older one), the transcript shows it installed, and the MSI installs after it
- [ ] Detection reports installed afterwards
- [ ] `Find-UninstallEntry.ps1 -Name 'Beekeeper Studio'` shows 6.3.5.0, the 64-bit registry and `{AEE6FBCF-9BC7-4304-BC1F-9B85F2FB9D25}`
- [ ] A standard user starts Beekeeper Studio from the Start menu, connects to a database (SQLite is enough), and sees no update download offer
- [ ] Uninstall from Intune succeeds, and detection reports not installed
- [ ] Reinstall works
