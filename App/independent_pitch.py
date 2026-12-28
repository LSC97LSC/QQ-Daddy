"""Offline, source-time audio-to-note inference for QQ Daddy.

The bundled Spotify Basic Pitch ONNX graph supplies independent note and attack
evidence. Every output frame is placed using an integer source-sample grid.
No external application, discovery service or model download is used.
"""
import hashlib
import math
import os
from functools import lru_cache
from pathlib import Path
import sys

import numpy as np
import soundfile as sf


RATE = 22050
HOP = 256
FRAME_SECONDS = HOP / RATE
WINDOW = 43844
GUARD = 16
CORE = 140
LOWEST_KEY = 21
KEYS = 88
MODEL_SHA256 = '2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec'
ENGINE_ID = 'qq-pitch-1'


def model_file():
    override = os.environ.get('QQ_DADDY_PITCH_MODEL')
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    return Path(override) if override else root / 'Models' / 'Pitch' / 'nmp.onnx'


@lru_cache(maxsize=2)
def _load_session(path, modified, device):
    import onnxruntime as ort
    from inference_device import ort_session

    if hashlib.sha256(path.read_bytes()).hexdigest() != MODEL_SHA256:
        raise ValueError('音高模型校验失败 / Unexpected pitch model contents')
    options = ort.SessionOptions()
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    options.log_severity_level = 3
    return ort_session(path, options, device)


def check_model(device='auto'):
    path = model_file()
    if not path.is_file():
        raise FileNotFoundError(f'找不到音高模型 / Pitch model missing: {path}')
    return _load_session(path, path.stat().st_mtime_ns, device)


def _channel_mix(stream):
    if stream.channels == 1:
        return None
    # A straight mean of an anti-phase stereo stem can be exactly silent. Use
    # one fixed downmix throughout the file, estimated from distributed probes.
    energies = np.zeros(stream.channels, dtype=np.float64)
    sum_energy = 0.
    span = min(stream.frames, max(1024, stream.samplerate // 3))
    count = min(16, 1 + stream.frames // max(1, span))
    for pos in np.linspace(0, stream.frames - span, count, dtype=np.int64):
        stream.seek(int(pos))
        block = stream.read(span, dtype='float32', always_2d=True)
        energies += (block.astype('float64') ** 2).sum(axis=0)
        mixed = block.mean(axis=1, dtype='float64')
        sum_energy += np.dot(mixed, mixed)
    stream.seek(0)
    if sum_energy < .08 * energies.max():
        return int(energies.argmax())
    return None


def _load_audio(wav):
    import soxr

    with sf.SoundFile(str(wav)) as stream:
        if not stream.frames or stream.samplerate <= 0:
            raise ValueError('音频为空 / Empty audio file')
        duration = stream.frames / stream.samplerate
        channel = _channel_mix(stream)
        rate = stream.samplerate
        total = max(1, math.ceil(stream.frames * RATE / rate))
        audio = np.zeros(total + 1, dtype='float32')
        resampler = None if rate == RATE else soxr.ResampleStream(rate, RATE, 1, dtype='float32', quality='HQ')
        at = 0
        while stream.tell() < stream.frames:
            data = stream.read(65536, dtype='float32', always_2d=True)
            if not np.isfinite(data).all():
                raise ValueError('音频含有非有限采样值 / Nonfinite audio samples')
            if channel is not None:
                mono = data[:, channel]
            elif stream.channels == 1:
                mono = data[:, 0]
            else:
                mono = data.mean(axis=1)
            if resampler is not None:
                mono = resampler.resample_chunk(np.ascontiguousarray(mono), last=stream.tell() == stream.frames)
            audio[at:at + len(mono)] = mono
            at += len(mono)
        return audio[:max(1, at)], duration


def _predict(audio, on_progress, device):
    session = check_model(device)
    provider = session.get_providers()[0]
    reported_frame = 0
    frame_count = (len(audio) + HOP - 1) // HOP
    notes = np.empty((frame_count, KEYS), dtype='float32')
    starts = np.empty_like(notes)
    frame = 0
    names = ['StatefulPartitionedCall:1', 'StatefulPartitionedCall:2']
    input_name = 'serving_default_input_2:0'
    while frame < frame_count:
        # The neural window has 172 output rows but only 43844 input samples.
        # Stepping by an integer number of hops and discarding the margins
        # prevents the repeating timing error that concatenating windows causes.
        pos = (frame - GUARD) * HOP
        block = np.zeros((1, WINDOW, 1), dtype='float32')
        left, right = max(0, pos), min(len(audio), pos + WINDOW)
        block[0, left - pos:right - pos, 0] = audio[left:right]
        try:
            note, onset = session.run(names, {input_name: block})
        except Exception as error:
            if provider == 'CPUExecutionProvider':
                raise
            if device != 'auto':
                raise RuntimeError(f'GPU 音高推理失败，请选择 CPU / GPU pitch inference failed; select CPU ({provider}): {error}') from error
            session = check_model('cpu')
            provider = session.get_providers()[0]
            frame = 0
            continue
        step = min(CORE, frame_count - frame)
        notes[frame:frame + step] = note[0, GUARD:GUARD + step]
        starts[frame:frame + step] = onset[0, GUARD:GUARD + step]
        frame += step
        if on_progress is not None and frame > reported_frame:
            reported_frame = frame
            on_progress(.08 + .54 * frame / frame_count)
    return notes, starts, provider


def _ensemble(audio, notes, starts, device, progress):
    """Two nearby transpositions check weak polyphonic notes across filter bands."""
    import soxr
    total = len(notes)
    providers = []
    weights = np.ones(KEYS, dtype='float32')
    for position, semitones in enumerate((-2, 2)):
        ratio = 2 ** (semitones / 12)
        transposed = soxr.resample(audio, RATE * ratio, RATE, quality='HQ')
        callback = (lambda x: progress(.84 + .07 * (position + (x - .08) / .54))) if progress else None
        note, onset, provider = _predict(transposed, callback, device)
        providers.append(provider)
        lo, hi = max(0, -semitones), min(KEYS, KEYS - semitones)
        for begin in range(0, total, 2048):
            end = min(total, begin + 2048)
            axis = np.minimum(np.arange(begin, end) / ratio, len(note) - 1)
            left = axis.astype(np.int64)
            right = np.minimum(left + 1, len(note) - 1)
            mix = (axis - left).astype('float32')[:, None]
            for target, source in ((notes, note), (starts, onset)):
                target[begin:end, lo:hi] += ((1 - mix) * source[left, lo + semitones:hi + semitones] +
                                             mix * source[right, lo + semitones:hi + semitones])
        weights[lo:hi] += 1.
    notes /= weights
    starts /= weights
    return providers


def transcribe_profiles(wav, *, progress=None, device='auto', sensitivity=.6, algorithms=('auto','polyphonic','bass','piano')):
    """Return source-local notes and an 88-by-frame independent activation matrix.

    first_seconds is the centre of the first frame; pitch row zero is MIDI 21.
    Durations are measured against the unresampled file, including leading silence.
    """
    from independent_pitch_decode import acoustic_features, decode, _isolated_bass
    import independent_pitch_keys as keys

    if not 0 <= sensitivity <= 1 or not algorithms or set(algorithms)-{'auto','polyphonic','bass','piano'}:
        raise ValueError('Invalid QQ Daddy recognition settings')
    offset = sensitivity - .6
    audio, duration = _load_audio(wav)
    if progress is not None:
        progress(.08)
    part = (lambda x: progress(.08 + (x - .08) * .46)) if progress is not None else None
    notes, starts, provider = _predict(audio, part, device)
    evidence = acoustic_features(audio, len(notes), part)
    band, _, rms, periodic, _ = evidence
    auto_bass = 'auto' in algorithms and _isolated_bass(notes, band, rms, periodic)
    later = (lambda x: progress(.48 + .35 * x)) if progress is not None else None
    specialized, key_provider = keys.analyze(audio, RATE, device, later)
    concert, confidence = keys.events(specialized, duration, offset)
    automatic = 'bass' if auto_bass else 'polyphonic'
    if 'auto' in algorithms and not auto_bass and keys.concert_track(concert,confidence,notes,starts,FRAME_SECONDS):
        automatic = 'piano'
    needed = {automatic if key=='auto' else key for key in algorithms}
    results = {}
    providers = [provider,key_provider]

    def result(events,profile,matrix,devices):
        return dict(notes=events, activations=np.ascontiguousarray(matrix.T,dtype='<f4'),
                    frame_seconds=FRAME_SECONDS,first_seconds=0.,engine=ENGINE_ID,
                    model_sha256=MODEL_SHA256,piano_model_sha256=keys.MODEL_SHA256,
                    provider=' + '.join(dict.fromkeys(devices)),profile=profile)

    if 'piano' in needed:
        activity = np.empty_like(notes)
        for begin in range(0,len(notes),2048):
            end = min(len(notes),begin+2048)
            samples = np.minimum(np.arange(begin,end)*(100*FRAME_SECONDS),len(specialized[2])-1)
            a = samples.astype(np.int64)
            b = np.minimum(a+1,len(specialized[2])-1)
            fraction = (samples-a).astype('float32')[:,None]
            activity[begin:end]=(1-fraction)*specialized[2][a]+fraction*specialized[2][b]
        results['piano']=result(concert,'concert',activity,providers)
        del activity
    del specialized
    # The ensemble below mutates its buffers. Decode the bass from the original activations first.
    if 'bass' in needed:
        events,profile=keys.combine(decode(notes,starts,evidence,duration,bass=True,offset=offset),concert,confidence,True)
        results['bass']=result(events,profile,notes,providers)
    if 'polyphonic' in needed:
        if np.any(notes>=.29):
            providers.extend(_ensemble(audio,notes,starts,device,progress))
        events,profile=keys.combine(decode(notes,starts,evidence,duration,bass=False,offset=offset),concert,confidence,False)
        results['polyphonic']=result(events,profile,notes,providers)
    if 'auto' in algorithms: results['auto']=results[automatic]
    if progress is not None: progress(1.)
    return {key:results[key] for key in algorithms}


def transcribe_audio(wav, *, progress=None, device='auto', sensitivity=.6, algorithm='auto'):
    return transcribe_profiles(wav,progress=progress,device=device,sensitivity=sensitivity,
                               algorithms=(algorithm,))[algorithm]
