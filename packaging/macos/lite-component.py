"""Build a Lite installer that replaces the application bundle on edition changes."""
import plistlib
import subprocess
import sys
from pathlib import Path

payload, output = map(Path, sys.argv[1:])
settings_file = output.parent / "bundle-settings.plist"
subprocess.run(["pkgbuild", "--analyze", "--root", payload, settings_file], check=True)
settings = plistlib.loads(settings_file.read_bytes())
def configure(items):
    for item in items:
        item["BundleIsRelocatable"] = False
        item["BundleOverwriteAction"] = "upgrade"
        configure(item.get("ChildBundles", []))
configure(settings)
settings_file.write_bytes(plistlib.dumps(settings))
subprocess.run(["pkgbuild", "--root", payload, "--install-location", "/", "--component-plist",
                settings_file, "--identifier", "com.qingaudio.qqdaddy.lite.pkg", "--version", "1.5.10",
                "--ownership", "recommended", output], check=True)
files = subprocess.check_output(["pkgutil", "--payload-files", output], text=True).splitlines()
for part in ["/edition-lite", "/concert-notes.onnx", "/QQ Score Editor", "/QQ Daddy CLI"]:
    assert any(path.endswith(part) for path in files), part
assert not any("/Models/Song/" in path or "/Models/DrumSep" in path for path in files)
