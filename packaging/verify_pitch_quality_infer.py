"""Capture QQ Daddy's unquantized defaults through its public agent entry point on frozen WAVs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def capture(manifest, directory, cli):
    source = json.loads(manifest.read_bytes())
    directory.mkdir(parents=True, exist_ok=True)
    command = [str(cli)] if cli else [sys.executable, str(ROOT / 'App' / 'qq_ai_daddy.py')]
    binary = {'cli_sha256': sha256(cli.read_bytes()).hexdigest()} if cli else {
        'source_sha256': {f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(ROOT.joinpath('App').glob('independent_*.py'))}}
    for case in source['cases']:
        name = case['id']
        target = directory / name
        target.mkdir(exist_ok=True)
        file = manifest.parent / case['wav']
        digest = sha256(file.read_bytes()).hexdigest()
        if digest != case['wav_sha256']:
            raise ValueError(f'Input hash differs for {name}')
        saved = target / 'prediction.json'
        if saved.is_file():
            prior = json.loads(saved.read_bytes())
            if prior['wav_sha256'] != digest or prior['build'] != binary:
                raise ValueError('Mixing different input or engine versions in one output is not allowed.')
            continue
        with tempfile.TemporaryDirectory(dir=target, prefix='score-') as tmp:
            dest = Path(tmp) / 'result'
            q = dict(op='transcribe', audio=str(file.resolve()), destination=str(dest),
                     max_shift_ms=0, anchors=[dict(beat=0,seconds=0),dict(beat=1,seconds=.5)],
                     native_formats=[], device='cpu')
            run = subprocess.run(command + ['--project-api', '-'], input=json.dumps(q).encode('utf8'),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=420)
            if run.returncode:
                raise ValueError(run.stdout.decode('utf8',errors='replace') + run.stderr.decode('utf8',errors='replace'))
            score = json.loads((dest / 'Review.qqscore').read_bytes())
            if score['analysis']['source'] != 'qq_independent' or score['original'] != score['notes']:
                raise AssertionError('Evaluation must use original, unquantized independent notes.')
            out = {'id': name, 'wav_sha256': digest, 'build': binary, 'analysis': score['analysis'], 'notes': score['original']}
            saved.write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2) + '\n', encoding='utf8')
            print(name, len(out['notes']), out['analysis']['engine'], flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest', required=True, type=Path)
    p.add_argument('--directory', required=True, type=Path)
    p.add_argument('--cli', type=Path)
    capture(**vars(p.parse_args()))