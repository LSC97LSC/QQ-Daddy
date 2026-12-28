"""Small original reference performances with exact attacks, releases, score beats and timing offsets."""
from bisect import bisect_right
from hashlib import sha256
import json
import wave

import numpy as np


def synth_cases(folder, cache, split):
    family = ['pluck', 'strum'] if split == 'dev' else ['legato', 'chords', 'silence']
    return [render(folder, style) for style in family]


def render(folder, style):
    bpm = [94, 121, 78, 135]
    change_beats = [0, 5, 9, 14]
    seconds = [0.38]
    for i in range(len(change_beats) - 1):
        seconds.append(seconds[-1] + (change_beats[i + 1] - change_beats[i]) * 60 / bpm[i])

    def when(beat):
        i = bisect_right(change_beats, beat) - 1
        return seconds[i] + (beat - change_beats[i]) * 60 / bpm[i]

    anchors = [{'beat': float(b), 'seconds': when(b)} for b in range(20)]
    shifts = [-0.023, 0.031, -0.014, 0.047, 0.016, -0.033, 0.009, 0.022]
    note_list = []
    if style in ('pluck', 'legato'):
        bass = [33, 36, 38, 40, 36, 41, 38, 33, 31, 35, 38, 43]
        if style == 'legato':
            bass = [p + 14 for p in bass[::-1]]
        attacks = [0, .75, 1.5, 2, 2.75, 4, 4.5, 5.75, 6, 7, 7.5, 8.5, 9.75,
                   10.5, 11.5, 12, 12.75, 14, 14.75, 16, 17.5]
        for i, beat in enumerate(attacks):
            length = ([.43, .44, .32, .68][i % 4] if style == 'pluck' else
                      (attacks[i + 1] - beat if i + 1 < len(attacks) else .65) + .025)
            note_list.append((bass[i % len(bass)], beat, shifts[i % len(shifts)], length,
                              [.59, .88, .31, .78, .43][i % 5]))
    if style in ('strum', 'chords'):
        chords = ([48, 55, 60, 64], [45, 52, 57, 60], [50, 57, 62, 65], [43, 50, 55, 59])
        for i, beat in enumerate([0, 1.5, 3.5, 5, 6.5, 8, 9.5, 11.5, 13, 14.5, 16.5]):
            pitches = chords[(i + (style == 'chords')) % 4]
            for j, key in enumerate(pitches):
                offset = shifts[i % len(shifts)] + (j if i % 2 == 0 else 3 - j) * (.017 if style == 'strum' else .009)
                note_list.append((key + (5 if style == 'chords' else 0), beat, offset,
                                  [.75, 1.25, .48, 1.0][i % 4], .46 + .07 * j))
    sample_rate = 44100
    rng = np.random.default_rng({'pluck': 47, 'strum': 91, 'legato': 183, 'chords': 621, 'silence': 0}[style])
    length = when(19) + .35 if note_list else 4.0
    audio = np.zeros(round(length * sample_rate))
    refs = []
    for key, beat, offset, beats_long, amplitude in note_list:
        n0 = round((when(beat) + offset) * sample_rate)
        n1 = round((when(beat + beats_long) + offset) * sample_rate)
        x = np.arange(n1 - n0) / sample_rate
        tone = np.zeros(len(x))
        f0 = 440 * 2 ** ((key - 69) / 12)
        for h, gain in enumerate([1, .34, .27, .18, .13, .09], 1):
            phase = rng.uniform(-np.pi, np.pi)
            damping = np.exp(-x * (.45 + h / 3)) if style != 'legato' else 1
            tone += gain * damping * np.sin(2 * np.pi * h * f0 * x + phase)
        attack = .049 if style == 'legato' else .007
        env = np.minimum(1, x / attack) * np.minimum(1, (n1 / sample_rate - n0 / sample_rate - x) / .035)
        audio[n0:n1] += amplitude * env * tone
        refs.append({'pitch_midi': key, 'start_s': n0 / sample_rate, 'end_s': n1 / sample_rate,
                     'score_beat': beat, 'deliberate_offset_s': offset})
    peak = max(1, max(abs(audio)))
    wavefile = folder / ('synth-' + style + '.wav')
    with wave.open(str(wavefile), 'wb') as output:
        output.setparams((1, 2, sample_rate, len(audio), 'NONE', 'not compressed'))
        output.writeframes(np.asarray(np.rint(.9 * 32767 * audio / peak), dtype='<i2').tobytes())
    refs.sort(key=lambda r: (r['start_s'], r['pitch_midi']))
    return {'id': wavefile.stem, 'class': 'original-' + style, 'wav': wavefile.name,
            'wav_sha256': sha256(wavefile.read_bytes()).hexdigest(), 'source_url': None,
            'source_member': style, 'annotation_sha256': sha256(json.dumps(refs, sort_keys=True).encode()).hexdigest(),
            'score_start_s': 0, 'score_end_s': len(audio) / sample_rate, 'duration_s': len(audio) / sample_rate,
            'anchors': anchors if note_list else [], 'offset_definition': 'last scheduled synthesis sample boundary',
            'reference_notes': refs}