"""Compact note-only export of Q. Kong et al.'s high-resolution piano model."""
from functools import lru_cache
from pathlib import Path
import hashlib
import os
import time

import numpy as np

from independent_pitch import LOWEST_KEY, model_file


MODEL_NAME = 'concert-notes.onnx'
MODEL_SHA256 = '9045e62b30c1ef08a9565b46f58eb1c3b7bb8fa34a5b4079b28baa92896c2e85'
RATE = 16000
HOP = 160
CORE = 400
MARGIN = 55


@lru_cache(maxsize=3)
def _session(path, modified, device):
    import onnxruntime as ort
    from inference_device import ort_session

    with path.open('rb') as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != MODEL_SHA256:
        raise ValueError('钢琴模型校验失败 / Unexpected piano model contents')
    opts = ort.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = min(5, os.cpu_count() or 1)
    opts.log_severity_level = 3
    return ort_session(path, opts, device)


def check_model(device='auto'):
    path = Path(model_file()).with_name(MODEL_NAME)
    if not path.is_file():
        raise FileNotFoundError(f'找不到钢琴模型 / Piano model missing: {path}')
    return _session(path, path.stat().st_mtime_ns, device)


def analyze(audio, source_rate, device, progress=None):
    import soxr
    # DirectML's recurrent piano graph can take much longer than its CPU kernel.
    # Keep short clips on CPU; compare a real window on longer Windows jobs.
    probe_directml = False
    if device == 'auto':
        import onnxruntime as ort
        providers = ort.get_available_providers()
        probe_directml = 'DmlExecutionProvider' in providers and 'CUDAExecutionProvider' not in providers
    compare_cpu = probe_directml and len(audio) >= 32 * source_rate
    session = check_model('cpu' if probe_directml and not compare_cpu else device)
    provider = session.get_providers()[0]
    signal = soxr.resample(audio, source_rate, RATE, quality='HQ')
    if not len(signal):
        signal = np.zeros(1, dtype='float32')
    padded = np.pad(signal, (1024, 1024), mode='reflect' if len(signal) > 1 else 'edge')
    frames = np.lib.stride_tricks.sliding_window_view(padded, 2048)[::HOP]
    count = len(frames)
    hann = np.hanning(2049)[:-1].astype('float32')
    matrices = [np.empty((count, 88), dtype='float16') for _ in range(4)]
    start = reported = 0
    while start < count:
        end = min(count, start + CORE)
        left, right = max(0, start - MARGIN), min(count, end + MARGIN)
        spectrum = np.fft.rfft(frames[left:right] * hann, axis=1)
        power = (spectrum.real ** 2 + spectrum.imag ** 2).astype('float32')
        try:
            names = ['onset', 'offset', 'frame', 'velocity']
            inputs = {'power': power[None]}
            timed = compare_cpu and provider == 'DmlExecutionProvider'
            started = time.perf_counter() if timed else 0.
            values = session.run(names, inputs)
            if timed:
                accelerator_time = time.perf_counter() - started
                compare_cpu = False
                cpu = check_model('cpu')
                started = time.perf_counter()
                cpu_values = cpu.run(names, inputs)
                if time.perf_counter() - started < .8 * accelerator_time:
                    session, provider, values = cpu, 'CPUExecutionProvider', cpu_values
        except Exception as error:
            if provider == 'CPUExecutionProvider':
                raise
            if device != 'auto':
                raise RuntimeError(f'GPU 钢琴推理失败，请选择 CPU / GPU piano inference failed; select CPU ({provider}): {error}') from error
            session = check_model('cpu')
            provider = session.get_providers()[0]
            start = 0
            continue
        for dst, src in zip(matrices, values):
            dst[start:end] = src[0, start - left:end - left]
        start = end
        if progress is not None and start > reported:
            progress(start / count)
            reported = start
    return matrices, provider


def _position(values, index):
    if index == 0 or index + 1 >= len(values):
        return float(index)
    left, middle, right = map(float, values[index - 1:index + 2])
    denominator = 2 * (2 * middle - left - right)
    shift = np.clip((right - left) / denominator, -.5, .5) if denominator > 0 else 0.
    return float(index + shift)


def events(matrices, duration, offset=0.):
    onsets, offsets, activity, velocity = matrices
    total = len(onsets)
    confidence = []
    result = []
    for key in range(onsets.shape[1]):
        on, off, active = onsets[:, key], offsets[:, key], activity[:, key]
        strikes = np.flatnonzero((on[1:-1] >= on[:-2]) & (on[1:-1] > on[2:]) & (on[1:-1] >= .25 + .38 * offset)) + 1
        if on[0] >= .25 + .38 * offset and (total == 1 or on[0] > on[1]):
            strikes = np.r_[0, strikes]
        confidence.extend(on[strikes].tolist())
        audible = []
        for t in strikes:
            if on[t] < .28 + .55 * offset or np.max(active[t:min(total, t + 7)]) < .13 + .16 * offset:
                continue
            if audible and t - audible[-1] < 3:
                if on[t] > on[audible[-1]]:
                    audible[-1] = t
            else:
                audible.append(t)
        for i, t in enumerate(audible):
            next_start = audible[i + 1] if i + 1 < len(audible) else total
            j = min(next_start, t + 3)
            while j < next_start and active[j] >= .3:
                j += 1
            lower, upper = max(t + 2, j - 6), min(next_start, j + 4)
            end_position = float(j)
            if lower < upper:
                best = lower + int(np.argmax(off[lower:upper]))
                if off[best] > .23:
                    end_position = _position(off, best)
            start = min(duration, max(0., .01 * _position(on, int(t))))
            end = min(duration, max(start, .01 * end_position))
            if i + 1 < len(audible):
                end = min(end, .01 * _position(on, int(next_start)))
            if end > start:
                result.append(dict(start_s=start, end_s=end, pitch_midi=key + LOWEST_KEY,
                                   volume=float(np.clip(velocity[t, key], 1. / 127., 1.))))
    result.sort(key=lambda n: (n['start_s'], n['pitch_midi']))
    confidence = np.asarray(confidence)
    reliability = float(np.mean(confidence > .68)) if len(confidence) else 0.
    return result, reliability


def concert_track(candidates, reliability, note, onset, step):
    if not candidates or reliability < .76:
        return False
    supported = 0
    for event in candidates:
        i = min(len(note) - 1, round(event['start_s'] / step))
        k = event['pitch_midi'] - LOWEST_KEY
        body = np.max(note[max(0, i - 1):min(len(note), i + 9), k])
        attack = np.max(onset[max(0, i - 4):min(len(note), i + 4), k])
        supported += (body > .32 and attack > .43)
    return supported >= .64 * len(candidates)


def combine(notes, specialist, reliability, is_bass):
    if not specialist or reliability < .70:
        return notes, 'fundamental' if is_bass else 'polyphonic'
    if not is_bass:
        return notes, 'polyphonic'
    # A piano-trained detector is informative on some plucked bass timbres,
    # but its predicted piano releases do not describe a bass string's decay.
    by_pitch = {}
    for event in specialist:
        by_pitch.setdefault(event['pitch_midi'], []).append(event['start_s'])
    matching = []
    for note in notes:
        times = by_pitch.get(note['pitch_midi'], ())
        index = int(np.searchsorted(times, note['start_s']))
        if any(abs(note['start_s'] - t) <= .065 for t in times[max(0, index - 1):index + 1]):
            matching.append(note)
    if len(matching) >= .77 * len(notes) and matching:
        return matching, 'fundamental+attacks'
    return notes, 'fundamental'
