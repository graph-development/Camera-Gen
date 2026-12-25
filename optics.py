"""Putting a look on a camera, and reading one back."""

import math

from . import exposure, finish, lenses, zoom

MANUAL = ("iso", "shutter", "kelvin", "tint", "compensation", "auto_iso", "auto_shutter", "auto_aperture", "auto_white",
          "blur", "iso_grain")
FITS = ('AUTO', 'HORIZONTAL', 'VERTICAL')


def sensor_key(cam):
    """The camera body whose sensor matches this camera, or 'CUSTOM'."""
    for key, (_, w, h) in lenses.SENSORS.items():
        if abs(cam.sensor_width - w) < 0.01:
            return key
    return 'CUSTOM'


def set_sensor(cam, key):
    if key not in lenses.SENSORS:
        return
    _, w, h = lenses.SENSORS[key]
    cam.sensor_fit = 'AUTO'
    cam.sensor_width = w
    cam.sensor_height = h


def set_fisheye(cam, fov_degrees, focal):
    if fov_degrees:
        cam.type = 'PANO'
        cam.panorama_type = 'FISHEYE_EQUISOLID'
        cam.fisheye_lens = focal
        cam.fisheye_fov = math.radians(fov_degrees)
    elif cam.type == 'PANO':
        cam.type = 'PERSP'


def apply(camera_object, look, scene=None):
    """Give a camera the optics and character of a look (a dict like lenses.LOOKS)."""
    cam = camera_object.data
    s = cam.lens_gen
    if cam.type == 'ORTHO':
        cam.type = 'PERSP'
    set_sensor(cam, look['sensor'])
    if look.get('sensor_size') and look.get('sensor_fit') in FITS:     # a saved look knows the exact sensor
        cam.sensor_width, cam.sensor_height = look['sensor_size']
        cam.sensor_fit = look['sensor_fit']
    cam.lens = look['focal']
    zoom.set_lens(camera_object, look['focal'])
    set_fisheye(cam, look['fisheye'], look['focal'])
    dof = cam.dof
    dof.use_dof = True
    fstop = dof.aperture_fstop
    dof.aperture_fstop = look['fstop']
    dof.aperture_blades = int(look['blades'])
    dof.aperture_rotation = math.radians(look['rotation'])
    dof.aperture_ratio = look['ratio']
    s.updating = True
    try:
        for key in lenses.CHARACTER:
            setattr(s, key, look[key])
        s.use_character = True
        s.look = look['id']
        s.look_name = look['name']
    finally:
        s.updating = False
    manual = look.get('manual')
    if manual:                             # a saved look that was made in Manual Mode
        s.solving = True
        try:
            for key in MANUAL:
                if key in manual:
                    setattr(s, key, manual[key])
            s.light_ev = exposure.camera_ev(look['fstop'], s.shutter, s.iso) + manual.get('meter', 0)
            s.light_set = s.use_manual = True
        finally:
            s.solving = False
    else:
        exposure.keep_brightness(cam, fstop)
    if scene is not None:
        exposure.sync(scene)
        if any(look[k] for k in lenses.CHARACTER if k != 'streak_color') and not finish.is_installed(scene):
            finish.install(scene)
        finish.sync(scene, force=True)


def capture(camera_object):
    """The camera's current look as a dict (for saving presets)."""
    cam = camera_object.data
    s = cam.lens_gen
    look = {
        'focal': round(cam.fisheye_lens if cam.type == 'PANO' else cam.lens, 3),
        'fstop': round(cam.dof.aperture_fstop, 3),
        'blades': cam.dof.aperture_blades,
        'rotation': round(math.degrees(cam.dof.aperture_rotation), 2),
        'ratio': round(cam.dof.aperture_ratio, 3),
        'sensor': sensor_key(cam) if sensor_key(cam) != 'CUSTOM' else 'FULL_FRAME',
        'sensor_size': (round(cam.sensor_width, 4), round(cam.sensor_height, 4)),
        'sensor_fit': cam.sensor_fit,
        'fisheye': round(math.degrees(cam.fisheye_fov), 2) if cam.type == 'PANO' and cam.panorama_type == 'FISHEYE_EQUISOLID' else 0.0,
    }
    for key in lenses.CHARACTER:
        value = getattr(s, key)
        look[key] = tuple(round(c, 4) for c in value) if key == 'streak_color' else round(value, 4)
    if s.use_manual:
        look['manual'] = {key: getattr(s, key) for key in MANUAL}
        look['manual']['meter'] = round(exposure.meter(cam), 4)
    return look


def reset_character(camera_object, scene=None):
    s = camera_object.data.lens_gen
    s.updating = True
    try:
        for key, value in lenses.CHARACTER.items():
            setattr(s, key, value)
    finally:
        s.updating = False
    if scene is not None:
        finish.sync(scene, force=True)
