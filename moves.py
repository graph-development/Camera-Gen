"""Camera-space choreography. Positive local Z points back through the camera."""

from math import cos, pi, radians, sin

from mathutils import Quaternion, Vector


GROUPS = {
    'TRAVEL': ("Travel", (
        ('DOLLY_IN', "Dolly In", "Move straight toward the subject"),
        ('DOLLY_OUT', "Dolly Out", "Back away along the view axis"),
        ('ZOOM_IN', "Dolly Zoom In", "Move in and widen the lens to hold the subject size"),
        ('ZOOM_OUT', "Dolly Zoom Out", "Pull back and lengthen the lens to hold the subject size"),
        ('TRUCK_L', "Truck Left", "Slide left without turning"),
        ('TRUCK_R', "Truck Right", "Slide right without turning"),
        ('PEDESTAL_UP', "Pedestal Up", "Lift straight up in the frame"),
        ('PEDESTAL_DOWN', "Pedestal Down", "Lower straight down in the frame"),
        ('PUSH', "Push In", "Accelerate forward and dip toward the subject"),
        ('PULL', "Pull Back", "Back out quickly and settle higher"),
    )),
    'SWEEP': ("Sweeps", (
        ('CRANE_UP', "Crane Up", "Rise on a jib and tilt down"),
        ('CRANE_DOWN', "Crane Down", "Descend on a jib and tilt up"),
        ('ORBIT_L', "Orbit Left", "Circle left around the target or focus plane"),
        ('ORBIT_R', "Orbit Right", "Circle right around the target or focus plane"),
        ('ARC_HIGH', "High Arc", "Sweep above the subject on a vertical arc"),
        ('ARC_LOW', "Low Arc", "Sweep below the subject on a vertical arc"),
        ('SPIRAL', "Spiral In", "Circle closer while gaining height"),
        ('SPIRAL_OUT', "Spiral Out", "Widen the circle and descend"),
    )),
    'TURN': ("Head Turns", (
        ('PAN_L', "Pan Left", "Turn left on the spot"),
        ('PAN_R', "Pan Right", "Turn right on the spot"),
        ('TILT_UP', "Tilt Up", "Look up without travelling"),
        ('TILT_DOWN', "Tilt Down", "Look down without travelling"),
        ('ROLL_L', "Roll Left", "Bank counterclockwise"),
        ('ROLL_R', "Roll Right", "Bank clockwise"),
    )),
    'REVEAL': ("Reveals", (
        ('FLYOVER', "Flyover", "Climb and fly forward, looking down over the crest"),
        ('REVEAL_L', "Reveal Left", "Slip left past a foreground edge, then push in"),
        ('REVEAL_R', "Reveal Right", "Slip right past a foreground edge, then push in"),
        ('RISE', "Horizon Reveal", "Rise into view, then level out and glide forward"),
        ('SWAY', "S Curve", "Weave through two bends on a forward pass"),
        ('BANK', "Banked Dive", "Drop and roll into a forward dive"),
    )),
}
CATEGORIES = [(key, name, "Choose a move from " + name) for key, (name, _) in GROUPS.items()]
EASING = [('SMOOTH', "Ease In & Out", "Start and stop gently"),
          ('IN', "Ease In", "Build speed from rest"),
          ('OUT', "Ease Out", "Slow down to a stop"),
          ('LINEAR', "Linear", "Use even timing")]


def items(settings, context):
    return list(GROUPS[settings.move_category][1])


def reset_move(settings, context):
    settings.move_preset = items(settings, context)[0][0]


def ease(t, mode):
    if mode == 'SMOOTH':
        return t * t * (3 - 2 * t)
    if mode == 'IN':
        return t * t
    if mode == 'OUT':
        return t * (2 - t)
    return t


_AXIS = {'X': (1, 0, 0), 'Y': (0, 1, 0), 'Z': (0, 0, 1)}
_TRAVEL = {'DOLLY_IN': (0, 0, -1), 'DOLLY_OUT': (0, 0, 1),
           'TRUCK_L': (-1, 0, 0), 'TRUCK_R': (1, 0, 0),
           'PEDESTAL_UP': (0, 1, 0), 'PEDESTAL_DOWN': (0, -1, 0)}
_TURNS = {'PAN_L': ('Y', 1), 'PAN_R': ('Y', -1), 'TILT_UP': ('X', 1),
          'TILT_DOWN': ('X', -1), 'ROLL_L': ('Z', 1), 'ROLL_R': ('Z', -1)}


def pose(key, t, amount, pivot):
    """Return local displacement and rotation from the saved starting pose."""
    d = amount * t
    angle = radians(30) * d
    q = Quaternion()
    if key in _TRAVEL:
        return Vector(_TRAVEL[key]) * d, q
    if key in _TURNS:
        axis, sign = _TURNS[key]
        return Vector(), Quaternion(_AXIS[axis], sign * angle)
    if key in {'ORBIT_L', 'ORBIT_R', 'ARC_HIGH', 'ARC_LOW', 'SPIRAL', 'SPIRAL_OUT'}:
        axis = 'X' if key.startswith('ARC') else 'Y'
        sign = -1 if key in {'ORBIT_L', 'ARC_HIGH', 'SPIRAL_OUT'} else 1
        q = Quaternion(_AXIS[axis], sign * angle)
        radius = -pivot
        if key.startswith('SPIRAL'):
            radius = radius * (0.72 ** (sign * d)) + Vector((0, 0.45 * sign * d, 0))
        return pivot + q @ radius, q
    if key.startswith('CRANE'):
        sign = 1 if key == 'CRANE_UP' else -1
        a = t * pi / 2
        offset = (0, sign * sin(a), cos(a) - 1)
        q = Quaternion(_AXIS['X'], -sign * angle * 0.65)
    elif key == 'PUSH':
        offset = (0, -0.2 * t, -t * t)
    elif key == 'PULL':
        offset = (0, 0.3 * t * t, t * (2 - t))
    elif key == 'FLYOVER':
        offset = (0, sin(pi * t), -4 * t)
        q = Quaternion(_AXIS['X'], -2 * angle)
    elif key in {'REVEAL_L', 'REVEAL_R'}:
        sign = 1 if key == 'REVEAL_L' else -1
        offset = (-sign * sin(t * pi / 2), 0, -t ** 3)
        q = Quaternion(_AXIS['Y'], -sign * angle * 0.5)
    elif key == 'RISE':
        offset = (0, 1 - (1 - t) ** 3, -2 * t * t)
        q = Quaternion(_AXIS['X'], angle * 0.5)
    elif key == 'SWAY':
        offset = (0.45 * sin(2 * pi * t), 0, -3 * t)
        q = Quaternion(_AXIS['Z'], radians(7) * amount * sin(2 * pi * t))
    elif key == 'BANK':
        offset = (t * t, -t * t, -3 * t)
        q = Quaternion(_AXIS['X'], -angle) @ Quaternion(_AXIS['Z'], -angle * 0.8)
    else:
        raise ValueError("Choose a camera move")
    return Vector(offset) * amount, q


def aim(rotation, direction, weight):
    """Ease onto an off-centre subject without snapping or discarding the camera's roll."""
    if direction.length < 1e-6:
        raise ValueError("The move crosses the target. Reduce the amount")
    forward = rotation @ Vector((0, 0, -1))
    correction = forward.rotation_difference(direction.normalized())
    return Quaternion().slerp(correction, weight) @ rotation
