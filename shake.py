"""Periodic, seeded camera-space shake. Translation in scene units, angles in degrees."""

from math import cos, exp, pi, radians, sin
from random import Random


PRESETS = [
    ('SUBTLE', "Handheld Subtle", "Slow breathing and a little hand tremor"),
    ('STRONG', "Handheld Strong", "Loose framing with more wrist movement"),
    ('WALK', "Walking", "Alternating shoulder sway and footsteps"),
    ('RUN', "Running", "Fast strides with harder vertical impacts"),
    ('CAR', "Car", "Suspension bounce over fine road vibration"),
    ('QUAKE', "Earthquake", "Rolling lateral jolts and uneven tremors"),
    ('BLAST', "Explosion", "A sharp kick at the start of each loop with a decaying tail"),
]
# Low and high frequencies, displacement and angular range for each axis.
_PROFILE = {
    'SUBTLE': (0.55, 4, (0.008, 0.011, 0.006), (0.32, 0.27, 0.19)),
    'STRONG': (1.5, 7, (0.04, 0.06, 0.025), (1.3, 1.6, 0.8)),
    'WALK': (1.2, 5, (0.022, 0.026, 0.016), (0.7, 0.55, 0.4)),
    'RUN': (2.1, 9, (0.055, 0.075, 0.05), (1.8, 1.2, 1.5)),
    'CAR': (2, 11, (0.007, 0.024, 0.006), (0.48, 0.12, 0.21)),
    'QUAKE': (4, 10, (0.21, 0.14, 0.11), (2.1, 1.5, 2.6)),
    'BLAST': (5, 12, (0.12, 0.16, 0.21), (4, 3, 3.5)),
}


def _noise(random, count):
    knots = [random.uniform(-1, 1) for _ in range(count)]

    def sample(t):
        x = t * count
        i = int(x)
        f = x - i
        return knots[i % count] + (knots[(i + 1) % count] - knots[i % count]) * f * f * (3 - 2 * f)

    return sample


def samples(scene, s):
    key = s.shake_preset
    low, high, travel, angles = _PROFILE[key]
    random = Random(s.shake_seed)
    period = s.shake_loop
    seconds = period * scene.render.fps_base / scene.render.fps * s.shake_speed
    bands = [(weight, [_noise(random, max(2, min(period, round(seconds * hz)))) for _ in range(6)])
             for weight, hz in ((0.72, low), (0.38, (high + low) / 2), (0.22, high))]
    strides = max(1, round(seconds * (1.6 if key == 'RUN' else 0.92)))
    positions, rotations = [], []
    for i in range(period):
        t = i / period
        values = [sum(w * band[j](t) for w, band in bands) for j in range(6)]
        x, y, z = [v * scale for v, scale in zip(values, travel)]
        pitch, yaw, roll = [v * scale for v, scale in zip(values[3:], angles)]
        if key in {'WALK', 'RUN'}:
            phase = 2 * pi * strides * t
            power = 2.2 if key == 'RUN' else 1
            x += 0.037 * power * sin(phase)
            y += 0.042 * power * (cos(2 * phase) - 0.2 * cos(4 * phase))
            pitch -= 0.58 * power * sin(2 * phase + 0.45)
            roll += 0.7 * power * sin(phase - 0.35)
        elif key == 'CAR':
            y += 0.004 * sin(2 * pi * t * max(1, round(seconds * 9)))
            pitch -= 10 * y
        elif key == 'QUAKE':
            x += 0.075 * sin(2 * pi * t * max(1, round(seconds * 2)))
            roll += 6 * x
        elif key == 'BLAST':
            age = t * seconds
            envelope = (1 - exp(-65 * age)) * exp(-4 * age) * (1 - t) ** 2
            x, y, z = x * envelope, y * envelope, (z + 0.45) * envelope
            pitch, yaw, roll = (pitch + 5) * envelope, yaw * envelope, roll * envelope
        positions.append(tuple(v * s.shake_strength for v in (x, y, z)))
        rotations.append(tuple(radians(v * s.shake_strength) for v in (pitch, yaw, roll)))
    # The repeated endpoint belongs to the next loop, outside the playback range.
    return {"location": positions + positions[:1], "rotation_euler": rotations + rotations[:1]}
