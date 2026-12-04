#!/usr/bin/env python3
"""Install, detect and uninstall an app on a Windows machine, the way Intune does.

Only for a throwaway Windows machine, such as the GitHub Actions Windows runner the CI workflow
uses, or a test VM: it really installs and uninstalls software. Needs admin rights, Python 3.9+
and pip install cryptography olefile.

First it builds the .intunewin of the app, and of the app it depends on (dependsOn), with
build.py, and unpacks them with intunewin.py, as the Intune agent unpacks them on a device. Then,
for the app, after installing the app it depends on the same way:
  1. checks that the detection rule says "not installed"
  2. runs the README's install command as SYSTEM, from 32-bit cmd.exe in the package folder.
     Intune's agent is 32-bit, so powershell.exe and msiexec.exe start as their 32-bit copies,
     as on a device, and the scripts' relaunch as 64-bit PowerShell gets tested too.
  3. checks the detection rule: the README's "### Detection rule" table (Registry or MSI), or
     Detect.ps1, run as SYSTEM in 64-bit PowerShell (or 32-bit, if the README says Yes to "Run
     script as 32-bit process"). A script detects the app when it exits 0 and writes to stdout.
  4. runs the README's uninstall command the same way, and checks detection says "not installed"

The README's return codes must be "defaults": 0 and 1707 succeed, 3010 and 1641 succeed with a
restart (not done here), and 1618 (another installation in progress) is retried.

What it can't show: anything for a signed-in user (Active Setup, per-user settings), restarts,
and Intune itself (retries, dependencies, supersedence, Company Portal). Pilot on a device for
those. GitHub's runners also run Windows Server, not Windows 11.

Work files, command output and a copy of the Intune logs folder go to out/_test/.

The packages' fingerprint (out/_test/fingerprint.json) hashes everything the test depends on:
for the app and the app it depends on, the unpacked package's files, the README's Intune app
settings and detection rule tables and Detect.ps1; plus this script, intunewin.py and the CI job
that runs them. CI skips the test when a package with the same fingerprint already passed, so a
change elsewhere (in build.py, say) that leaves the package the same isn't tested again.

Usage:
    python tools/test_app.py BoxTools/4
    python tools/test_app.py --prepare BoxTools/4    (CI) only build, unpack and fingerprint
    python tools/test_app.py --prepared BoxTools/4   (CI) then test what --prepare unpacked
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build  # noqa: E402

WORK = os.path.join(build.OUT, "_test")
SYSTEMROOT = os.environ.get("SystemRoot", r"C:\Windows")
CMD = {32: os.path.join(SYSTEMROOT, "SysWOW64", "cmd.exe"), 64: os.path.join(SYSTEMROOT, "System32", "cmd.exe")}
POWERSHELL = r"powershell.exe -NoProfile -ExecutionPolicy Bypass -File"
INTUNE_LOGS = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Microsoft", "IntuneManagementExtension", "Logs")
SUCCESS = {0: "success", 1707: "success", 3010: "success, restart needed", 1641: "success, restart started"}
RETRY, RETRIES, RETRY_WAIT = 1618, 3, 60
TIMEOUT = 60 * 60
IN_CI = bool(os.environ.get("GITHUB_ACTIONS"))
summary = []


def fail(message):
    print(f"::error::{message}" if IN_CI else f"FAIL: {message}", flush=True)
    summary.append(f"- **FAIL:** {message}")
    raise SystemExit(1)


def step(message):
    print(f"\n== {message}", flush=True)


def ok(message):
    print(f"  OK: {message}", flush=True)
    summary.append(f"- {message}")


# --- README ----------------------------------------------------------------------------------

def readme(app):
    with open(os.path.join(build.APPS, app, "README.md"), encoding="utf-8") as f:
        return f.read()


def cell(rows, name, required=True):
    for key, value in rows:
        if build.plain(key).strip() == name:
            return value
    if required:
        fail(f'the README table has no "{name}" row')
    return None


def code(value):
    """The first `code span` of a cell (where commands and values are), else the cell as plain text."""
    match = re.search(r"`([^`]*)`", value)
    return match.group(1) if match else build.plain(value).strip()


def settings(app):
    rows = build.section_table(readme(app), "## Intune app settings")
    if not rows:
        fail(f"{app}: README has no Intune app settings table")
    codes = build.plain(cell(rows, "Return codes")).strip().lower()
    if codes != "defaults":
        fail(f'{app}: return codes are "{codes}"; only "defaults" is supported')
    return code(cell(rows, "Install command")), code(cell(rows, "Uninstall command")), rows


# --- Running as SYSTEM -----------------------------------------------------------------------

def run_as_system(label, command, cwd, bits):
    """Run a command line through cmd.exe as SYSTEM, in cwd. Returns (exit code, stdout, stderr)."""
    slug = re.sub(r"[^A-Za-z0-9.]+", "-", label).strip("-")
    run_dir = os.path.join(WORK, "runs", f"{len(os.listdir(os.path.join(WORK, 'runs'))):02d}-{slug}")
    os.makedirs(run_dir)
    out, err, rc = (os.path.join(run_dir, n) for n in ("stdout.txt", "stderr.txt", "exitcode.txt"))
    wrapper = os.path.join(run_dir, "run.cmd")
    with open(wrapper, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("@echo off\n")
        f.write(f'cd /d "{cwd}"\n')
        # Batch files expand %...%; none of the commands use it, but keep it literal anyway.
        f.write(f'{command.replace("%", "%%")} > "{out}" 2> "{err}"\n')
        # Parenthesised, so an exit code of 0-9 isn't read as a stream redirection ("0>").
        f.write(f'(echo %ERRORLEVEL%)> "{rc}.tmp"\n')
        f.write(f'move /y "{rc}.tmp" "{rc}" > nul\n')
    task = f"intune-app-test-{os.getpid()}-{os.path.basename(run_dir)}"
    script = f"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute '{CMD[bits]}' -Argument '/c "{wrapper}"'
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Seconds {TIMEOUT + 300}) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName '{task}' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName '{task}'
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], check=True)
    try:
        deadline = time.monotonic() + TIMEOUT
        while not os.path.exists(rc):
            if time.monotonic() > deadline:
                fail(f"{label}: still running after {TIMEOUT // 60} minutes")
            time.sleep(2)
    finally:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        f"Unregister-ScheduledTask -TaskName '{task}' -Confirm:$false"], check=False)

    def read(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    return int(read(rc)), read(out), read(err)


def run_command(label, command, cwd):
    """Run an install or uninstall command like Intune: as SYSTEM, from 32-bit cmd.exe."""
    print(f"  command: {command}", flush=True)
    for attempt in range(RETRIES + 1):
        exit_code, out, err = run_as_system(label, command, cwd, 32)
        for name, text in (("stdout", out), ("stderr", err)):
            if text:
                print(f"  --- {name}:\n" + "\n".join(f"  | {line}" for line in text.splitlines()), flush=True)
        if exit_code == RETRY and attempt < RETRIES:
            print(f"  exit code 1618 (another installation in progress): retrying in {RETRY_WAIT}s", flush=True)
            time.sleep(RETRY_WAIT)
            continue
        break
    if exit_code not in SUCCESS:
        fail(f"{label}: exit code {exit_code}")
    ok(f"{label}: exit code {exit_code} ({SUCCESS[exit_code]})")


# --- Detection -------------------------------------------------------------------------------

def version_key(text):
    parts = [int(p) for p in re.findall(r"\d+", text)]
    return tuple(parts + [0] * (4 - len(parts)))


OPERATORS = {
    "Equals": lambda a, b: a == b,
    "Not equal to": lambda a, b: a != b,
    "Greater than": lambda a, b: a > b,
    "Greater than or equal to": lambda a, b: a >= b,
    "Less than": lambda a, b: a < b,
    "Less than or equal to": lambda a, b: a <= b,
}


def compare(method, actual, operator, expected):
    if operator not in OPERATORS:
        fail(f'unsupported operator "{operator}"')
    if method == "Version comparison":
        actual, expected = version_key(str(actual)), version_key(expected)
    elif method == "Integer comparison":
        actual, expected = int(actual), int(expected)
    elif method == "String comparison":
        actual = str(actual)
    else:
        fail(f'unsupported detection method "{method}"')
    return OPERATORS[operator](actual, expected)


def registry_rule(rows):
    import winreg
    path = code(cell(rows, "Key path"))
    hive_name, _, subkey = path.partition("\\")
    hives = {"HKEY_LOCAL_MACHINE": winreg.HKEY_LOCAL_MACHINE, "HKLM": winreg.HKEY_LOCAL_MACHINE}
    if hive_name not in hives:
        fail(f"unsupported registry hive {hive_name}")
    wow32 = build.plain(cell(rows, "Associated with a 32-bit app on 64-bit clients")).strip().startswith("Yes")
    view = winreg.KEY_WOW64_32KEY if wow32 else winreg.KEY_WOW64_64KEY
    value_cell = cell(rows, "Value name", required=False)
    value_name = code(value_cell) if value_cell else ""
    method = build.plain(cell(rows, "Detection method")).strip()
    try:
        key = winreg.OpenKey(hives[hive_name], subkey, 0, winreg.KEY_READ | view)
    except FileNotFoundError:
        return method == "Key does not exist", f"{path} not found"
    with key:
        if method == "Key exists":
            return True, f"{path} exists"
        if method == "Key does not exist":
            return False, f"{path} exists"
        try:
            actual, _ = winreg.QueryValueEx(key, value_name)
        except FileNotFoundError:
            return method == "Value does not exist", f"{path} has no {value_name!r} value"
    if method == "Value exists":
        return True, f"{path}\\{value_name} exists"
    if method == "Value does not exist":
        return False, f"{path}\\{value_name} exists"
    operator = build.plain(cell(rows, "Operator")).strip()
    expected = code(cell(rows, "Value"))
    result = compare(method, actual, operator, expected)
    return result, f"{path}\\{value_name} = {actual!r}; rule: {operator} {expected!r}"


def msi_rule(rows):
    """Intune asks Windows Installer; the product's uninstall entry holds the same code and version."""
    import winreg
    product = code(cell(rows, "MSI product code"))
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                rf"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\{product}",
                                0, winreg.KEY_READ | view) as key:
                version, _ = winreg.QueryValueEx(key, "DisplayVersion")
        except FileNotFoundError:
            continue
        check = cell(rows, "MSI product version check", required=False)
        if not check or not build.plain(check).strip().startswith("Yes"):
            return True, f"{product} installed, version {version}"
        operator = build.plain(cell(rows, "Operator")).strip()
        expected = code(cell(rows, "Value"))
        return compare("Version comparison", version, operator, expected), \
            f"{product} version {version}; rule: {operator} {expected}"
    return False, f"{product} not installed"


def detect(app):
    """(detected, explanation) for the app's detection rule."""
    script = os.path.join(build.APPS, app, "Detect.ps1")
    if os.path.isfile(script):
        rows = build.section_table(readme(app), "## Intune app settings")
        rule = build.plain(cell(rows, "Detection rules")).replace(" ", "")
        bits = 32 if '"Runscriptas32-bitprocess"=Yes' in rule else 64
        exit_code, out, _ = run_as_system("detect", f'{POWERSHELL} "{script}"', os.path.dirname(script), bits)
        return exit_code == 0 and bool(out), f"Detect.ps1 ({bits}-bit) exit code {exit_code}, stdout {out!r}"
    rows = build.section_table(readme(app), "### Detection rule")
    if not rows:
        fail(f"{app}: no Detect.ps1 and no Detection rule table in the README")
    rule_type = build.plain(cell(rows, "Rule type")).strip()
    if rule_type == "Registry":
        return registry_rule(rows)
    if rule_type == "MSI":
        return msi_rule(rows)
    fail(f'{app}: unsupported detection rule type "{rule_type}"')


def expect_detection(app, wanted, when):
    found, why = detect(app)
    print(f"  detection: {why}", flush=True)
    if found != wanted:
        fail(f"{app}: detection {'did not find' if wanted else 'still finds'} the app {when} ({why})")
    ok(f"{app}: {'detected' if wanted else 'not detected'} {when} ({why})")


# --- Packages and their fingerprint ---------------------------------------------------------

def chain_of(app):
    """The app and the apps it depends on (dependsOn), in install order: dependencies first."""
    chain, current = [app], build.load_manifest(app).get("dependsOn")
    while current:
        chain.insert(0, current)
        current = build.load_manifest(current).get("dependsOn")
    return chain


def content_dir(app):
    """Where unpack() puts the app's unpacked package."""
    return os.path.join(WORK, "content", app.replace("/", "-"))


def unpack(app):
    import intunewin
    package = build.build(app)
    content = content_dir(app)
    shutil.rmtree(content, ignore_errors=True)
    intunewin.verify(package, extract_to=content)
    return content


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(app):
    """(fingerprint, its parts): a hash of everything the test of `app` depends on, once its
    packages are unpacked. For the app and each app it depends on: the unpacked package's files,
    the README's Intune app settings and detection rule tables (as written, and as this script
    reads them) and Detect.ps1. Plus this script, intunewin.py and the CI job that runs them
    (TEST_JOB, from the workflow). Nothing else, so a change elsewhere (in build.py, say) that
    leaves the packages the same gives the same fingerprint."""
    tools = os.path.dirname(os.path.abspath(__file__))
    parts = {name: sha256_file(os.path.join(tools, name)) for name in ("test_app.py", "intunewin.py")}
    parts["test job"] = os.environ.get("TEST_JOB", "")
    for each in chain_of(app):
        tables = {heading: [[key, value, build.plain(key), build.plain(value)]
                            for key, value in build.section_table(readme(each), heading)]
                  for heading in ("## Intune app settings", "### Detection rule")}
        content = content_dir(each)
        files = sorted([os.path.relpath(os.path.join(root, name), content).replace(os.sep, "/"),
                        sha256_file(os.path.join(root, name))]
                       for root, _, names in os.walk(content) for name in names)
        script = os.path.join(build.APPS, each, "Detect.ps1")
        parts[each] = {
            "package files": sha256_json(files),
            "README tables": sha256_json(tables),
            "Detect.ps1": sha256_file(script) if os.path.isfile(script) else None,
        }
    return sha256_json(parts), parts


def write_fingerprint(app):
    """Save the fingerprint to out/_test/fingerprint.json, with this CI run's address, and in CI
    as this step's outputs: fingerprint, and key, the cache key the workflow marks a pass with."""
    value, parts = fingerprint(app)
    run = None
    if os.environ.get("GITHUB_RUN_ID"):
        run = (f'{os.environ["GITHUB_SERVER_URL"]}/{os.environ["GITHUB_REPOSITORY"]}'
               f'/actions/runs/{os.environ["GITHUB_RUN_ID"]}')
    with open(os.path.join(WORK, "fingerprint.json"), "w", encoding="utf-8") as f:
        json.dump({"app": app, "fingerprint": value, "parts": parts, "run": run}, f, indent=2)
        f.write("\n")
    print(f"\nFingerprint: {value}", flush=True)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"fingerprint={value}\n")
            f.write(f"key=test-passed-{app.replace('/', '-')}-{value[:32]}\n")


# --- Test --------------------------------------------------------------------------------------

def install(app, when=""):
    install_cmd, _, _ = settings(app)
    content = content_dir(app)
    step(f"Install {app}{when}")
    run_command(f"install {app}", install_cmd, content)
    expect_detection(app, True, "after install")
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("app", help="app name, its path under apps/ (for example BoxTools/4)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true",
                      help="only build and unpack the packages and fingerprint them (for CI)")
    mode.add_argument("--prepared", action="store_true",
                      help="test the packages an earlier --prepare unpacked (for CI)")
    args = parser.parse_args()
    app = args.app
    if os.name != "nt" and not args.prepare:
        sys.exit("test_app.py runs on Windows only; it installs software, so use a throwaway machine.")
    if app not in build.app_names():
        sys.exit(f"Unknown app '{app}'. Known apps: {', '.join(build.app_names())}")

    chain = chain_of(app)
    if args.prepared:
        missing = [each for each in chain if not os.path.isdir(content_dir(each))]
        if missing:
            sys.exit(f"Nothing unpacked for {', '.join(missing)}: run with --prepare first.")
    else:
        shutil.rmtree(WORK, ignore_errors=True)
        os.makedirs(os.path.join(WORK, "runs"))
        for each in chain:
            step(f"Build and unpack {each}")
            unpack(each)
        write_fingerprint(app)
        if args.prepare:
            return

    # Every Intune device has this folder (the agent's), and the README commands log to it.
    # msiexec can't create it: without it, /l*v fails with 1622.
    os.makedirs(INTUNE_LOGS, exist_ok=True)
    try:
        for dependency in chain[:-1]:
            install(dependency, " (dependency)")
        _, uninstall_cmd, _ = settings(app)
        step(f"Before installing {app}")
        expect_detection(app, False, "before install")
        content = install(app)
        step(f"Uninstall {app}")
        run_command(f"uninstall {app}", uninstall_cmd, content)
        expect_detection(app, False, "after uninstall")
        summary.append("- **PASS**")
    finally:
        if os.path.isdir(INTUNE_LOGS):
            shutil.copytree(INTUNE_LOGS, os.path.join(WORK, "intune-logs"), dirs_exist_ok=True)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(f"### Windows test: {app}\n" + "\n".join(summary) + "\n\n")


if __name__ == "__main__":
    main()
