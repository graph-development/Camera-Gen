"""Render Setup: size, shape, frame rate, render region and color, and a memory of them per camera."""

import json
from fractions import Fraction

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty

from . import compat, exposure, library, ops

SIZES = {'4K': 3840, '2K': 2560, '1080': 1920, '720': 1280}
SIZE_NAMES = {'4K': "4K", '2K': "2K", '1080': "1080p", '720': "720p"}
# id: (label, ratio, what it is for). 2.388 is what cinema really uses for "2.39:1" (3840 x 1608).
SHAPES = {
    '16:9': ("16:9", 16 / 9, "Wide: YouTube, TV and most screens"),
    '9:16': ("9:16", 9 / 16, "Tall: Reels, Stories and TikTok"),
    '1:1': ("1:1", 1.0, "Square: feed posts and products"),
    '4:5': ("4:5", 4 / 5, "Portrait: Instagram feed"),
    '2.39:1': ("2.39:1", 2.388, "Cinema scope: very wide film look"),
    '1.85:1': ("1.85:1", 1.85, "Cinema flat: classic film look"),
}
RATES = {'23.98': (24, 1.001), '24': (24, 1.0), '25': (25, 1.0), '29.97': (30, 1.001), '30': (30, 1.0),
         '50': (50, 1.0), '60': (60, 1.0)}


# ---------------------------------------------------------------- size and shape

def pixels(size, shape):
    """Width and height. The size names the 16:9 picture; other shapes keep its long or short side."""
    wide, ratio = SIZES[size], SHAPES[shape][1]
    if ratio >= 16 / 9 - 1e-6:
        return wide, 2 * round(wide / ratio / 2)
    short = wide * 9 // 16
    return short, 2 * round(short / ratio / 2)


def current(render):
    """(size, shape) of the scene, with None where it is something else."""
    now = (render.resolution_x, render.resolution_y)
    for size in SIZES:
        for shape in SHAPES:
            if pixels(size, shape) == now:
                return size, shape
    ratio = now[0] / now[1]
    return None, next((k for k, v in SHAPES.items() if abs(v[1] / ratio - 1) < 0.004), None)


def nearest_size(render):
    size, _shape = current(render)
    if size:
        return size
    r = render.resolution_x / render.resolution_y
    wide = render.resolution_x if r >= 16 / 9 else min(render.resolution_x, render.resolution_y) * 16 / 9
    return min(SIZES, key=lambda k: abs(SIZES[k] - wide))


def set_pixels(render, size, shape):
    render.resolution_x, render.resolution_y = pixels(size, shape)
    render.pixel_aspect_x = render.pixel_aspect_y = 1.0


# ---------------------------------------------------------------- frame rate

def rate_key(render):
    """The button for the current rate. The same rate can be stored in several ways: 30 / 1.001 or 30000 / 1001."""
    real = render.fps / render.fps_base
    return next((k for k, (fps, base) in RATES.items() if abs(real - fps / base) < 1e-3), None)


def _counted(fps, base):
    """Pictures per second as people count them: 29.97 is 30."""
    real = fps / base
    whole = max(1, round(real))
    if abs(real / whole - 1) < 0.002:
        return Fraction(whole)
    return max(Fraction(1, 1000), Fraction(real).limit_denominator(1000))


def _speed(total):
    """A speed that Blender can store: it takes whole numbers from 1 to 900."""
    if total > 1:
        return 1 / _speed(1 / total)
    return max(Fraction(1, 900), total.limit_denominator(900))


def set_frame_rate(scene, fps, base):
    """Change the frame rate. With Keep the Same Speed on, everything still takes as many seconds."""
    r = scene.render
    ratio = _counted(fps, base) / _counted(r.fps, r.fps_base)
    r.fps, r.fps_base = fps, base
    if not scene.lens_gen.keep_speed or ratio == 1:
        return
    total = _speed(Fraction(r.frame_map_new, r.frame_map_old) * ratio)
    r.frame_map_new, r.frame_map_old = total.numerator, total.denominator
    k = float(ratio)

    def moved(frame):
        return int(frame * k + 0.5)
    first, last = moved(scene.frame_start), moved(scene.frame_end)
    scene.frame_start, scene.frame_end = first, max(first, last)
    own = scene.lens_gen.own_active            # then the change is only for this camera
    for shot in scene.lens_gen.shots:
        if shot.camera and (shot.camera == scene.camera if own else not shot.camera.data.lens_gen.own_setup):
            shot.start, shot.end = moved(shot.start), moved(shot.end)
    for marker in () if own else scene.timeline_markers:
        marker.frame = moved(marker.frame)
    scene.frame_set(moved(scene.frame_current))


# ---------------------------------------------------------------- color

def is_brand_color(scene):
    v = scene.view_settings
    return (v.view_transform == 'Standard' and v.look == 'None' and abs(v.gamma - 1) < 1e-4
            and abs(exposure.base_exposure(scene)) < 1e-4)


# ---------------------------------------------------------------- one setup per camera

SCENE_FIELDS = ("frame_start", "frame_end")
RENDER_FIELDS = ("resolution_x", "resolution_y", "resolution_percentage", "pixel_aspect_x", "pixel_aspect_y",
                 "fps", "fps_base", "frame_map_old", "frame_map_new", "use_border", "border_min_x",
                 "border_min_y", "border_max_x", "border_max_y", "use_crop_to_border")
VIEW_FIELDS = ("view_transform", "look", "gamma")
PRESET_FIELDS = ("resolution_x", "resolution_y", "resolution_percentage", "pixel_aspect_x", "pixel_aspect_y",
                 "fps", "fps_base")


def capture(scene, preset=False):
    """The render setup as plain values. Presets leave out what belongs to one project."""
    names = PRESET_FIELDS if preset else RENDER_FIELDS
    data = {k: getattr(scene.render, k) for k in names}
    data.update({k: getattr(scene.view_settings, k) for k in VIEW_FIELDS})
    if not preset:
        data.update({k: getattr(scene, k) for k in SCENE_FIELDS})
    data["exposure"] = exposure.base_exposure(scene)
    return data


def restore(scene, data):
    for owner, names in ((scene.render, RENDER_FIELDS), (scene.view_settings, VIEW_FIELDS), (scene, SCENE_FIELDS)):
        for k in names:
            if k in data and getattr(owner, k) != data[k]:
                try:
                    setattr(owner, k, data[k])
                except TypeError:           # a view or look that this Blender does not have
                    pass
    if "exposure" in data:
        exposure.set_base_exposure(scene, data["exposure"])


def _load(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def store(scene, data):
    """Keep the render setup that is on the scene now in this camera. A camera from another file stays as it is."""
    now = json.dumps(capture(scene))
    if compat.editable(data) and data.lens_gen.setup != now:
        data.lens_gen.setup = now


_last = {}          # the setup of each scene at the last look


def _follow(scene):
    """Store every change right away, because a copy of the camera takes the stored setup along."""
    now = scene.camera.data.name, json.dumps(capture(scene))
    if _last.get(scene.name) != now:       # only its own changes: two scenes may share the camera
        store(scene, scene.camera.data)
        _last[scene.name] = now


def forget():
    """Another project was opened, or something was undone."""
    _last.clear()


def frames(scene, camera):
    """(first, last) frame of a camera. With its own render setup it can have its own."""
    st, own = scene.lens_gen, camera.data.lens_gen.own_setup
    if camera != st.setup_camera and (own or st.own_active):       # not the setup that is on the scene
        data = _load(camera.data.lens_gen.setup if own else st.shared_setup)
        if data:
            return data.get("frame_start", scene.frame_start), data.get("frame_end", scene.frame_end)
    return scene.frame_start, scene.frame_end


def switch(scene):
    """The active camera changed: put its render setup on the scene and remember the one before."""
    st, cam = scene.lens_gen, scene.camera
    if st.setup_camera == cam:
        if cam is not None and st.own_active:
            _follow(scene)
        return
    before = st.setup_camera
    if not st.own_active:
        st.shared_setup = json.dumps(capture(scene))
    elif before is not None and before.type == 'CAMERA':     # None: that camera was deleted
        store(scene, before.data)
    st.setup_camera = cam
    own = cam is not None and cam.type == 'CAMERA' and cam.data.lens_gen.own_setup
    was, st.own_active = st.own_active, own
    if own or was:
        data = _load(cam.data.lens_gen.setup if own else st.shared_setup)
        if data:
            restore(scene, data)


def own_setup_changed(self, context):
    """The toggle in the panel."""
    scene = context.scene
    st, cam = scene.lens_gen, scene.camera
    if cam is None or cam.data != self.id_data:
        return
    st.setup_camera, st.own_active = cam, self.own_setup
    now = capture(scene)
    if self.own_setup:
        st.shared_setup = json.dumps(now)
        self.setup = st.shared_setup
    else:
        self.setup = ""
        shared = _load(st.shared_setup)
        if shared:
            restore(scene, shared)


# ---------------------------------------------------------------- buttons

class _NeedsScene:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.scene is not None and compat.editable(context.scene)


class LENSGEN_OT_resolution(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.resolution"
    bl_label = "Set Picture Size"

    size: StringProperty(name="Size", options={'SKIP_SAVE'})
    shape: StringProperty(name="Shape", options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        size = properties.size or nearest_size(context.scene.render)
        shape = properties.shape or current(context.scene.render)[1] or '16:9'
        w, h = pixels(size, shape)
        return (SHAPES[shape][2] + ". " if properties.shape else "") + f"{w} x {h} pixels"

    def execute(self, context):
        render = context.scene.render
        size = self.size or nearest_size(render)
        shape = self.shape or current(render)[1] or '16:9'
        if size not in SIZES or shape not in SHAPES:
            return {'CANCELLED'}
        set_pixels(render, size, shape)
        return {'FINISHED'}


class LENSGEN_OT_half_size(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.half_size"
    bl_label = "Half Size Test"
    bl_description = "Render at half the width and height: about four times faster. Click again for full size"

    def execute(self, context):
        r = context.scene.render
        r.resolution_percentage = 100 if r.resolution_percentage == 50 else 50
        return {'FINISHED'}


class LENSGEN_OT_frame_rate(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.frame_rate"
    bl_label = "Set Frame Rate"
    bl_description = "Change how many pictures there are in one second"

    rate: EnumProperty(name="Frame Rate", items=[(k, k + " fps", "") for k in RATES], default='24')

    def execute(self, context):
        set_frame_rate(context.scene, *RATES[self.rate])
        return {'FINISHED'}


class LENSGEN_OT_region(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.region"
    bl_label = "Draw Region"
    bl_description = "Drag a box in the camera view. Only that part is rendered"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        region = next(r for r in context.area.regions if r.type == 'WINDOW')
        with context.temp_override(region=region):
            context.space_data.region_3d.view_perspective = 'CAMERA'
            bpy.ops.view3d.render_border('INVOKE_DEFAULT')
        return {'FINISHED'}


class LENSGEN_OT_region_clear(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.region_clear"
    bl_label = "Whole Picture"
    bl_description = "Remove the region and render the whole picture again"

    def execute(self, context):
        r = context.scene.render
        r.use_border = r.use_crop_to_border = False
        r.border_min_x = r.border_min_y = 0
        r.border_max_x = r.border_max_y = 1
        return {'FINISHED'}


class LENSGEN_OT_brand_colors(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.brand_colors"
    bl_label = "Brand Colors"
    bl_description = "Show colors exactly as you picked them: Standard view, no look, exposure 0 and gamma 1"

    def execute(self, context):
        v = context.scene.view_settings
        v.view_transform = 'Standard'
        v.look = 'None'
        v.gamma = 1.0
        exposure.set_base_exposure(context.scene, 0.0)
        return {'FINISHED'}


class LENSGEN_OT_setup_save(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.setup_save"
    bl_label = "Save Render Setup"
    bl_description = "Save size, shape, frame rate and color to use in any project"

    name: StringProperty(name="Name", default="My Setup", options={'TEXTEDIT_UPDATE'})

    def invoke(self, context, event):
        library.load_user()
        self.name = library.free_name("My Setup", library.setups())
        return context.window_manager.invoke_props_dialog(self)

    def check(self, context):
        return True                        # draw again while the name is typed

    def draw(self, context):
        self.layout.prop(self, "name")
        if (self.name.strip() or "My Setup") in library.setups():
            self.layout.label(text="This replaces your saved setup", icon='INFO')

    def execute(self, context):
        name = self.name.strip() or "My Setup"
        known, before = name in library.setups(), library.problem[0]
        try:
            library.save_setup(name, capture(context.scene, preset=True))
        except OSError as exc:
            self.report({'ERROR'}, f"Could not save the setup. {exc}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{'Replaced' if known else 'Saved'} {name}")
        if library.problem[0] != before:
            self.report({'WARNING'}, library.problem[0])
        return {'FINISHED'}


class LENSGEN_OT_setup_use(_NeedsScene, bpy.types.Operator):
    bl_idname = "lens_gen.setup_use"
    bl_label = "Use Render Setup"
    bl_description = "Put this saved setup on the scene"

    name: StringProperty()

    def execute(self, context):
        data = library.setups().get(self.name)
        if data is None:
            return {'CANCELLED'}
        data = dict(data)
        fps, base = data.pop("fps", None), data.pop("fps_base", 1.0)
        restore(context.scene, data)
        if fps:
            set_frame_rate(context.scene, fps, base)
        return {'FINISHED'}


class LENSGEN_OT_setup_delete(bpy.types.Operator):
    bl_idname = "lens_gen.setup_delete"
    bl_label = "Delete Saved Setup"
    bl_description = "Delete this saved setup. Your scene does not change"

    name: StringProperty()

    def execute(self, context):
        try:
            return {'FINISHED'} if library.delete_setup(self.name) else {'CANCELLED'}
        except OSError as exc:
            self.report({'ERROR'}, f"Could not delete the setup. {exc}")
            return {'CANCELLED'}


classes = (LENSGEN_OT_resolution, LENSGEN_OT_half_size, LENSGEN_OT_frame_rate, LENSGEN_OT_region,
           LENSGEN_OT_region_clear, LENSGEN_OT_brand_colors, LENSGEN_OT_setup_save, LENSGEN_OT_setup_use,
           LENSGEN_OT_setup_delete)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
