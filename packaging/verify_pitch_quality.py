"""Score note events against independent performance labels. Project times are verified separately."""
from bisect import bisect_right
from collections import defaultdict
import argparse
import json
from math import isfinite
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment


def pairing(ref, predicted, use_offsets):
    """Maximise cardinality, then minimise onset distance. Each note may participate once."""
    by_key = defaultdict(lambda: ([], []))
    for side, notes in enumerate((ref, predicted)):
        for i, n in enumerate(notes):
            by_key[n['pitch_midi']][side].append(i)
    result = []
    for left, right in by_key.values():
        if not left or not right:
            continue
        starts_left = np.array([ref[i]['start_s'] for i in left])
        starts_right = np.array([predicted[j]['start_s'] for j in right])
        ds = np.abs(starts_left[:, None] - starts_right)
        possible = ds <= .05 + 1.e-10
        if use_offsets:
            end_left = np.array([ref[i]['end_s'] for i in left])
            end_right = np.array([predicted[j]['end_s'] for j in right])
            tolerance = np.maximum(.05, .2 * (end_left - starts_left))
            possible &= np.abs(end_left[:, None] - end_right) <= tolerance[:, None] + 1.e-10
        penalty = len(left) + 1
        cost = np.full((len(left), len(right) + len(left)), float(penalty))
        cost[:, :len(right)] = np.where(possible, ds / .05, 2 * penalty)
        rows, cols = linear_sum_assignment(cost)
        result.extend((left[i], right[j]) for i, j in zip(rows, cols)
                      if j < len(right) and possible[i, j])
    return sorted(result)


def counts(actual, estimated, hits):
    return {'truth': actual, 'predicted': estimated, 'tp': hits, 'fp': estimated - hits, 'fn': actual - hits,
            'precision': hits / estimated if estimated else None, 'recall': hits / actual if actual else None,
            'f1': 2 * hits / (actual + estimated) if actual + estimated else None}


def distribution(values):
    if not values:
        return None
    a = np.asarray(values)
    return {'n': len(values), 'mean': float(a.mean()), 'median': float(np.median(a)),
            'absolute_mean': float(abs(a).mean()), 'absolute_median': float(np.median(abs(a))),
            'absolute_p90': float(np.percentile(abs(a), 90))}


def beat_at(seconds, anchors):
    seconds_column = [b['seconds'] for b in anchors]
    i = max(0, min(len(anchors) - 2, bisect_right(seconds_column, seconds) - 1))
    a, b = anchors[i:i + 2]
    return a['beat'] + (seconds - a['seconds']) * (b['beat'] - a['beat']) / (b['seconds'] - a['seconds'])


def score(case, predictions):
    lo, hi = case['score_start_s'], case['score_end_s']
    for n in predictions:
        if (not isfinite(n['start_s']) or not isfinite(n['end_s']) or n['end_s'] <= n['start_s']
                or n['pitch_midi'] != int(n['pitch_midi']) or not 0 <= n['pitch_midi'] <= 127):
            raise ValueError('Invalid prediction; check output timing or MIDI pitch.')
    ref = [e for e in case['reference_notes'] if lo <= e['start_s'] < hi]
    pred = [e for e in predictions if lo <= e['start_s'] < hi]
    match = pairing(ref, pred, False)
    complete = pairing(ref, pred, True)
    paired = [(ref[i], pred[j]) for i, j in match]
    onsets = [(p['start_s'] - r['start_s']) * 1000 for r, p in paired]
    offsets = [(p['end_s'] - r['end_s']) * 1000 for r, p in paired]
    anchors = case.get('anchors', [])
    beats, cell, deliberate = [], [], []
    if len(anchors) > 1:
        for r, p in paired:
            a = beat_at(r['start_s'], anchors)
            b = beat_at(p['start_s'], anchors)
            beats.append(b - a)
            cell.append(round(4 * a) == round(4 * b))
            if 'score_beat' in r:
                deliberate.append(b - r['score_beat'])
    report = {'id': case['id'], 'class': case['class'], 'wav_sha256': case['wav_sha256'],
              'window_seconds': [lo, hi],
              'onset': counts(len(ref), len(pred), len(match)),
              'onset_offset': counts(len(ref), len(pred), len(complete)), 'matched_onset_ms': distribution(onsets),
              'matched_release_ms': distribution(offsets), 'matched_performed_beat_error': distribution(beats),
              'matched_16th_cell': {'hits': sum(cell), 'available': len(cell)},
              'matched_composed_beat_error_including_performance_timing': distribution(deliberate)}
    if any('key_end_s' in r for r in ref):
        key_offs = [{**r, 'end_s': r.get('key_end_s', r['end_s'])} for r in ref]
        report['onset_keyrelease'] = counts(len(ref), len(pred), len(pairing(key_offs, pred, True)))
    return report


def aggregate(reports):
    out = {}
    for kind in ('onset', 'onset_offset'):
        rows = [r[kind] for r in reports]
        micro = counts(sum(r['truth'] for r in rows), sum(r['predicted'] for r in rows), sum(r['tp'] for r in rows))
        macro = [r['f1'] for r in rows if r['truth'] > 0]
        out[kind] = {'micro': micro, 'macro_f1_nonsilent': float(np.mean(macro)) if macro else None}
    hits = sum(r['matched_16th_cell']['hits'] for r in reports)
    total = sum(r['matched_16th_cell']['available'] for r in reports)
    out['matched_16th_cell'] = {'hits': hits, 'available': total}
    return out


def run(manifest, predictions, output):
    source = json.loads(manifest.read_text(encoding='utf8'))
    reports = []
    for c in source['cases']:
        file = predictions / c['id'] / 'prediction.json'
        data = json.loads(file.read_text(encoding='utf8'))
        if data['wav_sha256'] != c['wav_sha256']:
            raise ValueError(f'Input checksum mismatch: {c["id"]}')
        reports.append(score(c, data['notes']))
    content = {'protocol': source['protocol'], 'split': source['split'], 'summary': aggregate(reports),
               'by_class': {label: aggregate([r for r in reports if r['class'] == label])
                            for label in sorted({r['class'] for r in reports})},
               'clips': reports}
    output.write_text(json.dumps(content, indent=2, allow_nan=False) + '\n', encoding='utf8')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('manifest', 'predictions', 'output'):
        p.add_argument('--' + arg, required=True, type=Path)
    run(**vars(p.parse_args()))