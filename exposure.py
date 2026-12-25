"""Manual Mode: ISO, shutter, aperture and white balance that work together like on a real camera.

Every camera keeps its own settings. The scene has no light meter reading of its own, so the
moment Manual Mode is turned on counts as "exposed correctly" and every change after that makes
the picture brighter or darker by real stops. Measure Light replaces that guess by a tiny render.
"""

import os
import tempfile
from math import log2

import bpy
from bpy.props import BoolProperty, EnumProperty
from mathutils import Matrix, Vector

from . import base as basis
from . import compat

GREY = 0.18
NEUTRAL = 6500.0
ISO = (100, 200, 400, 800, 1600, 3200, 6400, 12800, 25600)
SHUTTER = (1, 2, 4, 8, 15, 30, 48, 60, 125, 250, 500, 1000, 2000, 4000)
APERTURE = (1.0, 1.4, 2.0, 2.8, 4.0, 5.6, 8.0, 11.0, 16.0, 22.0)
KELVIN = (2800, 3200, 4000, 5000, 5600, 6500, 7500, 9000, 11000)
SERIES = {'ISO': ISO, 'SHUTTER': SHUTTER, 'APERTURE': APERTURE, 'WHITE': KELVIN}

# id: (name, description, iso, shutter 1/x, f-stop, kelvin, frame rate or None)
QUICK = {
    'DAYLIGHT': ("Daylight", "Clean and sharp: ISO 100, 1/250, f/8", 100, 250, 8.0, 6500, None),
    'GOLDEN': ("Golden Hour", "Warm with a soft background: ISO 200, 1/125, f/2.8", 200, 125, 2.8, 8200, None),
    'NIGHT': ("Night", "Cool, grainy and very shallow: ISO 3200, 1/50, f/1.8", 3200, 50, 1.8, 4300, None),
    'STUDIO': ("Studio Product", "Everything sharp, no grain: ISO 100, 1/125, f/11", 100, 125, 11.0, 6500, None),
    'FILM': ("Film 24 fps", "Natural film motion blur: ISO 400, 1/48, f/2.8, 24 frames per second", 400, 48, 2.8, 6500, 24),
}


# ---------------------------------------------------------------- the maths

def camera_ev(fstop, shutter, iso):
    """Exposure value of the settings. One more is half the light."""
    return log2(fstop * fstop * shutter) - log2(iso / 100)


def frame_rate(scene):
    return scene.render.fps / scene.render.fps_base


def _clamp(value, low, high):
    return max(low, min(high, value))


def solve(scene, data):
    """(iso, shutter, fstop) with the Auto ones worked out."""
    s, f = data.lens_gen, data.dof.aperture_fstop
    iso, shutter = s.iso, s.shutter
    want = s.light_ev - s.compensation
    autos = s.auto_iso + s.auto_aperture + s.auto_shutter
    if autos > 1:                      # start from good film settings, then balance
        iso = 100 if s.auto_iso else iso
        f = 4.0 if s.auto_aperture else f
        shutter = 2 * frame_rate(scene) if s.auto_shutter else shutter
    if s.auto_iso:
        iso = _clamp(100 * 2 ** (log2(f * f * shutter) - want), 100, 6400)
    if s.auto_aperture:
        f = _clamp((2 ** want * iso / 100 / shutter) ** 0.5, 1.4, 16)
    if s.auto_shutter:
        shutter = _clamp(2 ** want * iso / 100 / (f * f), 1, 8000)
    return iso, shutter, f


def meter(data):
    """Stops away from correct: above zero is too bright."""
    s = data.lens_gen
    return s.light_ev - camera_ev(data.dof.aperture_fstop, s.shutter, s.iso)


def grain(data, iso=None):
    """Film grain that comes with a high ISO, 0 to 1."""
    s = data.lens_gen
    return _clamp(log2((iso or s.iso) / 400) / 6, 0, 1) if s.use_manual and s.iso_grain else 0.0


TO_RGB = Matrix(((3.2406, -1.5372, -0.4986), (-0.9689, 1.8758, 0.0415), (0.0557, -0.2040, 1.0570)))
TO_CONE = Matrix(((0.8951, 0.2664, -0.1614), (-0.7502, 1.7135, 0.0367), (0.0389, -0.0685, 1.0296)))    # Bradford


def _white_xyz(kelvin):
    """The color of light with this temperature."""
    t = _clamp(kelvin, 1700, 25000)
    if t >= 4000:                      # daylight
        x = (-4.6070e9 / t ** 3 + 2.9678e6 / t ** 2 + 99.11 / t + 0.244063 if t <= 7000
             else -2.0064e9 / t ** 3 + 1.9018e6 / t ** 2 + 247.48 / t + 0.237040)
        y = -3 * x * x + 2.87 * x - 0.275
    else:                              # light bulb
        x = -0.2661239e9 / t ** 3 - 0.2343589e6 / t ** 2 + 0.8776956e3 / t + 0.179910
        y = (-1.1063814 * x ** 3 - 1.34811020 * x * x + 2.18555832 * x - 0.20219683 if t <= 2222
             else -0.9549476 * x ** 3 - 1.37418593 * x * x + 2.09137015 * x - 0.16748867)
    return Vector((x / y, 1, (1 - x - y) / y))


def _white_rgb(kelvin):
    return tuple(max(0.02, v) for v in TO_RGB @ _white_xyz(kelvin))


def white_gains(kelvin, tint=0.0):
    """How much to multiply red, green and blue so that light of this temperature turns grey."""
    white, home = _white_rgb(kelvin), _white_rgb(NEUTRAL)
    gains = [h / w for h, w in zip(home, white)]
    gains[1] *= 2 ** (-tint / 150)
    grey = 0.2126 * gains[0] + 0.7152 * gains[1] + 0.0722 * gains[2]
    return [g / grey for g in gains]


def balanced(rgb, kelvin):
    """This color after white balancing, the way this Blender version does it."""
    if "use_white_balance" not in bpy.types.ColorManagedViewSettings.bl_rna.properties:
        return [c * g for c, g in zip(rgb, white_gains(kelvin))]
    home, white = TO_CONE @ _white_xyz(NEUTRAL), TO_CONE @ _white_xyz(kelvin)
    scale = Matrix.Diagonal([h / w for h, w in zip(home, white)])
    return TO_RGB @ TO_CONE.inverted() @ scale @ TO_CONE @ TO_RGB.inverted() @ Vector(rgb)


def auto_kelvin(rgb):
    """The temperature that makes this average color grey."""
    def error(k):
        r, _g, b = (max(1e-5, c) for c in balanced(rgb, k))
        return abs(log2(r / b))
    return min(range(2500, 12001, 50), key=error)


# ---------------------------------------------------------------- the scene's side

def _put(owner, name, value):
    if abs(getattr(owner, name) - value) > 1e-5 * max(1, abs(value)):
        setattr(owner, name, value)


def _read_white(view):
    if hasattr(view, "use_white_balance"):
        return view.use_white_balance, (view.white_balance_temperature, view.white_balance_tint, 0)
    return view.use_curve_mapping, tuple(view.curve_mapping.white_level)


def _write_curves(view, on, level):
    if view.use_curve_mapping != on:
        view.use_curve_mapping = on
    curves = view.curve_mapping
    if any(abs(a - b) > 1e-5 for a, b in zip(curves.white_level, level)):
        curves.white_level = level
        curves.update()


def _write_white(view, on, values):
    if not hasattr(view, "use_white_balance"):
        _write_curves(view, on, values)
        return
    if view.use_white_balance != on:
        view.use_white_balance = on
    _put(view, "white_balance_temperature", values[0])
    _put(view, "white_balance_tint", values[1])


def _from_another_blender(st, view):
    """A project in Manual Mode that was saved by another Blender version.

    4.2 changes the white level of the curves, newer versions their white balance. What was there before Manual Mode
    is kept in the same way: a level around 1, or a temperature in the thousands.
    """
    level, balance = st.base_white[0] < 100, hasattr(view, "use_white_balance")
    if level and balance:                  # give the curves back, this version does not need them
        _write_curves(view, st.base_white_on, st.base_white)
        st.base_white_on, st.base_white = False, (NEUTRAL, 10, 0)
    elif not level and not balance:
        st.base_white_on, st.base_white = _read_white(view)


def _set_white(st, view, kelvin, tint):
    if abs(kelvin - NEUTRAL) < 1 and abs(tint) < 0.01:
        _write_white(view, st.base_white_on, st.base_white)
    elif hasattr(view, "use_white_balance"):
        _write_white(view, True, (kelvin, 10 + tint, 0))
    else:                              # Blender 4.2 has no white balance: use the white level instead
        view.curve_mapping.use_clip = False
        view.curve_mapping.extend = 'EXTRAPOLATED'
        base = st.base_white if st.base_white_on else (1, 1, 1)
        _write_white(view, True, [b / g for b, g in zip(base, white_gains(kelvin, tint))])


def _manual_camera(scene):
    cam = scene.camera
    return cam.data if cam and cam.type == 'CAMERA' and cam.data.lens_gen.use_manual else None


def is_on(scene):
    return _manual_camera(scene) is not None


def sync(scene, graph=None):
    """Bring the scene's exposure, motion blur and white balance in line with the active camera.

    While an animation renders, keyed values are only right in that render's own graph.
    """
    data, st = _manual_camera(scene), scene.lens_gen
    view, render = scene.view_settings, scene.render
    if st.manual_on:
        _from_another_blender(st, view)
    if data is None:
        if st.manual_on:
            st.manual_on = False
            _put(view, "exposure", st.base_exposure)
            render.use_motion_blur = st.base_blur
            _put(render, "motion_blur_shutter", st.base_shutter)
            _write_white(view, st.base_white_on, st.base_white)
        return
    if not st.manual_on:
        st.base_exposure = view.exposure
        st.base_blur, st.base_shutter = render.use_motion_blur, render.motion_blur_shutter
        st.base_white_on, st.base_white = _read_white(view)
        st.manual_on = True
    s = data.lens_gen
    now = data.evaluated_get(graph) if graph else data
    n = now.lens_gen
    iso, shutter, fstop = solve(scene, now)
    kelvin = n.kelvin
    if n.auto_white:
        kelvin = auto_kelvin(n.light_color) if n.measured else NEUTRAL
    for auto, owner, name, value in ((n.auto_iso, s, "iso", iso), (n.auto_shutter, s, "shutter", shutter),
                                     (n.auto_aperture, data.dof, "aperture_fstop", fstop),
                                     (n.auto_white, s, "kelvin", kelvin)):
        if auto and abs(getattr(owner, name) - value) > 1e-5 * max(1, abs(value)):
            s.solving = True
            try:
                setattr(owner, name, value)
            finally:
                s.solving = False
    base = n.brightness if n.measured else st.base_exposure
    _put(view, "exposure", _clamp(base + n.light_ev - camera_ev(fstop, shutter, iso), -32, 32))
    if render.use_motion_blur != n.blur:
        render.use_motion_blur = n.blur
    _put(render, "motion_blur_shutter", _clamp(frame_rate(scene) / shutter, 0.01, 1000))
    _set_white(st, view, kelvin, n.tint)


def base_exposure(scene):
    return scene.lens_gen.base_exposure if scene.lens_gen.manual_on else scene.view_settings.exposure


def set_base_exposure(scene, value):
    if scene.lens_gen.manual_on:
        scene.lens_gen.base_exposure = value
        sync(scene)
    else:
        scene.view_settings.exposure = value


def begin(scene, data):
    """First time on this camera: keep the picture as it is and call it correct."""
    s = data.lens_gen
    if s.light_set:
        return
    s.solving = True
    try:
        s.shutter = 2 * frame_rate(scene)
        s.iso = 100
        s.light_ev = camera_ev(data.dof.aperture_fstop, s.shutter, s.iso)
        s.light_set = True
    finally:
        s.solving = False


def keep_brightness(data, before):
    """A new lens look may bring another aperture; that must not change how bright the picture is."""
    s = data.lens_gen
    if s.light_set and before != data.dof.aperture_fstop:
        s.light_ev += 2 * log2(data.dof.aperture_fstop / before)


# ---------------------------------------------------------------- buttons

class LENSGEN_OT_quick_start(basis._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.quick_start"
    bl_label = "Quick Start"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Quick Start", items=[(k, v[0], v[1]) for k, v in QUICK.items()])

    @classmethod
    def description(cls, context, properties):
        return QUICK[properties.preset][1] + ". Your picture keeps its brightness"

    def execute(self, context):
        from . import live, output
        data, scene = basis.active_camera(context).data, context.scene
        s = data.lens_gen
        _name, _desc, iso, shutter, fstop, kelvin, fps = QUICK[self.preset]
        if fps:
            output.set_frame_rate(scene, fps, 1.0)
        s.solving = True
        try:
            s.auto_iso = s.auto_shutter = s.auto_aperture = s.auto_white = False
            s.iso, s.shutter, s.kelvin, s.tint, s.compensation = iso, shutter, kelvin, 0, 0
            data.dof.use_dof = True
            data.dof.aperture_fstop = fstop
            s.light_ev = camera_ev(fstop, shutter, iso)
            s.light_set = s.use_manual = True
        finally:
            s.solving = False
        live.changed(data)
        return {'FINISHED'}


class LENSGEN_OT_stop(basis._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.stop"
    bl_label = "Next Stop"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    setting: EnumProperty(items=[('ISO', "ISO", ""), ('SHUTTER', "Shutter", ""), ('APERTURE', "Aperture", ""),
                                 ('WHITE', "White Balance", "")])
    up: BoolProperty()

    @classmethod
    def description(cls, context, properties):
        more = {'ISO': ("Less light and less grain", "More light and more grain"),
                'SHUTTER': ("Slower: more light and more motion blur", "Faster: less light and less motion blur"),
                'APERTURE': ("Open: more light and a softer background", "Close: less light and more in focus"),
                'WHITE': ("Cooler, more blue", "Warmer, more orange")}
        return more[properties.setting][properties.up]

    def execute(self, context):
        from . import live
        data = basis.active_camera(context).data
        owner, name = {'ISO': (data.lens_gen, "iso"), 'SHUTTER': (data.lens_gen, "shutter"),
                       'WHITE': (data.lens_gen, "kelvin"), 'APERTURE': (data.dof, "aperture_fstop")}[self.setting]
        now, series = getattr(owner, name), SERIES[self.setting]
        if self.up:
            value = next((v for v in series if v > now * 1.01), None)
        else:
            value = next((v for v in reversed(series) if v < now * 0.99), None)
        if value is None:
            return {'CANCELLED'}
        setattr(owner, name, value)
        live.changed(data)
        return {'FINISHED'}


def measure(context, camera):
    """Average brightness and color of a tiny render, weighted to the middle like a camera's meter."""
    import numpy as np
    source = context.scene
    active, scene = source.camera, source.copy()
    path = os.path.join(tempfile.mkdtemp(prefix="camera_gen_"), "meter.exr")
    image = None
    try:
        r = scene.render
        scene.camera = camera
        for mark in scene.timeline_markers:        # a camera marker would take over
            mark.camera = None
        # hands off the camera's own render setup: this scene is only for the test
        scene.lens_gen.setup_camera, scene.lens_gen.own_active = camera, False
        r.resolution_percentage = max(1, min(100, round(12800 / max(r.resolution_x, r.resolution_y))))
        r.use_border = r.use_compositing = r.use_sequencer = r.use_motion_blur = r.film_transparent = False
        if r.engine == 'CYCLES':
            scene.cycles.samples, scene.cycles.use_denoising = 16, False
        elif hasattr(scene, "eevee"):
            scene.eevee.taa_render_samples = 8
        bpy.ops.render.render(scene=scene.name)
        compat.still_format(scene, 'OPEN_EXR')
        r.image_settings.color_depth = '32'
        bpy.data.images['Render Result'].save_render(path, scene=scene)
        image = bpy.data.images.load(path)
        image.colorspace_settings.is_data = True
        w, h = image.size
        px = np.empty(w * h * image.channels, dtype=np.float32)
        image.pixels.foreach_get(px)
        px = np.clip(np.nan_to_num(px.reshape(h, w, -1)[..., :3]), 0, 1000)
    finally:
        if image:
            bpy.data.images.remove(image)
        bpy.data.scenes.remove(scene)
        if source.camera != active:        # after a render Blender goes to the camera of the last marker
            source.camera = active
        for f in (path, os.path.dirname(path)):
            if os.path.isfile(f):
                os.remove(f)
            elif os.path.isdir(f):
                os.rmdir(f)
    y, x = np.mgrid[-1:1:h * 1j, -1:1:w * 1j]
    weight = np.exp(-(x * x + y * y))
    light = px @ np.array([0.2126, 0.7152, 0.0722])
    level = float(2 ** ((np.log2(light + 1e-4) * weight).sum() / weight.sum()))
    color = [float((px[..., c] * weight).sum() / weight.sum()) for c in range(3)]
    return level, color


class LENSGEN_OT_measure(basis._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.measure"
    bl_label = "Measure Light"
    bl_description = ("Look through the camera with a tiny render and find the correct brightness for these "
                      "settings. Do it again when the light in your scene changes")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import live
        camera = basis.active_camera(context)
        if context.window:
            context.window.cursor_set('WAIT')
        try:
            level, color = measure(context, camera)
        except RuntimeError as exc:
            self.report({'WARNING'}, "Could not measure the light. " + str(exc).strip())
            return {'CANCELLED'}
        finally:
            if context.window:
                context.window.cursor_set('DEFAULT')
        if level <= 2e-4:
            self.report({'WARNING'}, "The picture is black. Add a light first")
            return {'CANCELLED'}
        s, dof = camera.data.lens_gen, camera.data.dof
        s.solving = True
        try:
            s.brightness = _clamp(log2(GREY / level), -20, 20)
            s.light_color = color
            s.light_ev = camera_ev(dof.aperture_fstop, s.shutter, s.iso)
            s.measured = s.light_set = True
        finally:
            s.solving = False
        live.changed(camera.data)
        self.report({'INFO'}, "Light measured: these settings are now correct")
        return {'FINISHED'}


classes = (LENSGEN_OT_quick_start, LENSGEN_OT_stop, LENSGEN_OT_measure)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
