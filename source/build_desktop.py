"""Build the Windows GUI executable from pinned inputs using Zig 0.13.0."""
import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

from build_windows import build_windows


def check_input(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch: {path.name}")


def desktop_files(sdk_path, zig):
    check_input(sdk_path, "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(sdk_path) as sdk:
        root = Path(tmp)
        (root / "WebView2.h").write_bytes(sdk.read("build/native/include/WebView2.h"))
        # MinGW ships eventtoken.h in lower case on case-sensitive build hosts.
        if not (root / "webview2.h").exists():
            (root / "EventToken.h").write_text('#include <eventtoken.h>\n', encoding="ascii")
        imports = root / "WebView2Loader.dll.lib"
        imports.write_bytes(sdk.read("build/native/x64/WebView2Loader.dll.lib"))
        dll = root / "WorkshopWindow.dll"
        subprocess.run([
            zig, "cc", "-target", "x86_64-windows-gnu", "-shared", "-Os", "-s",
            "-fno-exceptions", "-fno-rtti", "-fms-extensions", "-isystem", str(root),
            str(Path(__file__).with_name("desktop.cpp")), str(imports),
            "-luser32", "-lole32", "-lshell32", "-luuid", "-o", str(dll),
        ], check=True)
        # Normalize only our own unsigned DLL's COFF timestamp for reproducible builds.
        window = bytearray(dll.read_bytes())
        pe = struct.unpack_from("<I", window, 60)[0]
        if window[pe:pe+4] != b"PE\0\0":
            raise ValueError("Expected a Windows DLL")
        struct.pack_into("<I", window, pe + 8, 0)
        return [
            (dll.name, b"b", bytes(window)),
            ("WebView2Loader.dll", b"b", sdk.read("build/native/x64/WebView2Loader.dll")),
            ("WebView2-LICENSE.txt", b"x", sdk.read("LICENSE.txt")),
            ("WebView2-NOTICE.txt", b"x", sdk.read("NOTICE.txt")),
        ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("embed_zip", type=Path)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("sdk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--zig", default="zig")
    args = parser.parse_args()
    check_input(args.embed_zip, "7d2650fd9d1b9d002d4a315d5f354247fd6a44f30517c7ef577b08f57a0fb6d9")
    check_input(args.wheel, "e10e0e67288d6dcb5898a917dd1d4272aa0ff33f197ad49a0e39618009d63ed9")
    build_windows(args.embed_zip, args.wheel, args.output, desktop=desktop_files(args.sdk, args.zig))
