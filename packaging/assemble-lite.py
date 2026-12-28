"""Assemble a relocatable Windows Lite preview from a fresh --lite build."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from edition_docs import write_docs


def assemble(frozen, native, examples, reference, destination):
    root = Path(__file__).resolve().parents[1]
    bundle = native / 'QQAIDaddy_artefacts/Release/VST3/QQ Daddy.vst3'
    editor = native / 'QQScoreEditor_artefacts/Release/QQ Score Editor.exe'
    # Only allow the two MIDI recognition models and their notices into this edition.
    pitch = root / 'App/Models/Pitch'
    model_names = {'nmp.onnx', 'concert-notes.onnx'}
    if {p.name for p in pitch.glob('*.onnx')} != model_names:
        raise ValueError('Review the MIDI model list before packaging')
    if not (frozen / 'QQ Daddy Lite.exe').is_file() or (frozen / 'QQ Daddy.exe').exists():
        raise ValueError('Expected a PyInstaller --lite build')
    if (frozen / '_internal/Models/MSST').exists():
        raise ValueError('Separation configuration found in the Lite runtime')
    for example in ('01-Chords', '02-Rock-Guitar'):
        for name in ('Review.qqscore', 'Source.wav', 'A-Prism.mid', 'B-QQ-Daddy.mid'):
            if not (examples / example / name).is_file():
                raise FileNotFoundError(examples / example / name)
    if not (bundle / 'Contents/Resources/moduleinfo.json').is_file():
        raise FileNotFoundError('Missing ARA module information')
    if not editor.is_file() or not reference.is_file():
        raise FileNotFoundError('Missing score editor or optional-reference helper')
    shutil.copytree(frozen, destination)
    shutil.copytree(pitch, destination / 'Models/Pitch')
    shutil.copytree(bundle, destination / 'Plug-ins' / bundle.name)
    shutil.copy2(editor, destination / editor.name)
    shutil.copytree(examples, destination / 'Examples/Prism AB')
    tools = destination / 'Reference Tools'
    shutil.copytree(root / 'App/prism/host/licenses', tools / 'licenses')
    shutil.copy2(reference, tools / 'QQ Prism Reference.exe')
    # Desktop updates can ship with an existing, compatible ARA build.
    runtime = json.loads(subprocess.check_output([destination / 'QQ Daddy CLI.exe', '--check-runtime']))
    if runtime.get('edition') != 'QQ Daddy Lite':
        raise ValueError('Expected the Lite runtime')
    version = runtime['version']
    write_docs('lite', version, 'portable', destination)
    print(f'{destination} ({version})')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('frozen', 'native', 'examples', 'reference', 'destination'):
        parser.add_argument('--' + name, type=Path, required=True)
    assemble(**vars(parser.parse_args()))
