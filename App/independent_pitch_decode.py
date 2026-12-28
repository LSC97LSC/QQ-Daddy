"""Source-time note decoding and acoustic validation for QQ Daddy."""
import numpy as np

from independent_pitch import FRAME_SECONDS, HOP, KEYS, LOWEST_KEY, RATE


def _frequency_lookup(size):
    keys = np.arange(LOWEST_KEY, LOWEST_KEY + KEYS)
    bins = 440 * (2 ** ((keys[:, None] + np.array([-.25, 0., .25]) - 69) / 12)) * size / RATE
    lower = bins.astype(int)
    return lower, (bins - lower).astype('float32')


def _pitch_energy(frames, window, lookup):
    size = 8192 if len(window) == 4096 else 4096
    magnitude = np.abs(np.fft.rfft(frames * window, n=size, axis=1)).astype('float32')
    lo, frac = lookup
    interpolated = magnitude[:, lo] * (1 - frac) + magnitude[:, lo + 1] * frac
    return interpolated.max(axis=2)


def _periods():
    keys = np.arange(LOWEST_KEY, LOWEST_KEY + 64)
    delays = RATE / (440 * 2 ** ((keys[:, None] + np.array([-.25, 0., .25]) - 69) / 12))
    lower = delays.astype(int)
    return lower, (delays - lower).astype('float32')


def _periodicity(frames, lookup):
    """Normalized lag correlation; independent of partial balance and loudness."""
    x = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(x, n=4096, axis=1)
    corr = np.fft.irfft(np.abs(spectrum) ** 2, n=4096, axis=1)
    power = np.pad(np.cumsum(x.astype('float64') ** 2, axis=1), ((0, 0), (1, 0)))
    lag, frac = lookup
    def at(index):
        norm = np.sqrt(np.maximum(1e-15, power[:, frames.shape[1] - index] *
                                   (power[:, -1, None, None] - power[:, index])))
        return corr[:, index] / norm
    return np.maximum(0., ((1 - frac) * at(lag) + frac * at(lag + 1)).max(axis=2))


def acoustic_features(audio, count, progress=None):
    """Compute pitch envelopes without allocating a whole-song spectrogram."""
    from numpy.lib.stride_tricks import sliding_window_view

    padded = np.pad(audio, (2048, 2048))
    windows = sliding_window_view(padded, 4096)[::HOP]
    long_hann = np.hanning(4096).astype('float32')
    short_hann = np.hanning(1024).astype('float32')
    long_hann *= 2 / long_hann.sum()
    short_hann *= 2 / short_hann.sum()
    long_bins, short_bins = _frequency_lookup(8192), _frequency_lookup(4096)
    band = np.empty((count, KEYS), dtype='float32')
    attack = np.empty_like(band)
    rms = np.empty(count, dtype='float32')
    periodic = np.empty((count, 64), dtype='float32')
    flux = np.empty(count, dtype='float32')
    last = None
    short_window = np.hanning(512).astype('float32')
    lag_lookup = _periods()
    for start in range(0, count, 96):
        end = min(start + 96, count)
        frames = windows[start:end]
        band[start:end] = _pitch_energy(frames, long_hann, long_bins)
        attack[start:end] = _pitch_energy(frames[:, 1536:2560], short_hann, short_bins)
        periodic[start:end] = _periodicity(frames[:, 1024:3072], lag_lookup)
        # Positive short-window spectral flux places percussive articulations
        # independently of the longer pitch-estimation window.
        spectra = np.abs(np.fft.rfft(frames[:, 1792:2304] * short_window, axis=1))[:, 4:180]
        loudness = np.log1p(12 * spectra)
        novelty = np.maximum(0., np.diff(loudness, axis=0, prepend=(
            np.zeros_like(loudness[:1]) if last is None else last)))
        flux[start:end] = novelty.mean(axis=1)
        last = loudness[-1:].copy()
        centre = frames[:, 1920:2176]
        rms[start:end] = np.sqrt(np.mean(centre * centre, axis=1))
        if progress is not None:
            progress(.62 + .3 * end / count)
    return band, attack, rms, periodic, flux


def _regions(mask):
    edges = np.flatnonzero(np.diff(mask.astype('int8'), prepend=0, append=0))
    return zip(edges[::2], edges[1::2])


def _anchor_attack(approx, stop, signal, rms, silent):
    n = len(signal)
    lo, hi = max(0, approx - 5), min(n, stop, approx + 10)
    if hi - lo < 2:
        return approx
    silent_ends = np.flatnonzero(silent[lo:hi - 1] & ~silent[lo + 1:hi]) + lo + 1
    if len(silent_ends):
        nearest = silent_ends[np.argmin(np.abs(silent_ends - approx))]
        if abs(nearest - approx) <= 5 and (
                max(signal[nearest:min(hi, nearest + 2)]) >= .18 * np.max(signal[lo:hi])):
            return int(nearest)
    levels = signal[lo:hi]
    floor = float(np.min(levels[:max(1, min(len(levels), approx - lo + 2))]))
    peak = float(np.max(levels))
    if peak - floor < max(1e-7, .25 * peak):
        return approx
    rising = np.flatnonzero(levels > floor + .26 * (peak - floor))
    if len(rising):
        return int(lo + rising[0])
    return approx


def _anchor_release(approx, begin, signal, silent):
    n = len(signal)
    lo, hi = max(begin + 1, approx - 8), min(n, approx + 8)
    if hi <= lo:
        return approx
    silent_starts = np.flatnonzero(~silent[max(0, lo - 1):hi - 1] & silent[lo:hi]) + lo
    if len(silent_starts):
        nearest = silent_starts[np.argmin(np.abs(silent_starts - approx))]
        if abs(nearest - approx) <= 6:
            return int(nearest)
    levels = signal[lo:hi]
    before = signal[max(begin, lo - 6):max(begin + 1, lo + 1)]
    peak = float(np.max(before))
    floor = float(np.min(levels))
    if floor > .45 * peak or peak < 1e-7:
        return approx
    falling = np.flatnonzero(levels <= floor + .12 * (peak - floor))
    if len(falling):
        return int(lo + falling[0])
    return approx


def _restarts(a, b, starts, envelope):
    if b - a < 11:
        return []
    result = []
    for i in np.flatnonzero((starts[a + 4:b - 3] >= .47) &
                             (starts[a + 4:b - 3] >= starts[a + 3:b - 4]) &
                             (starts[a + 4:b - 3] > starts[a + 5:b - 2])) + a + 4:
        if i - (result[-1] if result else a) < 6:
            continue
        look = envelope[max(a, i - 3):min(b, i + 5)]
        following = float(np.max(look))
        preceding = float(np.min(envelope[max(a, i - 6):i]))
        # A neural onset can reappear during vibrato or at the end of a note.
        if following > max(2e-6, 1.38 * preceding):
            result.append(int(i))
    return result


def _peak_candidates(neural, onsets, band, quick, rms, silent, offset):
    initial = []
    floor = max(2e-7, float(rms.max()) * 7e-5)
    count = len(neural)
    for key in range(KEYS):
        frames, strikes = neural[:, key], onsets[:, key]
        peaks = np.flatnonzero((strikes[1:-1] >= strikes[:-2]) & (strikes[1:-1] > strikes[2:]) &
                               (strikes[1:-1] > .37 + .38 * offset)) + 1
        if frames[0] >= .55 + .4 * offset and not silent[0]:
            peaks = np.r_[0, peaks]
        picked = []
        for i in peaks:
            peak = float(np.max(frames[i:min(count, i + 9)]))
            onset = float(strikes[i])
            prior = band[max(0, i - 7):max(1, i - 2), key]
            post = band[i:min(count, i + 7), key]
            rise = np.log2((float(np.median(post)) + 1e-7) / (float(np.median(prior)) + 1e-7))
            confidence = .63 * onset + .37 * peak + .052 * np.clip(rise, -2., 2.25)
            if peak < .29 + .28 * offset or confidence < .69 + .55 * offset:
                continue
            if picked and i - picked[-1] < 8:
                earlier = picked[-1]
                envelope = quick[max(0, earlier - 2):min(count, i + 5), key]
                between = quick[earlier:i + 1, key]
                valley = (len(between) >= 5 and min(between[1:-1]) <
                          .65 * min(between[0], between[-1]))
                if not valley:
                    attack_frame = max(0, earlier - 2) + int(np.argmax(np.diff(envelope, prepend=envelope[0])))
                    if abs(i - attack_frame) - strikes[i] < abs(earlier - attack_frame) - strikes[earlier]:
                        picked[-1] = i
                    continue
            picked.append(i)
        for idx, i in enumerate(picked):
            following = picked[idx + 1] if idx + 1 < len(picked) else count
            j = min(following - 1, i + 3)
            head = np.maximum(frames[i:min(count, i + 13)], 0)
            peak = float(np.max(head))
            sustain = max(.29, .5 * peak)
            while j < following and (frames[j] > sustain or (j + 1 < following and frames[j + 1] > sustain)):
                j += 1
            if j - i < 3 or np.all(silent[i:j]):
                continue
            first = _anchor_attack(i, j, quick[:, key], rms, silent)
            # The network's trained onset head localizes attacks independently
            # of the sustain threshold. Only move it inside this small window.
            boundary = np.any(silent[max(0, i - 6):min(count, i + 2)])
            begin = first if boundary else max(i - 1, min(i + 2, first))
            end = min(following, _anchor_release(j, begin, quick[:, key], silent))
            if end - begin < 3:
                continue
            level = float(np.percentile(band[begin:end, key], 75))
            if level > floor:
                initial.append([key, begin, end, peak, level])
    return initial


def _separate_octave_onset(key, parent, lo, hi, band, onsets):
    """Detect a new note over an already sounding harmonic of the same pitch."""
    amp = band[lo:hi, parent]
    ratio = band[lo:hi, key] / np.maximum(amp, 1e-7)
    values = onsets[lo:hi, key]
    for i in range(5, len(ratio) - 5):
        if values[i] < .44 or values[i] < values[i-1] or values[i] <= values[i+1]:
            continue
        before = float(np.median(ratio[max(0, i - 7):i - 2]))
        after = float(np.median(ratio[i + 3:min(len(ratio), i + 11)]))
        change = abs(after - before)
        if change < max(.027, .10 * before):
            continue
        # Independent partials can add or cancel depending on their phase.
        # Wait for the changed envelope to return close to its earlier ratio.
        shifted = np.abs(ratio - before) > max(.014, .30 * change)
        returns = np.flatnonzero(~shifted[i + 5:])
        stop = i + 5 + int(returns[0]) if len(returns) else len(ratio)
        if stop - i >= 5:
            residual = change * float(np.median(amp[i:stop]))
            return lo + i + 1, min(hi, lo + stop + 1), residual
    return None


def _harmonic_filter(candidates, band, starts):
    by_key, retained = {}, []
    for candidate in sorted(candidates, key=lambda x: (x[0], x[1])):
        key, begin, end, peak, level = candidate
        redundant = False
        for distance in (12, 19, 24, 28, 31, 36):
            parent = key - distance
            for lower in by_key.get(parent, ()):
                _, a, b, lower_peak, _ = lower
                left, right = max(a, begin), min(b, end)
                if right - left < .78 * (end - begin):
                    continue
                lo, hi = left + 3, right - 3
                if hi - lo < 3:
                    continue
                relative = band[lo:hi, key] / np.maximum(band[lo:hi, parent], 1e-7)
                ratio = float(np.median(relative))
                if ratio > .75 or (peak > .81 and peak > lower_peak - .075 and ratio > .34):
                    continue
                if begin - a > 7:
                    prior = band[begin - 4:begin - 1, key]
                    post = band[begin + 1:min(end, begin + 6), key]
                    if peak >= .7 or float(np.median(post)) > 1.17 * float(np.median(prior)):
                        continue
                independent = _separate_octave_onset(key, parent, max(a, min(left, begin - 12)) + 2,
                                                     right - 1, band, starts)
                if independent:
                    candidate[1], candidate[2], residual = independent
                    candidate[4] = min(level, max(2e-6, residual))
                else:
                    redundant = True
                break
            if redundant or candidate[1] != begin:
                break
        if not redundant:
            by_key.setdefault(key, []).append(candidate)
            retained.append(candidate)
    return retained


def _sustained_strings(notes, neural, onsets, band):
    if len(notes) < 6:
        return notes
    ordered = sorted(notes, key=lambda e: e[1])
    times = np.array([e[1] for e in ordered])
    sizes = np.searchsorted(times, times + 4) - np.searchsorted(times, times - 3)
    if np.mean(sizes > 1) > .67:
        return notes
    kept, last = [], {}
    for event in ordered:
        key, t, end, _, _ = event
        prior = last.get(key)
        if prior is not None and t - prior[2] <= 6 and t >= 6:
            ongoing = float(np.median(neural[t-7:t-2, key])) if t >= 7 else 0.
            attack = float(np.max(onsets[max(0, t-3):t+4, key]))
            before = float(np.median(band[max(0, t-8):t-3, key]))
            after = float(np.median(band[t:t+6, key]))
            if ongoing > .42 and attack < .835 and after < 3.4 * max(1e-7, before):
                prior[2] = max(prior[2], end)
                continue
        last[key] = event
        kept.append(event)
    return kept


def _strummed_voices(notes, proposed, neural, onsets, band):
    # Multiple takes of the same voicing inside the current clip supply a
    # timbre-specific prior. A new string still needs its own audible attack.
    groups = []
    for event in sorted(notes, key=lambda item: item[1]):
        if not groups or event[1] - groups[-1][0] > 4:
            groups.append([event[1], {}])
        groups[-1][1][event[0]] = event
    if len(groups) < 3:
        return notes
    repeated = {}
    for center, pitches in groups:
        for key in pitches:
            repeated[key] = repeated.get(key, 0) + 1
    additions = []
    for index, (center, pitches) in enumerate(groups):
        if not pitches:
            continue
        neighbors = {}
        for j in range(max(0, index - 5), min(len(groups), index + 6)):
            t, chord = groups[j]
            if j == index or abs(t - center) > 115 or not (pitches.keys() & chord.keys()):
                continue
            for key in chord.keys() - pitches.keys():
                neighbors[key] = neighbors.get(key, 0) + 1
        for key, support in neighbors.items():
            if support < 2 or repeated.get(key, 0) < 2:
                continue
            lower, upper = max(0, center - 4), min(len(onsets), center + 5)
            t = lower + int(np.argmax(onsets[lower:upper, key]))
            onset = float(onsets[t, key])
            if onset < .38 or (t and onsets[t - 1, key] > onset):
                continue
            head = neural[t:min(len(neural), t + 8), key]
            peak = float(head.max())
            before = float(np.median(band[max(0, t - 6):max(1, t - 2), key]))
            after = float(np.median(band[t:min(len(band), t + 6), key]))
            if peak < .16 or (after < 1.20 * before and onset < .64):
                continue
            local = [event for event in proposed.get(key, ()) if abs(event[1] - t) <= 4]
            if local:
                event = min(local, key=lambda x: abs(x[1] - t))
            else:
                stop = t + 3
                limit = min(len(neural), t + max(6, int(np.median([n[2] - n[1] for n in pitches.values()])) + 5))
                while stop < limit and neural[stop, key] >= .48 * peak:
                    stop += 1
                event = [key, t, min(len(neural), stop), peak, after]
            if event[2] - event[1] >= 3 and event[4] > 1e-6:
                additions.append(event)
    return notes + additions


def _isolated_bass(neural, band, rms, periodic):
    # Use the specialist only on high-periodicity low-register stems. Checking
    # for significant unrelated notes protects bowed chords and full mixes.
    sample = np.flatnonzero((rms > .014 * rms.max()) & (neural.max(axis=1) > .36))
    if len(sample) < 5:
        return False
    sample = sample[::max(1, (len(sample) + 1535) // 1536)]
    amplitude = band[sample]
    norm = amplitude[:, :64] / np.maximum(1e-7, amplitude.max(axis=1, keepdims=True))
    scores = .49 * periodic[sample] + .34 * neural[sample, :64] + .17 * np.sqrt(norm)
    fundamental = scores.argmax(axis=1)
    if np.mean(fundamental + LOWEST_KEY < 50) < .86:
        return False
    confidence = periodic[sample, fundamental]
    if np.median(confidence) < .83:
        return False
    intervals = np.arange(KEYS)[None, :] - fundamental[:, None]
    other = np.ones(intervals.shape, dtype=bool)
    for harmonic in (0, 12, 19, 24, 28, 31, 34, 36, 38, 40, 42, 43, 45, 46, 48):
        other &= abs(intervals - harmonic) > 1
    competing = np.max(np.where(other, neural[sample], 0.), axis=1)
    return np.mean(competing > .55) < .32


def _fundamentals(neural, band, periodic, rms, offset):
    norm = band[:, :64] / np.maximum(1e-7, band.max(axis=1, keepdims=True))
    scores = .49 * periodic + .34 * neural[:, :64] + .17 * np.sqrt(norm)
    rest = .515 + .36 * offset + .13 * np.maximum(0., 1. - rms / max(rms.max() * .035, 1e-7))
    scores = np.column_stack((scores, rest)).astype('float32')
    count, states = scores.shape
    stays = np.empty((count, states), dtype=bool)
    previous = np.empty(count, dtype='uint8')
    current = scores[0].copy()
    for i in range(1, count):
        best = int(np.argmax(current))
        change = current[best] - .42
        stays[i] = current >= change
        previous[i] = best
        current = np.maximum(current, change) + scores[i]
        current -= current.max()  # stable even on a full-length score
    path = np.empty(count, dtype='uint8')
    path[-1] = int(np.argmax(current))
    for i in range(count - 1, 0, -1):
        path[i - 1] = path[i] if stays[i, path[i]] else previous[i]
    return path


def _nearest_articulation(index, flux):
    lo, hi = max(0, index - 4), min(len(flux), index + 6)
    if lo == hi:
        return index
    segment = flux[lo:hi]
    peak = int(np.argmax(segment)) + lo
    surrounding = flux[max(0, lo - 5):min(len(flux), hi + 5)]
    if flux[peak] >= max(.013, 2.4 * float(np.median(surrounding))):
        return peak
    return index


def _decode_bass(neural, onsets, band, quick, rms, periodic, flux, silent, offset):
    path = _fundamentals(neural, band, periodic, rms, offset)
    changes = np.r_[0, np.flatnonzero(np.diff(path)) + 1, len(path)]
    candidates = []
    for begin, end in zip(changes, changes[1:]):
        key = int(path[begin])
        if key == 64 or end - begin < 4:
            continue
        cuts = [begin, *_restarts(begin, end, onsets[:, key], quick[:, key]), end]
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 3:
                continue
            attack = _nearest_articulation(a, flux)
            if np.any(silent[max(0, a - 4):a + 1]):
                attack = _anchor_attack(a, b, quick[:, key], rms, silent)
            release = _anchor_release(b, attack, quick[:, key], silent)
            if release - attack < 3:
                continue
            level = float(np.percentile(band[a:b, key], 75))
            strength = float(np.max(neural[a:b, key]))
            candidates.append([key, attack, release, strength, level])
    return candidates


def decode(neural, onsets, evidence, duration, *, bass=None, offset=0.):
    band, quick, rms, periodic, flux = evidence
    silent = rms <= max(1e-7, float(np.max(rms)) * 1.5e-4)
    if bass is None:
        bass = _isolated_bass(neural, band, rms, periodic)
    if bass:
        kept = _decode_bass(neural, onsets, band, quick, rms, periodic, flux, silent, offset)
    else:
        candidates = _peak_candidates(neural, onsets, band, quick, rms, silent, offset)
        proposed = {}
        for candidate in candidates:
            proposed.setdefault(candidate[0], []).append(candidate.copy())
        kept = _harmonic_filter(candidates, band, onsets)
        kept = _strummed_voices(kept, proposed, neural, onsets, band)
        kept = _sustained_strings(kept, neural, onsets, band)
    if not kept:
        return []
    reference = max(1e-7, float(np.percentile([c[4] for c in kept], 95)))
    result, previous = [], {}
    for key, a, b, peak, level in sorted(kept, key=lambda c: (c[1], c[0], c[2])):
        start = min(duration, max(0., float(a) * FRAME_SECONDS))
        end = max(start, min(duration, float(b) * FRAME_SECONDS))
        if end <= start:
            continue
        if key in previous:
            old = previous[key]
            old['end_s'] = min(old['end_s'], start)
            if old['end_s'] <= old['start_s']:
                result.remove(old)
        volume = np.clip(.85 * (level / reference) ** .42, 1. / 127., 1.)
        event = dict(start_s=start, end_s=end, pitch_midi=int(key + LOWEST_KEY), volume=float(volume))
        result.append(event)
        previous[key] = event
    return result
