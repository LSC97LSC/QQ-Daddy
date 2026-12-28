#pragma once
#include <algorithm>
#include <cmath>

namespace qqscore
{
// IDs 1..8 are straight durations. 9..14 and 15..20 cover half through 64th.
inline double gridQuarters(int id)
{
    if (id >= 9 && id <= 14) return std::ldexp(4.0, -(id-8)) * (2.0/3.0);
    if (id >= 15 && id <= 20) return std::ldexp(4.0, -(id-14)) * 1.5;
    return std::ldexp(4.0, 1-std::clamp(id,1,8));
}

inline double nearestGridBeat(double beat, double origin, double bar, double step)
{
    const double start = origin + std::floor((beat-origin)/bar)*bar;
    const double offset = beat-start;
    const double left = std::floor(offset/step)*step;
    const double right = std::min(bar, left+step);
    return start + (offset-left < right-offset ? left : right);
}
}
