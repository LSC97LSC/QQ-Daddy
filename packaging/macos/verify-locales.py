"""Shape all QQ Daddy UI characters on macOS and exercise decomposed Unicode paths."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unicodedata

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / "packaging"))
from check_ui_text import read_display_text

def main():
    if sys.platform != "darwin":
        raise SystemExit("Core Text verification requires macOS")
    count, sample = read_display_text()
    subprocess.run(["/usr/bin/swift", str(root / "packaging/check_macos_glyphs.swift"),
                    sample, "PingFang SC"], check=True)
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "配乐 · 第03幕（修订） café.mid"
        payload = b"MThd\0\0\0\6\0\0\0\1\0\x60MTrk\0\0\0\4\0\xff\x2f\0"
        path.write_bytes(payload)
        reopened = next(Path(work).iterdir())
        if unicodedata.normalize("NFC", reopened.name) != path.name or reopened.read_bytes() != payload:
            raise ValueError("Unicode filename round trip failed")
    print(f"Core Text and Unicode path checks passed ({count} text sources, {len(sample)} characters)")

if __name__ == "__main__":
    main()
