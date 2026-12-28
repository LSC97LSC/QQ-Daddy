"""Quote installation paths in the vendored TkDND indexes collected by PyInstaller."""
from pathlib import Path, PurePosixPath
import re


def safe_package_index(original):
    # Older TkDND indexes manually wrap $dir in braces. Tcl list quoting also
    # handles literal braces, backslashes, dollar signs and brackets in paths.
    result = original
    for name in (b'tkdnd.tcl', b'tkdnd_utils.tcl'):
        result = result.replace(
            rb'tkdnd::source \{$dir/' + name + rb'\}',
            b'[list tkdnd::source [file join $dir ' + name + b']]',
        )
    return re.sub(
        rb'tkdnd::initialise \\\{\$dir\\\} ([^"\r\n]+) tkdnd"',
        rb'[list tkdnd::initialise $dir \1 tkdnd]"',
        result,
    )


def collect_safe_indexes(entries, work_dir):
    """Use build-local copies only for indexes with the old path quoting."""
    result = []
    for dest_name, source_name, kind in entries:
        rel = PurePosixPath(dest_name.replace('\\', '/'))
        if rel.parts[:2] == ('tkinterdnd2', 'tkdnd') and rel.name == 'pkgIndex.tcl':
            original = Path(source_name).read_bytes()
            safe = safe_package_index(original)
            if safe != original:
                generated = Path(work_dir) / 'qq-tkdnd' / Path(*rel.parts)
                generated.parent.mkdir(parents=True, exist_ok=True)
                if not generated.is_file() or generated.read_bytes() != safe:
                    generated.write_bytes(safe)
                source_name = str(generated)
        result.append((dest_name, source_name, kind))
    return result
