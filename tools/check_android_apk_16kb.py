#!/usr/bin/env python3
"""Fail-closed check for Android APK native-library 16 KiB compatibility."""

from __future__ import annotations

import argparse
import struct
import sys
import zipfile
from pathlib import Path

PAGE_SIZE = 16 * 1024
ELF_MAGIC = b"\\x7fELF"
PT_LOAD = 1


def is_native_library(name: str) -> bool:
    return name.endswith(".so") and (
        name.startswith("lib/") or name.startswith("assets/chaquopy/bootstrap-native/")
    )


def is_64_bit_native_library(name: str) -> bool:
    return (
        name.startswith("lib/arm64-v8a/")
        or name.startswith("lib/x86_64/")
        or name.startswith("assets/chaquopy/bootstrap-native/arm64-v8a/")
        or name.startswith("assets/chaquopy/bootstrap-native/x86_64/")
    )


def zip_payload_offset(apk_path: Path, info: zipfile.ZipInfo) -> int:
    with apk_path.open("rb") as stream:
        stream.seek(info.header_offset)
        header = stream.read(30)
    if len(header) != 30:
        raise ValueError(f"{info.filename}: truncated local ZIP header")
    fields = struct.unpack("<IHHHHHIIIHH", header)
    signature, name_length, extra_length = fields[0], fields[-2], fields[-1]
    if signature != 0x04034B50:
        raise ValueError(f"{info.filename}: invalid local ZIP header signature")
    return info.header_offset + 30 + name_length + extra_length


def elf64_load_alignments(data: bytes, name: str) -> list[int]:
    if len(data) < 64 or data[:4] != ELF_MAGIC:
        raise ValueError(f"{name}: not a valid ELF shared object")
    if data[4] != 2:
        raise ValueError(f"{name}: expected ELF64 for a 64-bit ABI")
    if data[5] == 1:
        endian = "<"
    elif data[5] == 2:
        endian = ">"
    else:
        raise ValueError(f"{name}: invalid ELF byte order")

    phoff = struct.unpack_from(endian + "Q", data, 32)[0]
    phentsize = struct.unpack_from(endian + "H", data, 54)[0]
    phnum = struct.unpack_from(endian + "H", data, 56)[0]
    expected_phentsize = struct.calcsize(endian + "IIQQQQQQ")
    if phentsize < expected_phentsize or phnum == 0:
        raise ValueError(f"{name}: invalid or missing ELF program headers")
    if phoff + phentsize * phnum > len(data):
        raise ValueError(f"{name}: ELF program headers extend beyond the file")

    alignments: list[int] = []
    for index in range(phnum):
        offset = phoff + index * phentsize
        p_type, _flags, p_offset, p_vaddr, _p_paddr, _filesz, _memsz, p_align = (
            struct.unpack_from(endian + "IIQQQQQQ", data, offset)
        )
        if p_type != PT_LOAD:
            continue
        if p_align < PAGE_SIZE or p_align & (p_align - 1):
            raise ValueError(
                f"{name}: PT_LOAD[{index}] alignment {p_align:#x} is below 16 KiB"
            )
        if p_offset % p_align != p_vaddr % p_align:
            raise ValueError(
                f"{name}: PT_LOAD[{index}] file/virtual offsets are incongruent"
            )
        alignments.append(p_align)

    if not alignments:
        raise ValueError(f"{name}: no PT_LOAD segments found")
    return alignments


def verify_apk(apk_path: Path) -> tuple[int, int]:
    if not apk_path.is_file():
        raise FileNotFoundError(apk_path)

    native_count = 0
    native_64_count = 0
    failures: list[str] = []

    with zipfile.ZipFile(apk_path) as archive:
        for info in archive.infolist():
            if info.is_dir() or not is_native_library(info.filename):
                continue
            native_count += 1
            try:
                if info.compress_type != zipfile.ZIP_STORED:
                    raise ValueError("native library is compressed instead of stored")
                payload_offset = zip_payload_offset(apk_path, info)
                if payload_offset % PAGE_SIZE:
                    raise ValueError(
                        f"ZIP payload offset {payload_offset:#x} is not 16 KiB aligned"
                    )
                if is_64_bit_native_library(info.filename):
                    elf64_load_alignments(archive.read(info), info.filename)
                    native_64_count += 1
            except (OSError, ValueError, struct.error, zipfile.BadZipFile) as exc:
                failures.append(f"{info.filename}: {exc}")

    if native_count == 0:
        failures.append("APK contains no packaged native .so libraries")
    if native_64_count == 0:
        failures.append("APK contains no 64-bit native .so libraries")
    if failures:
        raise ValueError("\\n".join(failures))
    return native_count, native_64_count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path, help="APK file to validate")
    args = parser.parse_args()
    try:
        native_count, native_64_count = verify_apk(args.apk)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    print(
        f"PASS: {native_count} native libraries are stored at 16 KiB-aligned ZIP offsets; "
        f"all {native_64_count} 64-bit libraries have 16 KiB-compatible PT_LOAD segments."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
