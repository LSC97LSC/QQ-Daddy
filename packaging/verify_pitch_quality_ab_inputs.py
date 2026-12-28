"""Build the internal handoff for distributable A/B examples from the frozen independent benchmark."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import wave

WORK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(WORK / 'App'), str(WORK / 'App' / 'prism')]
from edit.archive_notes import inspect_archive_bytes

GUITAR = {
    'spdx': 'CC-BY-4.0', 'url': 'https://creativecommons.org/licenses/by/4.0/',
    'source': 'https://doi.org/10.5281/zenodo.3371780', 'work': 'GuitarSet 1.1.0',
    'creators': ['Qingyang Xi', 'Rachel M. Bittner', 'Johan Pauwels', 'Xuzhou Ye', 'Juan P. Bello'],
    'member': '03_Rock3-117-Bb_solo_mic.wav',
    'changes_zh': '节选原麦克风录音第 2.000 至 18.000 秒，保留原始 PCM 样本；新增两份独立机器转录。',
    'changes_en': 'Excerpted 2.000 to 18.000 seconds of the microphone recording, retaining PCM samples. Two machine transcriptions were added.',
}
ORIGINAL = {'work': 'QQ Daddy deterministic chord performance', 'creators': ['QQ Daddy evaluation project'],
            'source': 'packaging/verify_pitch_quality_synth.py', 'spdx': None, 'url': None,
            'changes_zh': '本项目为对照评测原创合成，包含错开起音的和弦与速度变化。',
            'changes_en': 'An original test composition and render with staggered chord attacks and tempo changes.'}
SAMPLES = [('synth-chords','变速和弦','Chords with tempo changes',ORIGINAL),
           ('guitar-03_Rock3-117-Bb_solo','实录摇滚吉他','Recorded rock guitar solo',GUITAR)]


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def make_manifest(quality, folder):
    frozen = read(quality / 'holdout' / 'manifest.json')
    data = {case['id']: case for case in frozen['cases']}
    clips = []
    for identifier, zh, en, license_info in SAMPLES:
        case = data[identifier]
        wav = (quality / 'holdout' / case['wav']).resolve(strict=True)
        qfile = quality / 'qq-frozen' / 'holdout' / identifier / 'prediction.json'
        q = read(qfile)
        reference_root = quality / 'references' / 'holdout' / identifier
        published_notes = read(reference_root / 'prediction.json')
        export = reference_root / 'reference.ara.capture'
        plugin = read(export / 'host.json')
        archive = export / 'document.ara'
        raw = inspect_archive_bytes(archive.read_bytes())
        r, = raw['regions']
        fields = r['analysis_fields']
        with wave.open(str(wav), 'rb') as signal:
            frames, rate, channels = signal.getnframes(), signal.getframerate(), signal.getnchannels()
        duration = frames / rate
        assert sha(wav) == case['wav_sha256'] == q['wav_sha256'] == published_notes['wav_sha256']
        assert q['analysis']['source'] == 'qq_independent'
        assert plugin['status'] == 'complete' and plugin['plugin'] == 'Prism' and plugin['plugin_version'] == '1.0.1'
        assert plugin['document_archive_id'] == 'com.AurallySound.Prism.aradocumentarchive.1.0.0'
        assert plugin['playback_region_notes_available'] and plugin['model_updates']['last_progress_completed']
        source = plugin['source']
        assert Path(source['path']).resolve() == wav and r['target']['name'] == wav.name
        assert (source['sample_frames'],source['sample_rate_hz'],source['channels']) == (frames,rate,channels)
        assert archive.stat().st_size == plugin['archive_size_bytes'] and sha(archive) == raw['sha256']
        assert fields['modification_start_s'] == fields['playback_start_s'] == plugin['source_start_s'] == 0
        assert max(abs(v - duration) for v in (fields['modification_end_s'],fields['playback_end_s'],plugin['region_duration_s'])) < 1.e-8
        raw_notes = sorted(r['current_notes'],key=lambda n:(n['start_s'],n['pitch_midi'],n['end_s']))
        ara_notes = sorted(published_notes['notes'],key=lambda n:(n['start_s'],n['pitch_midi'],n['end_s']))
        assert len(raw_notes) == len(ara_notes)
        for x, y in zip(raw_notes, ara_notes):
            assert x['pitch_midi'] == y['pitch_midi']
            for key in ('start_s','end_s','volume'):
                assert abs(x[key] - y[key]) < 2.e-6
        full = case['anchors']
        first = next(i for i,a in enumerate(full) if a['seconds'] >= 0)
        anchors = [dict(beat=a['beat'] - full[first]['beat'], seconds=a['seconds'])
                   for a in full[first:] if a['seconds'] <= duration + 1.]
        assert anchors[0]['beat'] == 0 and len(anchors) >= 2
        clips.append(dict(id=identifier, display_name=zh, display_name_en=en, audio=str(wav), archive=str(archive),
                          qq_prediction=str(qfile), prism_prediction=str(reference_root/'prediction.json'),
                          qq_expected_notes=len(q['notes']), prism_expected_notes=len(raw_notes),
                          qq=len(q['notes']), prism=len(raw_notes), audio_sha256=sha(wav), source_sha256=sha(wav),
                          archive_sha256=raw['sha256'], qq_prediction_sha256=sha(qfile),
                          host_capture=str(export/'host.json'), host_capture_sha256=sha(export/'host.json'),
                          host_name='Prism', host_version='1.0.1', document_archive_id=plugin['document_archive_id'],
                          source_start_s=0., source_end_s=duration, duration_s=duration, sample_frames=frames,
                          sample_rate_hz=rate, channels=channels, archive_region=0, anchors=anchors,
                          score_window_s=[case['score_start_s'],case['score_end_s']], license=license_info))
    folder.mkdir(exist_ok=True,parents=True)
    dest=folder/'manifest.json'
    dest.write_text(json.dumps({'schema':'qq-ab-inputs-1','cases':clips},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(dest,sha(dest))
    for c in clips: print(c['id'],c['duration_s'],c['prism_expected_notes'],c['qq_expected_notes'],c['audio_sha256'])


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--quality',type=Path,required=True)
    p.add_argument('--folder',type=Path,required=True)
    make_manifest(**vars(p.parse_args()))