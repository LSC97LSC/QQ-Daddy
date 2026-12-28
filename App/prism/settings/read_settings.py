"""Read saved Windows Prism 1.0.1 user preferences or a raw VST3 component-state snapshot."""

import argparse
import json
import os
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET


PREFERENCE_KEYS = ("AlgoName", "FollowDawSelection", "SnapSettings")
COMPONENT_UI_KEYS = ("editingTrack", "isLoop", "loopRange", "visTime", "visNote")


def read_settings(path):
    """Return the string values Prism saved, omitting keys absent from the file."""
    path = Path(path)
    root = ET.parse(path).getroot()
    if root.tag != "PROPERTIES":
        raise ValueError("Expected a Prism PROPERTIES root element.")

    values = {}
    for item in root.findall("VALUE"):
        key = item.get("name")
        if key in PREFERENCE_KEYS:
            if key in values or "val" not in item.attrib:
                raise ValueError(f"Ambiguous or missing value for {key}.")
            values[key] = item.attrib["val"]

    return {
        "schema": "prism.user-preferences.v1",
        "scope": "persisted_user_preferences",
        "source_file": str(path.resolve()),
        "values": values,
    }


def read_component_state(path):
    """Read only the length-delimited XML at the start of an IComponent::getState stream."""
    path = Path(path)
    with path.open("rb") as stream:
        header = stream.read(8)
        if len(header) != 8 or header[:4] != b"VC2!":
            raise ValueError("Expected a raw component state starting with VC2!.")
        size = os.fstat(stream.fileno()).st_size
        xml_bytes = struct.unpack_from("<I", header, 4)[0]
        if not 0 < xml_bytes <= size - 8:
            raise ValueError("Invalid XML length in component state.")
        xml = ET.fromstring(stream.read(xml_bytes))
    ui = xml.findall("ui")
    if xml.tag != "pluginState" or len(ui) != 1:
        raise ValueError("Expected pluginState XML with one ui element.")
    return {
        "schema": "prism.component-ui.v1",
        "scope": "saved_vst3_component_state",
        "source_file": str(path.resolve()),
        "xml_bytes": xml_bytes,
        "trailing_bytes": size - 8 - xml_bytes,
        "values": {key: ui[0].attrib[key] for key in COMPONENT_UI_KEYS if key in ui[0].attrib},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--file", type=Path, help="Read a saved Prism.settings.xml copy.")
    inputs.add_argument("--component-state", type=Path,
                        help="Read a raw VST3 IComponent::getState file from the selected Prism instance.")
    args = parser.parse_args()
    path = args.component_state or args.file
    if path is None:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            parser.error("APPDATA is unset. Specify the path with --file.")
        path = Path(appdata) / "AurallySound" / "Prism" / "Prism.settings.xml"

    try:
        data = read_component_state(path) if args.component_state else read_settings(path)
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"Cannot read Prism settings: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
