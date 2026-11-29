"""Observe fixed PE markers after validating the public release ZIP and its only member."""

from hashlib import sha256, sha512
import struct
from zipfile import ZipFile


ZIP_NAME = "agy_cli_windows_x64.zip"
ZIP_SIZE = 85458447
ZIP_SHA256 = "3f705965ba256add649a68be8834f73185034bdf206a457255b8a3d3c0497cac"
EXE_NAME = "antigravity.exe"
EXE_SIZE = 245461240
EXE_SHA512 = "53605db7013dfed51e8c416d51e0c17a3b5ad0750c13da5669954ba4a281318746be0cf8cde2b256cfdb4bfbdade4badad1a0503931f8458416184549afa06b6"
MARKERS = {
    "binary_wincred": (
        "CredReadW", "CredWriteW", "CredDeleteW", "CredEnumerateW", "CredFree",
        "CryptProtectData", "CryptUnprotectData",
    ),
    "binary_cli": ("app-data-dir", "log-file", "process-per-session", "include-default-customizations"),
    "binary_paths": ("mcp_config.json", "settings.json", "antigravity-cli-auto-updater"),
    "binary_auth_inputs": ("AGY_ADC_AUTH", "GEMINI_API_KEY", "refresh_token"),
}


def verify_member(member_bytes):
    if sha512(member_bytes).hexdigest() != EXE_SHA512:
        raise ValueError("Windows executable SHA-512 differs from the archived manifest")
    if len(member_bytes) != EXE_SIZE:
        raise ValueError("Unexpected Windows executable size")


def observe_pe(data):
    pe, = struct.unpack_from("<I", data, 0x3C)
    machine, count = struct.unpack_from("<HH", data, pe + 4)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    optional = pe + 24
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0" or machine != 0x8664:
        raise ValueError("Expected an AMD64 PE executable")
    if struct.unpack_from("<H", data, optional)[0] != 0x20B or count > 96:
        raise ValueError("Unexpected PE optional header or section count")
    sections = {}
    for i in range(count):
        header = optional + optional_size + 40 * i
        name = data[header:header + 8].rstrip(b"\0").decode("ascii")
        rva, size, offset = struct.unpack_from("<III", data, header + 12)
        sections[name] = (rva, size, offset)

    def file_offset(rva):
        for base, size, offset in sections.values():
            if base <= rva < base + size:
                return offset + rva - base
        raise ValueError("PE address has no file-backed section")

    def c_string(offset):
        return data[offset:data.index(0, offset)].decode("ascii")

    # Inspect the normal import directory only. Dynamically resolved names and
    # delay imports are outside this measurement.
    imports = set()
    import_rva, import_size = struct.unpack_from("<II", data, optional + 120)
    for position in range(file_offset(import_rva), file_offset(import_rva) + import_size, 20):
        lookup, _, _, name, thunk = struct.unpack_from("<IIIII", data, position)
        if not name:
            break
        library = c_string(file_offset(name))
        entry = file_offset(lookup or thunk)
        while word := struct.unpack_from("<Q", data, entry)[0]:
            if not word & (1 << 63):
                imports.add((library, c_string(file_offset(word) + 2)))
            entry += 8
    _, size, start = sections[".rdata"]
    observations = {}
    for group, terms in MARKERS.items():
        observations[group] = []
        for term in terms:
            encoded = term.encode("ascii")
            offset = data.find(encoded, start, start + size)
            if offset < 0:
                raise ValueError(f"Expected marker absent: {term}")
            observations[group].append({
                "literal": term,
                "first_file_offset": offset,
                "count_in_rdata": data.count(encoded, start, start + size),
            })
    cred_literals = set(MARKERS["binary_wincred"])
    return {
        "machine": hex(machine),
        "machine_file_offset": pe + 4,
        "marker_section": ".rdata",
        "markers": observations,
        "named_normal_credential_imports": sorted(
            f"{lib}!{name}" for lib, name in imports if name in cred_literals
        ),
    }


def inspect_archive(path):
    # Keep the validated container bytes in memory. Never extract to a path
    # or execute either the member or anything else from the release.
    archive = path.read_bytes()
    if len(archive) != ZIP_SIZE or sha256(archive).hexdigest() != ZIP_SHA256:
        raise ValueError("Windows ZIP size or SHA-256 differs from official release metadata")
    from io import BytesIO

    with ZipFile(BytesIO(archive)) as package:
        if package.namelist() != [EXE_NAME] or package.getinfo(EXE_NAME).file_size != EXE_SIZE:
            raise ValueError("Unexpected Windows ZIP members")
        member = package.read(EXE_NAME)
    verify_member(member)
    return observe_pe(member)
