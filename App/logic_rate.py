"""Frame-exact source boundaries for new Steinberg copies of Logic arrangements."""
from pathlib import Path
import hashlib
import logic_project as lp

RATES = (44100, 48000, 88200, 96000, 192000)


def frame(value, source, target):
    lp.need(type(value) is int and value >= 0 and source in RATES and target in RATES,
            'Invalid Logic sample boundary')
    return (2 * value * target + source) // (2 * source)


def bounds(event, target):
    """Round both ends on the source timeline. Never round a length independently."""
    source = event['sample_rate']
    a, n = event['source_frame'], event['frames']
    begin = frame(a, source, target)
    end = frame(a + n, source, target)
    lp.need(end > begin, '音频片段换算后不足一个采样点。请保留原工程并核实剪口。')
    return begin, end


def project_clock(path):
    from native_inventory import read_project_timing
    rate = read_project_timing(Path(path), include_map=True)['sample_rate']
    lp.need(rate in RATES, '未能确认目标工程的采样率。')
    return int(rate)


def render(src, rate, dest=None):
    """One continuous VHQ pass, including unused tails. Recompute without a file for comparison."""
    import numpy as np
    import soundfile as sf
    import soxr
    from contextlib import nullcontext
    from logic_media import stamp, payload
    before = stamp(src)
    source_pcm = hashlib.sha256()
    rendered = hashlib.sha256()
    count = 0
    with sf.SoundFile(str(src)) as f:
        original, channels = f.samplerate, f.channels
        lp.need(channels in (1, 2) and original != rate and
                f.subtype in ('PCM_16', 'PCM_24', 'PCM_32', 'FLOAT'), 'Invalid Logic media format')
        total = f.frames
        expected = frame(total, original, rate)
        lp.need(expected > 0 and expected * channels * 4 < 2**32 - 4096, '转换后超出 WAV 容量。')
        converter = soxr.ResampleStream(original, rate, channels, dtype='float32', quality='VHQ')
        with (sf.SoundFile(str(dest), 'x', rate, channels, format='WAV', subtype='FLOAT')
              if dest is not None else nullcontext()) as target:
            while f.tell() < f.frames:
                x = f.read(min(65536, f.frames - f.tell()), dtype='float32', always_2d=True)
                lp.need(len(x) and np.isfinite(x).all(), 'Invalid source audio')
                source_pcm.update(x.astype('<f4', copy=False).tobytes())
                y = converter.resample_chunk(x, last=f.tell() == f.frames)
                lp.need(np.isfinite(y).all(), 'Invalid converted audio')
                if len(y):
                    rendered.update(y.astype('<f4', copy=False).tobytes())
                    if target is not None:
                        target.write(y)
                    count += len(y)
    lp.need(before == stamp(src) and count == expected, '音频已变化或重采样帧数与预期不一致。')
    signature = (rate, channels, count, 'FLOAT', rendered.digest())
    if dest is not None:
        lp.need(payload(dest, {}) == signature, '转换后的 WAV 内容回读不符。')
    return signature, dict(source_rate=original, target_rate=rate, channels=channels, source_frames=total,
                           target_frames=count, source_float32_sha256=source_pcm.hexdigest(),
                           target_pcm_sha256=rendered.hexdigest(), method='soxr_vhq_float32')
