"""Offline MDX23C drum separation with bounded memory and original-rate WAV output."""
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from functools import lru_cache
from itertools import chain, repeat
from stem_output import check_cancelled, publish
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import soundfile as sf


STEMS = ('Kick', 'Snare', 'Toms', 'Hi-hat', 'Cymbals')
SIX_STEMS = (*STEMS[:4], 'Ride', 'Crash')


def output_stems(model, layout='native'):
    if model not in MODELS or layout not in ('native', 'five'):
        raise ValueError('Invalid drum model or layout')
    return SIX_STEMS if model == 'mdx6' and layout == 'native' else STEMS


RATE = 44100
FFT = 2048
HOP = 512
BINS = 1024
OVERLAP = 4


@dataclass(frozen=True)
class DrumModel:
    directory: str
    path_variable: str
    frames: int
    targets: tuple
    checkpoint: str

    @property
    def chunk(self):
        return (self.frames - 1) * HOP


MODELS = {
    'mdx5': DrumModel('DrumSep5', 'QQ_DADDY_DRUM_MODEL', 512, ('kick', 'snare', 'toms', 'hh', 'cymbals'),
                      '1f8e636fb674b88a52c8399fde9a4ebe2b72b065ca07eed4e03ab1c9f0bfb2e0'),
    'mdx6': DrumModel('DrumSep6', 'QQ_DADDY_DRUM6_MODEL', 256, ('kick', 'snare', 'toms', 'hh', 'ride', 'crash'),
                      'd2a4aa53eb584d21eead358a4e66d1882ad182911be018f052b5da73be9096d0'),
}

# torch.hann_window defaults to a periodic window. Edge normalization matches
# torch.istft(center=True), including the first and last half-window.
_WINDOW = np.hanning(FFT + 1)[:-1].astype(np.float32)


@lru_cache(maxsize=2)
def _inverse_energy(chunk):
    energy = np.zeros(chunk + FFT, dtype=np.float32)
    for offset in range(0, chunk + 1, HOP):
        energy[offset:offset + FFT] += _WINDOW ** 2
    return 1.0 / energy[FFT // 2:-FFT // 2]


def _model_path(spec):
    override = os.environ.get(spec.path_variable)
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
    path = Path(override) if override else root / 'Models' / spec.directory / 'drumsep.onnx'
    if not path.is_file():
        raise FileNotFoundError(f'找不到鼓分轨模型 / Drum separation model missing: {path}')
    return path


def _session(path, spec, cpu_only=False, *, device='auto'):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.intra_op_num_threads = min(8, os.cpu_count() or 1)
    options.log_severity_level = 3
    from inference_device import ort_session
    session = ort_session(path, options, 'cpu' if cpu_only else device)
    meta = session.get_modelmeta().custom_metadata_map
    if (meta.get('source_sha256') != spec.checkpoint or meta.get('targets') != ','.join(spec.targets)
        or [(x.name, x.shape, x.type) for x in session.get_inputs()]
        != [('spectrum', [1, 4, BINS, spec.frames], 'tensor(float)')]
        or [(x.name, x.shape, x.type) for x in session.get_outputs()]
        != [('stems', [1, len(spec.targets), 4, BINS, spec.frames], 'tensor(float)')]):
        raise ValueError('鼓组模型与此版本不匹配 / Unexpected drum model')
    return session


def _spectrum(audio):
    padded = np.pad(audio.T, ((0, 0), (FFT // 2, FFT // 2)), mode='reflect')
    windows = np.lib.stride_tricks.sliding_window_view(padded, FFT, axis=-1)[:, ::HOP]
    values = np.fft.rfft(windows * _WINDOW, axis=-1)[:, :, :BINS].transpose(0, 2, 1)
    out = np.empty((1, 4, BINS, values.shape[-1]), dtype=np.float32)
    out[0, 0::2] = values.real
    out[0, 1::2] = values.imag
    return out


def _waveforms(spectra, output_count=None):
    """Return time × stem × channel, in the model's original target order."""
    output_count = len(spectra) if output_count is None else output_count
    frame_count = spectra.shape[-1]
    chunk = (frame_count - 1) * HOP
    result = np.empty((chunk, output_count, 2), dtype=np.float32)
    values = np.zeros((2, frame_count, BINS + 1), dtype=np.complex64)
    for stem in range(output_count):
        target = spectra[stem]
        if stem == 4 and len(spectra) == 6 and output_count == 5:
            # iSTFT is linear: preserve ride and crash at their predicted gains.
            target = target + spectra[5]
        values[:, :, :BINS].real = target[0::2].transpose(0, 2, 1)
        values[:, :, :BINS].imag = target[1::2].transpose(0, 2, 1)
        frames = np.fft.irfft(values, n=FFT, axis=-1).astype(np.float32)
        frames *= _WINDOW
        wave = np.zeros((2, chunk + FFT), dtype=np.float32)
        phases = FFT // HOP
        for phase in range(phases):
            spans = frames[:, phase::phases].reshape(2, -1)
            offset = phase * HOP
            wave[:, offset:offset + spans.shape[1]] += spans
        result[:, stem] = (wave[:, FFT // 2:-FFT // 2] * _inverse_energy(chunk)).T
    return result


def _input_hops(stream, step):
    import soxr

    resampler = (soxr.ResampleStream(stream.samplerate, RATE, stream.channels)
                 if stream.samplerate != RATE else None)
    pending = np.empty((step, 2), dtype=np.float32)
    filled = 0
    while stream.tell() < stream.frames:
        block = stream.read(65536, dtype='float32', always_2d=True)
        if not len(block) or not np.isfinite(block).all():
            raise ValueError('音频损坏或存在非有限值 / Invalid audio samples')
        if resampler:
            block = resampler.resample_chunk(block, last=stream.tell() == stream.frames)
            block = block.reshape(-1, stream.channels)
        at = 0
        while at < len(block):
            count = min(step - filled, len(block) - at)
            pending[filled:filled + count] = block[at:at + count]
            filled += count
            at += count
            if filled == step:
                yield pending
                filled = 0
    if filled:
        yield pending[:filled]


def _digital_silence(stream, cancel=None):
    leading = 0
    for block in stream.blocks(blocksize=65536, dtype='float32', always_2d=True):
        check_cancelled(cancel)
        active = np.flatnonzero(np.any(block != 0, axis=1))
        if len(active):
            leading += int(active[0])
            break
        leading += len(block)
    stream.seek(0)
    return leading


def _separate_stream(stream, outputs, session, model_path, spec, progress, cancel=None, device='auto'):
    import soxr
    from onnxruntime.capi.onnxruntime_pybind11_state import EPFail, Fail, RuntimeException

    leading = _digital_silence(stream, cancel)
    written = 0
    channels = stream.channels
    resampler = (soxr.ResampleStream(RATE, stream.samplerate, len(outputs) * channels)
                 if stream.samplerate != RATE else None)

    def write(block):
        nonlocal written
        check_cancelled(cancel)
        count = min(len(block), stream.frames - written)
        if count == 0:
            return
        restored = block[:count].reshape(count, len(outputs), channels)
        if not np.isfinite(restored).all():
            raise ValueError('鼓组模型输出存在非有限值 / Non-finite drum output')
        if written < leading:
            restored[:min(count, leading - written)] = 0
        for index, dest in enumerate(outputs):
            dest.write(restored[:, index])
        written += count
        progress(written / stream.frames * 0.99)

    chunk = spec.chunk
    step = chunk // OVERLAP
    window = np.zeros((chunk, 2), dtype=np.float32)
    accumulated = np.zeros((chunk, len(outputs), 2), dtype=np.float32)
    counts = deque()
    for hop in chain(_input_hops(stream, step), repeat(np.empty((0, 2), dtype=np.float32), OVERLAP - 1)):
        check_cancelled(cancel)
        window[:-step] = window[step:]
        window[-step:] = 0
        window[chunk - step:chunk - step + len(hop)] = hop
        counts.append(len(hop))
        if np.any(window):
            spectrum = _spectrum(window)
            try:
                prediction = session.run(['stems'], {'spectrum': spectrum})[0]
            except (EPFail, Fail, RuntimeException):
                check_cancelled(cancel)
                if device != 'auto' or session.get_providers()[0] == 'CPUExecutionProvider':
                    raise
                session = _session(model_path, spec, cpu_only=True)
                prediction = session.run(['stems'], {'spectrum': spectrum})[0]
            check_cancelled(cancel)
            accumulated += _waveforms(prediction[0], len(outputs))
        if len(counts) == OVERLAP:
            count = counts.popleft()
            block = accumulated[:count] / OVERLAP
            block = block if channels == 2 else block.mean(axis=2, keepdims=True)
            block = block.reshape(count, len(outputs) * channels)
            write(resampler.resample_chunk(block) if resampler else block)
        accumulated[:-step] = accumulated[step:]
        accumulated[-step:] = 0

    if resampler:
        # Rounding a short source to the model rate can leave a fraction of a
        # model sample. Flush with a zero guard and write exactly the input frame count.
        write(resampler.resample_chunk(np.zeros((2, len(outputs) * channels), np.float32), last=True))
    if written != stream.frames:
        raise ValueError(f'鼓分轨长度校验失败 / Stem frame count: {written} / {stream.frames}')
    return session.get_providers()[0], leading


def separate_drums(source: Path, progress=lambda fraction: None, *, model='mdx5', layout='native', device='auto', cancel=None, output_parent=None):
    if model not in MODELS:
        raise ValueError('请选择 mdx5 或 mdx6 / Select mdx5 or mdx6')
    source = Path(source).expanduser()
    try:
        source = source.resolve(strict=True)
    except PermissionError:
        # Windows can grant file access without directory-list access to all ancestors.
        # SoundFile below still opens and validates the actual input file.
        source = Path(os.path.abspath(source))
    stems = output_stems(model, layout)
    parent = Path(output_parent).expanduser().resolve(strict=True) if output_parent else source.parent
    if not parent.is_dir():
        raise NotADirectoryError(parent)
    spec = MODELS[model]
    check_cancelled(cancel)
    model_path = _model_path(spec)
    progress(0.0)
    session = _session(model_path, spec, device=device)
    check_cancelled(cancel)
    with sf.SoundFile(str(source)) as stream:
        rate, frames, channels = stream.samplerate, stream.frames, stream.channels
        if channels not in (1, 2) or frames <= 0:
            raise ValueError('请选择非空的单声道或立体声音频 / Select a non-empty mono or stereo file')
        with tempfile.TemporaryDirectory(dir=parent, prefix='.qq-drum-') as scratch:
            staged = Path(scratch) / 'stems'
            staged.mkdir()
            fmt = 'RF64' if frames * channels * 4 >= 2**32 - 4096 else 'WAV'
            with ExitStack() as stack:
                outputs = [stack.enter_context(sf.SoundFile(str(staged / (stem + '.wav')), 'w',
                            rate, channels, format=fmt, subtype='FLOAT')) for stem in stems]
                provider, leading = _separate_stream(stream, outputs, session, model_path, spec, progress, cancel, device)
            for stem in stems:
                info = sf.info(str(staged / (stem + '.wav')))
                if (info.frames, info.samplerate, info.channels) != (frames, rate, channels):
                    raise ValueError(f'分轨校验失败 / Incorrect saved drum stem: {stem}')
            target = publish(staged, source, parent, cancel)
    progress(1.0)
    return dict(output_dir=str(target), stems={stem: str(target / (stem + '.wav')) for stem in stems},
                sample_rate=rate, frames=frames, channels=channels, leading_silent_frames=leading,
                provider=provider, model=model, layout=layout, trained_targets=list(spec.targets))
