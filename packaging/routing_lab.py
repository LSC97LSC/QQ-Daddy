"""Teaching fixture only. Reads a dry WAV from preview_cpr, never a CPR or VST3."""
import argparse
from array import array
import json
import math
from pathlib import Path
import sys
import wave

# Synthetic labels only. Both slot indices and the boundary are zero-based.
CASES = [
    dict(id='s1', name='Take', bus='g1', slot=14, boundary=14, slots={14:'static EQ'}),
    dict(id='s2', name='Take', bus='g1', slot=1, boundary=14, slots={0:'compressor', 1:'static EQ'}),
    dict(id='s3', name='Bus Print', bus='g2', slot=1, boundary=14, slots={1:'static EQ'}, disabled=True),
    dict(id='s4', name='Return', bus='g2', slot=1, boundary=14, slots={1:'static EQ'}, sidechain=True),
    dict(id='s5', name='Stem', bus='g1', slot=1, boundary=14, slots={1:'static EQ'}, automation=True),
]


def plan(row):
    i = row['slot']
    reasons = [k for k in ('disabled', 'frozen', 'automation', 'sidechain', 'layout_change') if row.get(k)]
    if 0 in row['slots']:
        reasons.append('occupied')
    if row['slots'].get(i) != 'static EQ':
        reasons.append('unverified state')
    action = dict(id=row['id'], from_ui=i+1, to_ui=1, blocked=reasons, writes_cpr=False)
    if not reasons:
        slots = row['slots'].copy()
        slots[0] = slots.pop(i)
        action.update(simulated_slots=slots, crosses_fader=i >= row['boundary'],
                      needs_audio_check=True)
    return action


def measure(path):
    with wave.open(str(path), 'rb') as w:
        if w.getparams()[:4] != (2, 2, 48000, 384000):
            raise ValueError('Use the 8-second dry.wav from preview_cpr.py')
        data = array('h', w.readframes(384000))
    if sys.byteorder == 'big':
        data.byteswap()
    if len(data) != 768000:
        raise ValueError('Incomplete WAV')
    # Illustrative level path only. Same signal on both sides for the level comparison.
    taps = {k:0.0 for k in ['pre-insert', 'post-fader', 'group-out:g1', 'group-out:g2', 'master-in']}
    for i, sample in enumerate(data):
        t = (i // 2) / 384000
        envelope = 0.5 + 0.5 * math.sin(math.pi * t) ** 2
        pre = sample / 32768 * envelope
        post = pre * (0.75 if i % 2 == 0 else 1) * 10**(-6/20)
        g1 = post * 10**(-3/20)
        g2 = g1 * 10**(-2/20)
        for key, x in zip(taps, (pre, post, g1, g2, g2)):
            taps[key] += x*x
    return {key: round(10*math.log10(ss/len(data)), 4) if ss else None for key,ss in taps.items()}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('dry_wav', nargs='?', type=Path)
    args = p.parse_args()
    report = dict(simulation_only=True, slot_tests=[plan(r) for r in CASES],
                  assumptions='One contribution s1 -> g1 -> g2 -> master. Synthetic curve, L x 0.75, '
                              'fader -6 dB, g1 -3 dB, g2 -2 dB. No EQ, compressor, sends or other tracks rendered.')
    if args.dry_wav:
        report['simulated_rms_dbfs'] = measure(args.dry_wav)
    print(json.dumps(report, indent=2))
