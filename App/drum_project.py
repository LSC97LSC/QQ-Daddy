"""Place a drum separation on the source event timeline of a saved Steinberg project."""
from pathlib import Path

from native_arrange import NATIVE, TrackTree, arrange
from native_create import keys, path_value
from native_events import Arrangement, need, time_factor
from native_inventory import read_project_timing


def attach(req):
    import hashlib
    import soundfile as sf
    from drum_stems import STEMS, SIX_STEMS

    keys(req, 'op source source_sha256 destination track_id stems_dir')
    source = path_value(req.get('source'), NATIVE)
    destination = path_value(req.get('destination'), NATIVE)
    directory = Path(req.get('stems_dir', ''))
    need(directory.is_absolute() and directory.is_dir(), 'Supply the existing drum separation directory')
    found = {item.stem for item in directory.glob('*.wav')}
    if not found and any(directory.glob('*.mp3')):
        raise ValueError('鼓轨回填需要 WAV，请重新分轨时选择 WAV / For drums.attach use output_format=wav when splitting')
    layouts = [layout for layout in (STEMS, SIX_STEMS) if set(layout).issubset(found)]
    need(len(layouts) == 1, 'Choose a complete five- or six-stem drum separation')
    paths = {name: (directory/(name+'.wav')).resolve(strict=True) for name in layouts[0]}
    need(len(set(paths.values())) == len(paths), 'Each stem must be a distinct WAV')
    with Arrangement(source) as a:
        need(hashlib.sha256(a.mapping).hexdigest() == req.get('source_sha256'), 'Source SHA-256 mismatch')
        tree = TrackTree(a)
        selected = tree.by_id.get(req.get('track_id'))
        need(selected is not None and selected.kind == 'audio' and not selected.protected,
             'Select a saved audio track ID from track_tree')
        _, name, start, end, attrs, limit, _ = selected.row
        _, origin, _, _ = a.geometry(start, end)
        templates = []
        source_wavs = set()
        for kind, b, z, mode, period in a.events(attrs, limit):
            need(kind == 'MAudioEvent', 'This drum track contains an unsupported part or event')
            factor = period if mode == 1 else time_factor(mode, period, read_project_timing(source)['bpm'])
            clip = a.read_audio(b, z, factor, origin, [], name)
            need(not clip.get('_native_segments'), 'Select an audio track with one physical drum recording')
            source_wavs.add(Path(clip['path']).resolve(strict=True))
            templates.append(dict(start=clip['start'], duration=clip['duration'], offset=clip['offset'],
                                  enabled=not bool(a.geometry(b,z)[0] & 2),
                                  fade_in=clip['fade_in']['length'], fade_out=clip['fade_out']['length']))
        need(len(source_wavs) == 1, 'The selected track must contain one drum WAV; repeated edits of it are supported')
        original = source_wavs.pop()
        spec = sf.info(str(original))
        for label, stem in paths.items():
            info = sf.info(str(stem))
            need((spec.frames, spec.channels, spec.samplerate) == (info.frames, info.channels, info.samplerate),
                 label + ' does not match the original WAV sample rate, channel count and frame count')
        folder = dict(type='folder', name=name, children=[
            dict(type='audio', name=label, events=[dict(ev, path=str(path), name=label) for ev in templates])
            for label, path in paths.items()])
        def substitute(items):
            result = []
            for item in items:
                if item.protected:
                    continue
                if item is selected:
                    result.extend((dict(id=item.id, muted=True), folder))
                elif item.kind == 'folder':
                    result.append(dict(id=item.id, children=substitute(item.children)))
                else:
                    result.append(dict(id=item.id))
            return result
        layout = substitute(tree.roots)
    result = arrange(dict(op='arrange_tracks', source=str(source), source_sha256=req['source_sha256'],
                          destination=str(destination), tracks=layout))
    result.update(original_wav=str(original), stems={k:str(p) for k,p in paths.items()},
                  source_track=name, event_starts_seconds=[x['start'] for x in templates])
    return result
