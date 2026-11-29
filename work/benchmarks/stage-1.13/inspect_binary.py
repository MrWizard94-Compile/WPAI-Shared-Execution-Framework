"""Measure a checksum-verified PE as bytes, without loading or executing it."""

from hashlib import sha256
import struct


VERSION = "1.0.92"
BUILD = "b06756fd6256"
FILE_SHA256 = "060e51f93743b540e59c5cf9c81c0ce7b48b61c263f09235d981a6ababb1c9d7"
FILE_BYTES = 187417232
BUILD_LABEL = f"{VERSION} ({BUILD})"
DIRECTORIES = {"normal": 1, "delay": 13}
CREDENTIAL_NAMES = (
    "CredReadA", "CredReadW", "CredWriteA", "CredWriteW", "CredDeleteA", "CredDeleteW",
    "CredEnumerateA", "CredEnumerateW", "CredFree", "CryptProtectData", "CryptUnprotectData",
    "NCryptProtectSecret", "NCryptUnprotectSecret",
)
PROCESS_NAMES = (
    "CreateProcessW", "CreateProcessAsUserW", "CreateJobObjectW", "AssignProcessToJobObject",
    "SetInformationJobObject", "TerminateJobObject", "GetProcAddress", "OpenProcessToken",
    "OpenThreadToken", "GetTokenInformation",
)
MARKERS = {
    "binary_credentials": CREDENTIAL_NAMES,
    "binary_auth": ("auth.json", "refresh_token", "access_token", "device_code",
                    "XAI_API_KEY", "auth_provider_command", "ephemeral"),
    "binary_state": (
        "GROK_HOME", "GROK_CONFIG", "GROK_CONFIG_PATH", "config.toml", "requirements.toml",
        "trusted_folders.toml", "mcp_credentials.json", "session_history", "sessions", "memory",
        "context", "cache", "sqlite", "logs", "GROK_DISABLE_AUTOUPDATER", "no-auto-update",
    ),
    "binary_workers": (
        *PROCESS_NAMES, "CREATE_BREAKAWAY_FROM_JOB", "--leader", "worker", "shared_mcp",
        "stream-json", "compatibility", "hooks.json", "marketplace", "scheduled_task",
        "subagent", "workflows", "monitors",
    ),
}


def verify_bytes(data):
    if sha256(data).hexdigest() != FILE_SHA256:
        raise ValueError("Windows executable SHA-256 differs from the archived release")
    if len(data) != FILE_BYTES:
        raise ValueError("Unexpected Windows executable size")


def locate_build_label(data, start, stop):
    offset = data.find(BUILD_LABEL.encode("ascii"), start, stop)
    if offset < 0:
        raise ValueError("Pinned build marker and version label absent")
    return offset


def section_table(data, header, count):
    sections = {}
    for index in range(count):
        position = header + index * 40
        name = data[position:position + 8].rstrip(b"\0").decode("ascii")
        rva, size, offset = struct.unpack_from("<III", data, position + 12)
        if offset + size > len(data) or name in sections:
            raise ValueError("Invalid PE section")
        sections[name] = {"rva": rva, "file_offset": offset, "file_size": size}
    return sections


def import_directory(data, optional, file_offset, directory):
    rva, size = struct.unpack_from("<II", data, optional + 112 + 8 * DIRECTORIES[directory])
    if not rva or not size:
        return {"file_offset": None, "file_size": 0, "libraries": []}

    def c_string(offset):
        return data[offset:data.index(0, offset)].decode("ascii")

    start = file_offset(rva)
    width = 20 if directory == "normal" else 32
    libraries = []
    for position in range(start, start + size - width + 1, width):
        if data[position:position + width] == bytes(width):
            break
        if directory == "normal":
            lookup, _, _, name, table = struct.unpack_from("<5I", data, position)
        else:
            attributes, name, _, table, lookup, _, _, _ = struct.unpack_from("<8I", data, position)
            if attributes != 1:
                raise ValueError("Expected RVA-based delay imports in the pinned executable")

        library = c_string(file_offset(name))
        entry = file_offset(lookup or table)
        count = 0
        selected = []
        while word := struct.unpack_from("<Q", data, entry)[0]:
            count += 1
            entry += 8
            if not word & (1 << 63):  # Names are separate from ordinal imports.
                offset = file_offset(word) + 2
                name_text = c_string(offset)
                if name_text in CREDENTIAL_NAMES or name_text in PROCESS_NAMES:
                    selected.append({"name": name_text, "file_offset": offset})
        libraries.append({
            "name": library, "descriptor_file_offset": position,
            "thunk_count": count, "selected_named_imports": selected,
        })
    return {"file_offset": start, "file_size": size, "libraries": libraries}


def observe_pe(data):
    pe, = struct.unpack_from("<I", data, 0x3C)
    machine, count = struct.unpack_from("<HH", data, pe + 4)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    optional = pe + 24
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0" or machine != 0x8664:
        raise ValueError("Expected the pinned AMD64 PE executable")
    if struct.unpack_from("<H", data, optional)[0] != 0x20B or not 0 < count <= 96:
        raise ValueError("Unexpected PE optional header or section count")
    sections = section_table(data, optional + optional_size, count)

    def file_offset(rva):
        for section in sections.values():
            delta = rva - section["rva"]
            if 0 <= delta < section["file_size"]:
                return section["file_offset"] + delta
        raise ValueError("PE address has no file-backed section")

    rdata = sections[".rdata"]
    start = rdata["file_offset"]
    stop = start + rdata["file_size"]
    build_offset = locate_build_label(data, start, stop)
    markers = {}
    for group, terms in MARKERS.items():
        markers[group] = []
        for term in terms:
            encodings = ("ascii", "utf-16-le") if group == "binary_credentials" else ("ascii",)
            for encoding in encodings:
                needle = term.encode(encoding)
                offset = data.find(needle, start, stop)
                markers[group].append({
                    "literal": term, "encoding": encoding,
                    "first_file_offset": offset if offset >= 0 else None,
                    "count_in_rdata": data.count(needle, start, stop),
                })
    return {
        "machine": hex(machine),
        "coff_machine_file_offset": pe + 4,
        "sections": sections,
        "build_label": {"text": BUILD_LABEL, "section": ".rdata", "file_offset": build_offset},
        "literal_section": ".rdata",
        "markers": markers,
        "import_directories": {
            name: import_directory(data, optional, file_offset, name) for name in DIRECTORIES
        },
    }


def inspect_file(path):
    data = path.read_bytes()
    verify_bytes(data)
    return observe_pe(data)
