"""Inspect the public Windows release as inert bytes, after verifying both digests."""

import argparse
from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256, sha512
from io import BytesIO
import json
from pathlib import Path
import re
from runpy import run_path
from struct import unpack_from
from uuid import UUID
from zipfile import ZipFile


PRIOR = run_path(str(Path(__file__).resolve().parents[1] / "stage-1.12/inspect_package.py"))
ZIP_SIZE = PRIOR["ZIP_SIZE"]
ZIP_SHA256 = PRIOR["ZIP_SHA256"]
MEMBER = PRIOR["EXE_NAME"]
MEMBER_SIZE = PRIOR["EXE_SIZE"]
MEMBER_SHA512 = PRIOR["EXE_SHA512"]
TERMS = {
    "wincred_dpapi": (
        "CredReadW", "CredWriteW", "CredDeleteW", "CredEnumerateW", "CredFree", "CryptProtectData",
        "CryptUnprotectData", "CryptProtectMemory", "CryptUnprotectMemory", "NCryptProtectSecret",
        "NCryptUnprotectSecret", "NCryptCreateProtectionDescriptor", "NCryptCloseProtectionDescriptor",
        "CRYPTPROTECT_LOCAL_MACHINE", "ADVAPI32.dll", "CRYPT32.dll", "ncrypt.dll", "keyring", "windows_native",
    ),
    "resolver": ("GetProcAddress", "LoadLibraryA", "LoadLibraryW", "LoadLibraryExW", "GetModuleHandleW",
                 "LdrGetProcedureAddress", "LdrLoadDll"),
    "acp_and_worker": (
        "session/new", "session/prompt", "process-per-session", "process_per_session", "CreateProcessW",
        "CreateProcessAsUserW", "AssignProcessToJobObject", "CreateJobObjectW", "SetInformationJobObject",
        "IsProcessInJob", "QueryInformationJobObject", "TerminateJobObject", "DuplicateHandle", "stdio",
        "worker_pool", "leader", "mcpServers",
    ),
    "refresh_and_cache": (
        "refresh_token", "access_token", "token_profile", "TokenProfile", "CachedCredential", "oauth-personal",
        "invalid_grant", "refresh_access_token", "expires_at", "credential_cache", "keyring_cache",
        "credentials.json", "oauth_creds.json", "credential_store", "migration", "fallback",
    ),
    "settings_and_files": (
        "app-data-dir", "log-file", "include-default-customizations", "disable-telemetry", "APPDATA",
        "LOCALAPPDATA", "USERPROFILE", "GEMINI_HOME", "AGY_ADC_AUTH", "settings.json", "mcp_config.json",
        "antigravity-cli-auto-updater", "CreateFileW", "ReplaceFileW", "MoveFileExW", "DeleteFileW",
        "SetFileInformationByHandle", "policy", "trust", "plugins", "hooks", "skills",
    ),
}
REF_NAMES = {"CredReadW", "CredWriteW", "CredDeleteW", "CryptProtectData", "CryptUnprotectData",
             "process-per-session", "refresh_token", "CreateJobObjectW"}
IAT_NAMES = {"GetProcAddress", "LoadLibraryW", "LoadLibraryExW", "CreateProcessW"}
# A byte-pattern hit can start inside an instruction. Disassemble independently
# from the recorded unwind entry before classifying a hit as an instruction.
RIP = re.compile(rb"[\x48-\x4f][\x8b\x8d][\x05\x0d\x15\x1d\x25\x2d\x35\x3d]....|\xff[\x15\x25]....", re.S)


@dataclass(frozen=True)
class Section:
    name: str
    rva: int
    virtual_size: int
    offset: int
    size: int


def verified_member(path):
    archive = path.read_bytes()
    if len(archive) != ZIP_SIZE or sha256(archive).hexdigest() != ZIP_SHA256:
        raise ValueError("Official ZIP size or SHA-256 differs")
    with ZipFile(BytesIO(archive)) as package:
        members = package.infolist()
        if len(members) != 1 or (members[0].filename, members[0].file_size) != (MEMBER, MEMBER_SIZE):
            raise ValueError("Unexpected Windows archive member identity or size")
        member = package.read(members[0])
    if len(member) != MEMBER_SIZE or sha512(member).hexdigest() != MEMBER_SHA512:
        raise ValueError("Windows member size or SHA-512 differs")
    return member


class Image:
    def __init__(self, data):
        self.data = data
        pe, = unpack_from("<I", data, 0x3C)
        machine, sections = unpack_from("<HH", data, pe + 4)
        size, = unpack_from("<H", data, pe + 20)
        optional = pe + 24
        if (data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0" or machine != 0x8664
                or not 0 < sections <= 96 or size < 112 or self.read("<H", optional)[0] != 0x20B):
            raise ValueError("Expected an AMD64 PE32+ image")
        self.machine_offset = pe + 4
        self.entry_rva, = self.read("<I", optional + 16)
        self.image_base, = self.read("<Q", optional + 24)
        self.coff_symbols = self.read("<II", pe + 12)
        count, = self.read("<I", optional + 108)
        if count < 14 or 112 + count * 8 > size:
            raise ValueError("Unexpected PE data directories")
        self.directories = [self.read("<II", optional + 112 + i * 8) for i in range(count)]
        self.sections = {}
        for i in range(sections):
            start = optional + size + i * 40
            name = data[start:start + 8].rstrip(b"\0").decode("ascii")
            virtual, rva, length, offset = self.read("<IIII", start + 8)
            if name in self.sections or offset + length > len(data):
                raise ValueError("Duplicate or truncated PE section")
            self.sections[name] = Section(name, rva, virtual, offset, length)

    def read(self, spec, position):
        return unpack_from(spec, self.data, position)

    def offset(self, rva, size=1):
        for section in self.sections.values():
            delta = rva - section.rva
            if 0 <= delta < section.size and delta + size <= section.size:
                return section.offset + delta
        raise ValueError(f"RVA outside file-backed sections: {rva:#x}")

    def string(self, position):
        end = self.data.find(b"\0", position, position + 513)
        if end < position:
            raise ValueError("Unterminated PE import string")
        return self.data[position:end].decode("ascii")

    def imports(self, delay):
        index, width = (13, 32) if delay else (1, 20)
        rva, size = self.directories[index]
        result = {"rva": rva, "size": size, "file_offset": None, "libraries": []}
        if (rva, size) == (0, 0):
            return result
        offset = self.offset(rva, size)
        result["file_offset"] = offset
        for descriptor in range(offset, offset + size - width + 1, width):
            words = self.read("<8I" if delay else "<5I", descriptor)
            if not any(words):
                return result
            if delay:
                attributes, name, _, iat, lookup, _, _, _ = words
                if attributes != 1:
                    raise ValueError("Unsupported delay descriptor format")
            else:
                lookup, _, _, name, iat = words
            symbols = self.import_symbols(lookup or iat, iat)
            result["libraries"].append({"name": self.string(self.offset(name)),
                                        "descriptor_file_offset": descriptor, "symbols": symbols})
        raise ValueError("Unterminated PE import directory")

    def import_symbols(self, lookup, iat):
        symbols = []
        for i in range(65536):
            offset = self.offset(lookup + i * 8, 8)
            raw, = self.read("<Q", offset)
            if not raw:
                return symbols
            row = {"lookup_file_offset": offset, "iat_rva": iat + i * 8}
            if raw & (1 << 63):
                row["ordinal"] = raw & 0xFFFF
            else:
                name = self.offset(raw, 3) + 2
                row.update(name=self.string(name), name_file_offset=name)
            symbols.append(row)
        raise ValueError("Unterminated PE import lookup")

    def debug(self):
        rva, size = self.directories[6]
        if (rva, size) == (0, 0):
            return []
        offset = self.offset(rva, size)
        if size % 28:
            raise ValueError("Truncated debug directory")
        entries = []
        for start in range(offset, offset + size, 28):
            _, _, _, _, kind, length, payload_rva, payload = self.read("<IIHHIIII", start)
            if payload + length > len(self.data):
                raise ValueError("Truncated debug payload")
            row = {"kind": kind, "directory_file_offset": start, "payload_rva": payload_rva,
                   "payload_file_offset": payload, "payload_size": length}
            if kind == 2 and length >= 25 and self.data[payload:payload + 4] == b"RSDS":
                last = self.data.index(b"\0", payload + 24, payload + length)
                name = re.split(rb"[/\\]", self.data[payload + 24:last])[-1].decode("ascii")
                row["codeview"] = {"signature": "RSDS", "pdb_basename": name,
                                   "guid": str(UUID(bytes_le=self.data[payload + 4:payload + 20])),
                                   "age": self.read("<I", payload + 20)[0]}
            entries.append(row)
        return entries

    def occurrences(self, term):
        rows = []
        for encoding in ("ascii", "utf-16le"):
            needle = term.encode(encoding)
            for section in self.sections.values():
                start, end = section.offset, section.offset + section.size
                position = self.data.find(needle, start, end)
                if position >= 0:
                    rows.append({"encoding": encoding, "section": section.name, "first_file_offset": position,
                                 "first_rva": section.rva + position - start,
                                 "count": self.data.count(needle, start, end)})
        return rows

    def references(self, literals, normal):
        targets = {}
        for group in literals.values():
            for term in REF_NAMES & group.keys():
                for row in group[term]:
                    if row["section"] == ".rdata" and row["encoding"] == "ascii":
                        targets.setdefault(row["first_rva"], []).append(term)
        for library in normal["libraries"]:
            for symbol in library["symbols"]:
                if symbol.get("name") in IAT_NAMES:
                    targets.setdefault(symbol["iat_rva"], []).append(symbol["name"] + " IAT")
        rva, size = self.directories[3]
        offset = self.offset(rva, size)
        unwind = [self.read("<III", pos) for pos in range(offset, offset + size, 12)]
        begins = [start for start, _, _ in unwind]
        if size % 12 or begins != sorted(begins):
            raise ValueError("Invalid exception function entries")
        text = self.sections[".text"]
        results = []
        for match in RIP.finditer(self.data, text.offset, text.offset + text.size):
            source = match.start() - text.offset + text.rva
            dest = source + len(match[0]) + unpack_from("<i", match[0], len(match[0]) - 4)[0]
            if dest in targets:
                index = bisect_right(begins, source) - 1
                region = list(unwind[index]) if index >= 0 and source < unwind[index][1] else None
                results.append({"names": sorted(targets[dest]), "offset": match.start(), "rva": source,
                                "target_rva": dest, "pattern": match[0].hex(), "exception_function": region})
        return results


def go_metadata(image, sites):
    """Decode the observed Go metadata layout and verify reviewed call bytes."""
    data = image.data
    rd = image.sections[".rdata"]
    ds = image.sections[".data"]
    pc = data.index(b"\xf1\xff\xff\xff\0\0\x01\x08", rd.offset, rd.offset + rd.size)
    n, nfiles, header_text, names, cut, filetab, pctab, pcln = image.read("<8Q", pc + 8)
    if not (0 < n < 1_000_000 and names < cut < filetab < pctab < pcln < rd.offset + rd.size - pc):
        raise ValueError("Invalid Go function table header")
    pc_rva = rd.rva + pc - rd.offset
    pointer = (image.image_base + pc_rva).to_bytes(8, "little")
    module = data.index(pointer, ds.offset, ds.offset + ds.size)
    if data.find(pointer, module + 1, ds.offset + ds.size) >= 0:
        raise ValueError("Ambiguous Go module data")
    text, etext = image.read("<QQ", module + 176)
    if text != image.image_base + image.sections[".text"].rva or etext <= text:
        raise ValueError("Unexpected Go text range")
    info = data.index(b"\xff Go buildinf:", ds.offset, ds.offset + ds.size)
    if data[info + 14:info + 16] != b"\x08\x02":
        raise ValueError("Unsupported Go build info encoding")

    def read_blob(position):
        length = 0
        for shift in range(0, 35, 7):
            digit = data[position]
            position += 1
            length |= (digit & 127) << shift
            if digit < 128:
                if position + length > ds.offset + ds.size:
                    raise ValueError("Truncated Go build info")
                return position + length, data[position:position + length]
        raise ValueError("Invalid Go build info length")

    position, compiler = read_blob(info + 32)
    _, module_record = read_blob(position)
    entries = [image.read("<II", pc + pcln + 8 * index) for index in range(n)]
    starts = [entry for entry, _ in entries]
    if starts != sorted(starts):
        raise ValueError("Unsorted Go functions")

    def function(index):
        entry, function_offset = entries[index]
        name_offset, = image.read("<i", pc + pcln + function_offset + 4)
        name_file = pc + names + name_offset
        if not pc + names <= name_file < pc + cut:
            raise ValueError("Out-of-bounds Go function name")
        end = data.index(b"\0", name_file, pc + cut)
        return {"name": data[name_file:end].decode("utf-8"), "entry_rva": text - image.image_base + entry,
                "name_file_offset": name_file, "table_index": index}

    edges = []
    for site_rva in sites:
        offset = image.offset(site_rva, 5)
        if data[offset] != 0xE8:
            raise ValueError("Reviewed site is not a direct relative call")
        target = site_rva + 5 + image.read("<i", offset + 1)[0]
        relative = site_rva + image.image_base - text
        target_relative = target + image.image_base - text
        owner = bisect_right(starts, relative) - 1
        called = bisect_right(starts, target_relative) - 1
        if owner < 0 or called < 0 or starts[called] != target_relative:
            raise ValueError("Reviewed call falls outside mapped function entries")
        edges.append({"call_rva": site_rva, "file_offset": offset, "bytes": data[offset:offset + 5].hex(),
                      "source": function(owner), "target": function(called)})
    return {"pclntab_file_offset": pc, "pclntab_rva": pc_rva, "functions": n, "files": nfiles,
            "header_text_start": header_text, "moduledata_file_offset": module,
            "text_start_rva": text - image.image_base, "text_end_rva": etext - image.image_base,
            "buildinfo_file_offset": info, "compiler": compiler.decode("ascii"),
            "module_record_length": len(module_record), "direct_calls": edges}


# DUMPBIN disassembled each site from its named Go function entry.
# Values are RVAs relative to the preferred image base, in review order.
REVIEWED_CALLS = (
    0x3E3726B, 0x3E39296, 0x3E39375, 0x3E3A207, 0x3E3A24D, 0x3E3A270, 0x3E3A290,
    0x3E0BCF0, 0x3E11118, 0x3E0F038, 0x3DFEC05, 0x2D9D0EA, 0x2D98B43, 0x2D9859A,
    0x2DA4ECF, 0x2D5D16B, 0x2508EED, 0x2508F0D, 0x25090A6, 0x2509120, 0x250BE09, 0x250BEE7,
    0xD3DF8C, 0xD3DA00, 0xD3D403, 0xD3E176, 0xD3E290, 0x25C8434,
    0x25C6760, 0x25CC333, 0x25B1C6D,
)


def inspect_archive(path):
    image = Image(verified_member(path))
    normal = image.imports(delay=False)
    literals = {group: {term: image.occurrences(term) for term in names} for group, names in TERMS.items()}
    return {"image_base": image.image_base, "entry_rva": image.entry_rva,
            "machine": "0x8664", "machine_file_offset": image.machine_offset,
            "coff_symbol_table": image.coff_symbols[0], "coff_symbol_count": image.coff_symbols[1],
            "sections": [vars(section) for section in image.sections.values()],
            "normal_imports": normal, "delay_imports": image.imports(delay=True), "debug": image.debug(),
            "literals": literals, "rip_relative_byte_candidates": image.references(literals, normal),
            "go_metadata": go_metadata(image, REVIEWED_CALLS)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Exact official ZIP in a disposable research directory")
    args = parser.parse_args()
    print(json.dumps(inspect_archive(args.archive), indent=2))


if __name__ == "__main__":
    main()
