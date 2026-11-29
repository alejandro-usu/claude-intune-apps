#!/usr/bin/env python3
"""Read an MSI's product details: what Microsoft's Win32 Content Prep Tool records about an MSI
setup file (the MsiInfo element of Detection.xml), and what an app's README needs from it.

intunewin.py uses this for packages whose setup file is an MSI; inspect_installer.py uses it to
suggest an MSI app's commands and detection rule.

Pure Python, so it runs on any OS. An MSI is an OLE compound file (read here with olefile). Its
tables are streams stored column by column, with every string kept once in a shared string pool;
the layout is as in Wine's dlls/msi (string.c, table.c).

How Microsoft's tool fills in MsiInfo isn't documented. The product code, version, package code,
upgrade code and publisher are read directly. The rest are worked out the way their names
suggest: the execution context and machine/user install from ALLUSERS and MSIINSTALLPERUSER,
the reboot flag from REBOOT=Force or a ForceReboot action, services and ODBC data sources from
whether those tables have rows, system registry keys from Registry rows outside HKEY_CURRENT_USER,
and system folders from Directory entries such as SystemFolder and WindowsFolder.

Needs olefile (pip install olefile).

Usage:
    python3 tools/msi.py <file.msi>       print the product details and the MsiInfo element
"""
import codecs
import sys

import olefile

TABLE_PREFIX = "䡀"
STREAM_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz._"
COLUMN_VALID, COLUMN_STRING, COLUMN_NULLABLE = 0x0100, 0x0800, 0x1000
SYSTEM_FOLDERS = {"SystemFolder", "System16Folder", "System64Folder", "WindowsFolder", "WindowsVolume"}
PLATFORMS = {"Intel": "x86", "x64": "x64", "Intel64": "Itanium", "Arm64": "ARM64", "Arm": "ARM"}


def decode_stream_name(name):
    """MSI packs stream names two characters to a code point (U+3800-U+47FF); unpack them."""
    out = []
    for ch in name:
        code = ord(ch)
        if 0x3800 <= code < 0x4800:
            code -= 0x3800
            out += [STREAM_CHARS[code & 0x3F], STREAM_CHARS[(code >> 6) & 0x3F]]
        elif 0x4800 <= code < 0x4840:
            out.append(STREAM_CHARS[code - 0x4800])
        else:
            out.append(ch)
    return "".join(out)


def codec_for(codepage):
    if codepage in (0, 65001):
        return "cp1252" if codepage == 0 else "utf-8"
    try:
        return codecs.lookup(f"cp{codepage}").name
    except LookupError:
        return "cp1252"


class MsiDatabase:
    """An MSI's tables and summary information. Use as a context manager."""

    def __init__(self, path):
        if not olefile.isOleFile(path):
            raise ValueError(f"{path} is not an MSI file")
        self.ole = olefile.OleFileIO(path)
        self.streams = {decode_stream_name(p[0]): p for p in self.ole.listdir(streams=True, storages=False)
                        if len(p) == 1}
        if TABLE_PREFIX + "_StringPool" not in self.streams:
            self.ole.close()
            raise ValueError(f"{path} is not an MSI database (it has no string pool)")
        self._read_strings()
        self._schema = self._read_schema()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ole.close()

    def _stream(self, name):
        path = self.streams.get(name)
        return self.ole.openstream(path).read() if path else b""

    def _read_strings(self):
        pool = self._stream(TABLE_PREFIX + "_StringPool")
        data = self._stream(TABLE_PREFIX + "_StringData")
        words = [int.from_bytes(pool[i:i + 2], "little") for i in range(0, len(pool) - 1, 2)]
        if len(words) < 2:
            words = [0, 0]
        # The first entry is the code page; its top bit means string references take 3 bytes.
        encoding = codec_for(words[0] | ((words[1] & 0x7FFF) << 16))
        self.ref_size = 3 if words[1] & 0x8000 else 2
        self.strings = [""]  # string id 0 is the empty string
        offset, i = 0, 1
        while i < len(words) // 2:
            length, refs = words[2 * i], words[2 * i + 1]
            if length == 0 and refs == 0:  # an unused id
                self.strings.append("")
                i += 1
                continue
            if length == 0 and 2 * i + 3 < len(words):  # over 64 KB: the next entry holds the length
                length = words[2 * i + 2] | (words[2 * i + 3] << 16)
                i += 2
            else:
                i += 1
            self.strings.append(data[offset:offset + length].decode(encoding, "replace"))
            offset += length

    def _columns(self, raw, kinds):
        """Decode a table stream. kinds: one per column, "s" string, "i2"/"i4" integer, "b" binary.
        Returns one list of values per column (tables are stored column by column)."""
        sizes = [self.ref_size if k == "s" else 4 if k == "i4" else 2 for k in kinds]
        rows = len(raw) // sum(sizes) if sizes else 0
        columns, base = [], 0
        for kind, size in zip(kinds, sizes):
            values = []
            for row in range(rows):
                value = int.from_bytes(raw[base + row * size: base + (row + 1) * size], "little")
                if kind == "s":
                    values.append(self.strings[value] if value < len(self.strings) else "")
                elif kind == "b":
                    values.append(None)  # binary data lives in its own stream; not needed here
                else:  # integers are stored offset by half their range; 0 means null
                    values.append(None if value == 0 else value - (0x8000 if size == 2 else 0x80000000))
            columns.append(values)
            base += rows * size
        return columns

    def _read_schema(self):
        """{table: [(column name, kind), ...]} from the _Columns table."""
        tables, number, names, types = self._columns(self._stream(TABLE_PREFIX + "_Columns"), ["s", "i2", "s", "i2"])
        schema = {}
        for table, num, name, bits in sorted(zip(tables, number, names, types), key=lambda c: (c[0], c[1] or 0)):
            bits = bits or 0
            if (bits & ~COLUMN_NULLABLE) == (COLUMN_STRING | COLUMN_VALID):
                kind = "b"
            elif bits & COLUMN_STRING:
                kind = "s"
            else:
                kind = "i2" if (bits & 0xFF) <= 2 else "i4"
            schema.setdefault(table, []).append((name, kind))
        return schema

    def rows(self, table):
        """The table's rows as dicts; [] if the MSI doesn't have the table or it's empty."""
        columns = self._schema.get(table)
        if not columns:
            return []
        values = self._columns(self._stream(TABLE_PREFIX + table), [kind for _, kind in columns])
        return [dict(zip([name for name, _ in columns], row)) for row in zip(*values)]

    def summary(self):
        """The summary information stream: package code, platform, and word count flags."""
        meta = self.ole.get_metadata()

        def text(value):
            if isinstance(value, bytes):
                return value.decode(codec_for(meta.codepage or 0), "replace").strip("\0")
            return value or ""

        platform = text(meta.template).split(";")[0]
        return {"package_code": text(meta.revision_number), "platform": PLATFORMS.get(platform, platform),
                "word_count": meta.num_words}


def product_details(path):
    """The MSI's product details, as a dict. Raises ValueError if it isn't a readable MSI."""
    try:
        with MsiDatabase(path) as db:
            props = {row["Property"]: row["Value"] for row in db.rows("Property")}
            summary = db.summary()
            actions = {row.get("Action") for row in db.rows("InstallExecuteSequence")}
            roots = {row.get("Root") for row in db.rows("Registry")}
            directories = {row.get("Directory") for row in db.rows("Directory")}
            services = bool(db.rows("ServiceInstall"))
            odbc = bool(db.rows("ODBCDataSource"))
    except (OSError, TypeError, IndexError) as e:  # olefile's errors are OSErrors
        raise ValueError(f"{path}: can't read it as an MSI ({e})") from e
    if not props.get("ProductCode"):
        raise ValueError(f"{path} has no ProductCode, so it isn't an installable MSI")

    all_users = props.get("ALLUSERS", "")
    if all_users == "1":
        context, machine = "System", True
    elif all_users == "2":  # either, by default per machine unless MSIINSTALLPERUSER=1
        context, machine = "Any", props.get("MSIINSTALLPERUSER") != "1"
    else:
        context, machine = "User", False
    return {
        "product_name": props.get("ProductName", ""),
        "product_code": props["ProductCode"],
        "product_version": props.get("ProductVersion", ""),
        "package_code": summary["package_code"],
        "upgrade_code": props.get("UpgradeCode", ""),
        "publisher": props.get("Manufacturer", ""),
        "platform": summary["platform"],
        "all_users": all_users,
        "execution_context": context,
        "machine_install": machine,
        "requires_reboot": props.get("REBOOT", "").upper().startswith("F") or "ForceReboot" in actions,
        "includes_services": services,
        "includes_odbc": odbc,
        # Registry roots: -1 follows ALLUSERS, 0 HKCR, 1 HKCU, 2 HKLM, 3 HKU.
        "system_registry_keys": bool(roots & {0, 2, 3}) or (machine and -1 in roots),
        "system_folders": bool(directories & SYSTEM_FOLDERS),
    }


def msi_info(details):
    """The MsiInfo element's fields, in the order Microsoft's tool writes them, as (tag, text)."""
    def flag(value):
        return "true" if value else "false"
    return [
        ("MsiProductCode", details["product_code"]),
        ("MsiProductVersion", details["product_version"]),
        ("MsiPackageCode", details["package_code"]),
        ("MsiUpgradeCode", details["upgrade_code"]),
        ("MsiExecutionContext", details["execution_context"]),
        ("MsiRequiresLogon", "false"),
        ("MsiRequiresReboot", flag(details["requires_reboot"])),
        ("MsiIsMachineInstall", flag(details["machine_install"])),
        ("MsiIsUserInstall", flag(not details["machine_install"])),
        ("MsiIncludesServices", flag(details["includes_services"])),
        ("MsiIncludesODBCDataSource", flag(details["includes_odbc"])),
        ("MsiContainsSystemRegistryKeys", flag(details["system_registry_keys"])),
        ("MsiContainsSystemFolders", flag(details["system_folders"])),
        ("MsiPublisher", details["publisher"]),
    ]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        details = product_details(sys.argv[1])
    except ValueError as e:
        sys.exit(str(e))
    for key in ("product_name", "product_code", "product_version", "publisher", "platform", "all_users"):
        print(f"{key.replace('_', ' ').capitalize():16} {details[key]}")
    print("MsiInfo:")
    for tag, value in msi_info(details):
        print(f"  <{tag}>{value}</{tag}>")


if __name__ == "__main__":
    main()
