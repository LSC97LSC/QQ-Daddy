"""Private reference only. Read published ARA note events from a locally installed licensed plug-in."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess


def collect(manifest, output, host, plugin):
    data = json.loads(manifest.read_text(encoding='utf8'))
    output.mkdir(parents=True, exist_ok=True)
    for case in data['cases']:
        wav = manifest.parent / case['wav']
        source_digest = sha256(wav.read_bytes()).hexdigest()
        if source_digest != case['wav_sha256']:
            raise ValueError(f'Fixture checksum mismatch: {wav}')
        root = output / case['id']
        dest = root / 'reference.ara.capture'
        root.mkdir(exist_ok=True)
        rows_path = dest / 'ara-notes.tsv'
        final = root / 'prediction.json'
        if final.is_file():
            done = json.loads(final.read_text(encoding='utf8'))
            if done['wav_sha256'] != source_digest:
                raise ValueError(f'Stale reference capture: {root}')
            continue
        if not rows_path.exists():
            with (root / 'host.log').open('wb') as log:
                subprocess.run([str(host), str(wav), str(dest), '--plugin', str(plugin), '--wait', '48'],
                               stdout=log, stderr=subprocess.STDOUT, timeout=110, check=True)
        notes = []
        with rows_path.open(encoding='utf8', newline='') as stream:
            for row in csv.DictReader(stream, delimiter='\t'):
                if row['scope'] != 'playback_region':
                    continue
                start, length = float(row['start_s']), float(row['note_duration_s'])
                notes.append({'pitch_midi': int(row['pitch_number']), 'start_s': start,
                              'end_s': start + length, 'volume': float(row['volume'])})
        final.write_text(json.dumps({'id': case['id'], 'wav_sha256': source_digest, 'notes': notes}, indent=2) + '\n',
                         encoding='utf8')
        print(case['id'], len(notes), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('manifest', 'output', 'host', 'plugin'):
        p.add_argument('--' + key, type=Path, required=True)
    collect(**vars(p.parse_args()))