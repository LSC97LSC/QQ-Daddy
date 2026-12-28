"""Translate native 480-PPQ clock anchors without quantizing musical positions."""
from bisect import bisect_right
import math


def elapsed(kind, a, b, quarters, fraction):
    """Integrate the quarter-note period for the indicated part of a ramp."""
    x = fraction
    if kind == 'step' or a == b:
        return quarters * x * a
    if kind == 'period':
        return quarters * x * (a + (b - a) * x / 2)
    if kind == 'bpm-beat':
        delta = a / b - 1
        return quarters * a * math.log1p(x * delta) / delta
    # Linear BPM against seconds: quarter position is quadratic in time.
    return quarters * 2 * x * a / (1 + math.sqrt(1 + x * ((a / b)**2 - 1)))


class Conductor:
    def __init__(self, timing):
        self.rows = timing['tempo_rows']
        self.ticks = [r[2] for r in self.rows]
        self.seconds = [r[1] for r in self.rows]
        if not self.rows or self.ticks[0] != 0 or self.seconds[0] != 0:
            raise ValueError('速度图必须从工程起点开始。')
        if any(not all(map(math.isfinite, r[:3])) or r[0] <= 0 or not 1 <= 60/r[0] <= 1000
               for r in self.rows):
            raise ValueError('工程速度超出 ACE 速度轨范围。')
        self.kinds = []
        for (a, start, begin, _), (b, stop, end, _) in zip(self.rows, self.rows[1:]):
            if end <= begin or stop <= start:
                raise ValueError('速度点的拍位和时间必须严格递增。')
            quarters = (end - begin) / 480
            duration = stop - start
            errors = [(abs(elapsed(k, a, b, quarters, 1) - duration), k)
                      for k in ('step', 'bpm-beat', 'period', 'bpm-time')]
            error, kind = min(errors, key=lambda item: item[0])
            if error > max(1e-7, duration * 3e-7):
                raise ValueError(f'无法按已保存的秒数还原 tick {begin:g} 至 {end:g} 的速度曲线。')
            self.kinds.append(kind)
        self.meters = []
        last_tick = 0
        bar = 0
        bar_length = 1920
        for tick, num, den in timing['meter_rows']:
            if (not 1 <= num <= 255 or den not in (1, 2, 4, 8, 16, 32, 64)
                    or (tick <= last_tick if self.meters else tick != 0)):
                raise ValueError(f'拍号位置或数值无效：tick {tick}, {num}/{den}')
            bars = (tick - last_tick) / bar_length
            if abs(bars-round(bars)) > 1e-8:
                raise ValueError(f'ACE 拍号只能在小节起点变化：tick {tick}')
            bar += round(bars)
            self.meters.append(dict(barPos=bar, numerator=num, denominator=den))
            last_tick, bar_length = tick, 1920 * num / den
        if not self.meters:
            raise ValueError('缺少工程起点拍号。')

    def time(self, tick):
        i = max(0, bisect_right(self.ticks, tick)-1)
        a, sec, start, _ = self.rows[i]
        if tick <= start or i == len(self.kinds):
            return sec + (tick-start)*a/480
        b, _, end, _ = self.rows[i+1]
        return sec + elapsed(self.kinds[i], a, b, (end-start)/480, (tick-start)/(end-start))

    def tick(self, seconds):
        i = max(0, bisect_right(self.seconds, seconds)-1)
        a, sec, start, _ = self.rows[i]
        if i == len(self.kinds) or self.kinds[i] == 'step' or seconds <= sec:
            return start + (seconds-sec)*480/a
        lo, hi = start, self.ticks[i+1]
        for _ in range(48):
            mid = (lo+hi)/2
            if self.time(mid) < seconds:
                lo = mid
            else:
                hi = mid
        return (lo+hi)/2

    def ace_points(self):
        points = []
        for i, (period, _, tick, _) in enumerate(self.rows):
            bpm = 60 / period
            points.append(dict(position=tick, bpm=bpm, bend=0.0))
            if i >= len(self.kinds):
                continue
            following, _, end, _ = self.rows[i+1]
            if period == following:
                continue
            kind = self.kinds[i]
            if kind == 'step':
                # Keep the old BPM right up to the fractional-tick discontinuity.
                guard = end - min(.001, (end-tick)/4)
                if tick < guard < end:
                    points.append(dict(position=guard, bpm=bpm, bend=0.0))
            else:
                # Hosts may draw a straight ramp against beats or seconds. Keep
                # segments small enough that the integrated time agrees either way.
                def bpm_at(x):
                    if kind == 'bpm-beat':
                        return bpm + x*(60/following-bpm)
                    if kind == 'period':
                        return 60/(period + x*(following-period))
                    return bpm * math.sqrt(1 + x*((period/following)**2-1))
                def subdivide(left, right):
                    mid = (left+right)/2
                    value = bpm_at(mid)
                    low, high = sorted((bpm_at(left), bpm_at(right)))
                    if high/low <= 1.001 and abs(value-(low+high)/2) <= value*1e-7:
                        return
                    subdivide(left, mid)
                    points.append(dict(position=tick+mid*(end-tick), bpm=value, bend=0.0))
                    subdivide(mid, right)
                subdivide(0., 1.)
        return points
