"""Build movable bilingual examples from matched, captured Prism and independent QQ outputs."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'App'), str(ROOT / 'App' / 'prism')]

from parameter_midi import read
from score_document import encode, take, validate
from score_launcher import AB_EXAMPLES
from stem_output import _rename_new
from transcription import _make, file_sha, save_midi


def compare_notes(received, expected):
    def order(rows):
        return sorted(rows, key=lambda note: (note['pitch_midi'], note['start_s'], note['end_s']))
    if len(received) != len(expected):
        raise ValueError(f'Unexpected note count: {len(received)} / {len(expected)}')
    for a, b in zip(order(received), order(expected)):
        if a['pitch_midi'] != b['pitch_midi'] or any(abs(a[k]-b[k]) > 0.0001 for k in ('start_s','end_s','volume')):
            raise ValueError(f'Captured or recognized note disagrees with the independent record: {a}, {b}')


def check_export(path, notes):
    rows = sorted((r for r in read(path).rows.values() if r.kind == 'note'), key=lambda r:(r.values['pitch'],r.tick))
    targets = sorted(notes, key=lambda n:(n['pitch_midi'], n['start_s']))
    if len(rows) != len(targets):
        raise ValueError(f'Note count changed in {path.name}')
    for row, target in zip(rows, targets):
        if row.values['pitch'] != target['pitch_midi'] or abs(row.second-target['start_s']) > .0016:
            raise ValueError(f'The export is on a different time grid: {path.name}')


def prepare(manifest, destination):
    cases = json.loads(manifest.read_bytes())['cases']
    if len(cases) != len(AB_EXAMPLES):
        raise ValueError('Expected both documented A/B recordings')
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='ab-examples-') as temporary:
        stage = Path(temporary) / 'examples'
        stage.mkdir()
        receipts = []
        for case, (name, zh, en) in zip(cases, AB_EXAMPLES):
            if case['display_name'] != zh:
                raise ValueError('A/B example manifest and launcher disagree')
            for key, digest in (('audio','audio_sha256'), ('archive','archive_sha256'),
                                ('host_capture','host_capture_sha256'), ('qq_prediction','qq_prediction_sha256')):
                if file_sha(Path(case[key])) != case[digest]:
                    raise ValueError(f'Input digest mismatch: {name}/{key}')
            for key in ('qq_prediction', 'prism_prediction'):
                if json.loads(Path(case[key]).read_bytes())['wav_sha256'] != case['audio_sha256']:
                    raise ValueError(f'Transcriptions came from different WAVs: {name}')
            folder = stage / name
            folder.mkdir()
            wav = Path(case['audio'])
            # Recreate B using the shipping engine and extract the original unedited A on the same WAV.
            req = dict(audio=str(wav), device='cpu', anchors=case['anchors'], prism_reference={
                'path':case['archive'], 'archive_sha256':case['archive_sha256'], 'audio_sha256':case['audio_sha256'],
                'host_json':case['host_capture'], 'host_sha256':case['host_capture_sha256']})
            score, _, grid, _ = _make(req, wav, case['duration_s'], folder, folder/'Review.qqscore', True)
            ref = take(score, {'take':'A'})
            if ref['version'] != case['host_version'] or ref['archive_sha256'] != case['archive_sha256']:
                raise ValueError('A is not the captured Prism result')
            source = folder/'Source.wav'
            shutil.copyfile(wav, source)
            score.update(title=zh+' / '+en, audio=source.name, audio_relative=source.name, file='Review.qqscore')
            summary = dict(example=name, title=zh, audio_sha256=file_sha(source),
                           prism_version=ref['version'], prism_archive_sha256=ref['archive_sha256'])
            for key, notes, prediction, fn in (('A',ref['notes'],'prism_prediction','A-Prism.mid'),
                                              ('B',score['notes'],'qq_prediction','B-QQ-Daddy.mid')):
                original = json.loads(Path(case[prediction]).read_bytes())['notes']
                compare_notes(notes, original)
                info = save_midi(folder/fn, grid, notes, score['meter'])
                check_export(folder/fn, notes)
                summary[key] = dict(file=fn, notes=len(notes), sha256=info['sha256'])
            (folder/'Review.qqscore').write_bytes(encode(score))
            restored = validate(json.loads((folder/'Review.qqscore').read_bytes()))
            if take(restored, {'take':'A'})['pitch_native']['sha256'] == restored['pitch_native']['sha256']:
                raise ValueError('Both takes point to the same pitch data')
            summary['review_sha256'] = file_sha(folder/'Review.qqscore')
            receipts.append(summary)
        shutil.copyfile(manifest.with_name('CREDITS.md'),stage/'CREDITS.md')
        (stage/'Examples.json').write_text(json.dumps(receipts, ensure_ascii=False, indent=2), encoding='utf8')
        _rename_new(stage,destination)
    return receipts


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    args=parser.parse_args()
    print(json.dumps(prepare(args.manifest.resolve(strict=True), args.output.absolute()), ensure_ascii=False, indent=2))
