import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty, StringProperty)

from . import (exposure, finish, focus, follow_rig, lenses, library, live, moves, optics, output, overlay, shake,
               shots)


# ---------------------------------------------------------------- per camera

def _path_changed(self, context):
    # Tag the source on manual edits without writing RNA or forcing evaluation.
    data = self.id_data
    if data.is_evaluated:
        return
    data.update_tag()

    # Unkeyed properties have no animation pass to refresh the offset drivers.
    # Follow the active rig's constraints instead of searching all objects.
    scene = getattr(context, "scene", None)
    if scene and scene.camera and scene.camera.data == data:
        from . import motion
        path = motion.layer(scene.camera, 'PATH')
        if path:
            rider = path.target
            rider.update_tag()
            for helper in motion.path_helpers(rider):
                helper.update_tag()


def _character_changed(self, context):
    if self.updating:
        return
    for scene in bpy.data.scenes:
        cam = scene.camera
        if cam is not None and cam.type == 'CAMERA' and cam.data == self.id_data:
            if self.use_character and not finish.is_installed(scene):
                finish.install(scene)
            finish.sync(scene, force=True)


def _manual_changed(self, context):
    if self.solving:
        return
    if self.use_manual:
        scene = next((s for s in bpy.data.scenes if s.camera and s.camera.data == self.id_data), context.scene)
        exposure.begin(scene, self.id_data)
    live.changed(self.id_data)


def _redraw(self, context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _auto(what, how):
    return BoolProperty(name="Auto " + what, description=how, update=_manual_changed)


def _amount(name, desc, low=0.0):
    return FloatProperty(name=name, description=desc, default=0.0, min=low, max=1.0,
                         soft_min=low, soft_max=1.0, subtype='FACTOR', update=_character_changed)


def _use_marker_get(self):
    obj = _owner(self)
    return obj is not None and focus.marker(obj) is not None


def _owner(settings):
    cam = settings.id_data
    return next((o for o in bpy.data.objects if o.data == cam), None)


def _use_marker_set(self, value):
    obj = _owner(self)
    if obj is not None:
        focus.set_marker(obj, value)


def _sensor_items(self, context):
    items = [(k, name, f"{w:g} x {h:g} mm") for k, (name, w, h) in lenses.SENSORS.items()]
    return items + [('CUSTOM', "Custom", "Your own sensor size")]


def _sensor_get(self):
    keys = list(lenses.SENSORS) + ['CUSTOM']
    return keys.index(optics.sensor_key(self.id_data))


def _sensor_set(self, value):
    keys = list(lenses.SENSORS) + ['CUSTOM']
    optics.set_sensor(self.id_data, keys[value])


class LENSGEN_PG_camera(bpy.types.PropertyGroup):
    move_category: EnumProperty(name="Category", items=moves.CATEGORIES, update=moves.reset_move,
                                description="Group of moves to browse", options=set())
    move_preset: EnumProperty(name="Move", items=moves.items, options=set())
    move_start: IntProperty(name="Start", default=1, min=-1048574, max=1048574,
                            description="First frame of the move", options=set())
    move_duration: IntProperty(name="Frames", default=72, min=1, max=10000,
                               description="Number of frames from start to finish", options=set())
    move_amount: FloatProperty(name="Amount", default=1, min=0, max=12, soft_max=4,
                               description="Travel in scene units or multiples of a 30 degree turn", options=set())
    move_easing: EnumProperty(name="Timing", items=moves.EASING, options=set())
    move_target: PointerProperty(name="Look At", type=bpy.types.Object,
                                 description="Optional subject to follow. Turns add to the aim")
    shake_preset: EnumProperty(name="Shake", items=shake.PRESETS, options=set())
    shake_strength: FloatProperty(name="Strength", default=1, min=0, soft_max=3, max=20,
                                  description="Scale both movement and rotation", options=set())
    shake_speed: FloatProperty(name="Speed", default=1, min=0.1, soft_max=3, max=10,
                               description="Rate of the shake relative to the scene frame rate", options=set())
    shake_seed: IntProperty(name="Seed", default=1, min=0, description="Choose a different noise pattern",
                            options=set())
    shake_start: IntProperty(name="Start", default=1, min=-1048574, max=1048574, options=set(),
                             description="First frame of the repeating pattern")
    shake_loop: IntProperty(name="Loop", default=96, min=8, max=10000, options=set(),
                            description="Number of frames before the pattern repeats")
    path_curve: PointerProperty(name="Curve", type=bpy.types.Object, poll=lambda self, obj: obj.type == 'CURVE',
                                description="Curve for the camera to ride")
    path_target: PointerProperty(name="Look At", type=bpy.types.Object,
                                 description="Aim at this subject or leave empty to look along the curve")
    path_progress: FloatProperty(name="Progress", default=0, min=0, max=1, precision=3,
                                 update=_path_changed,
                                 description="Position along the curve from start to end. Key this to travel")
    path_ahead: FloatProperty(name="Look Ahead", default=0.05, min=0.001, max=0.5, precision=3,
                              update=_path_changed,
                              description="Fraction of the path to look ahead when no target is set")
    look: StringProperty(name="Look", description="Id of the last look used on this camera")
    look_name: StringProperty(name="Look Name")
    updating: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    use_character: BoolProperty(name="Lens Character", default=True, update=_character_changed,
                                description="Add this camera's lens character in the compositor")
    distortion: _amount("Distortion", "Barrel (+) or pincushion (-) distortion", -1.0)
    ca: _amount("Color Fringes", "Chromatic aberration: red and blue edges toward the corners")
    vignette: _amount("Vignette", "Darker corners")
    bloom: _amount("Bloom", "Soft glow around bright parts")
    halation: _amount("Halation", "Red-orange film glow around highlights")
    streaks: _amount("Streaks", "Horizontal flares from bright lights, like anamorphic lenses")
    streak_color: FloatVectorProperty(name="Streak Color", subtype='COLOR', size=3, min=0.0, max=1.0,
                                      default=(0.35, 0.6, 1.0), update=_character_changed)
    softness: _amount("Diffusion", "Mist filter: lifts and softens the picture")
    warmth: _amount("Warmth", "Warm (+) or cool (-) tint", -1.0)
    grain: _amount("Grain", "Film grain (changes every frame)")
    sensor: EnumProperty(name="Sensor", description="Camera body (sets the sensor size)",
                         items=_sensor_items, get=_sensor_get, set=_sensor_set)
    # Manual Mode
    use_manual: BoolProperty(name="Manual Mode", update=_manual_changed,
                             description="Set brightness, blur and grain with ISO, shutter and aperture, like on a "
                                         "real camera. Turning it on does not change your picture")
    iso: FloatProperty(name="ISO", default=100, min=25, max=102400, soft_min=100, soft_max=12800, precision=0,
                       step=1000, update=_manual_changed,
                       description="Sensitivity. Double it for a picture twice as bright. Above 400 adds grain")
    shutter: FloatProperty(name="Shutter", default=48, min=0.05, max=8000, soft_min=1, soft_max=2000, precision=0,
                           step=100, update=_manual_changed,
                           description="Part of a second the shutter is open: 50 means 1/50 s. A higher number is "
                                       "darker and freezes movement, a lower number is brighter with more motion blur")
    kelvin: FloatProperty(name="White Balance", default=6500, min=1800, max=20000, soft_min=2500, soft_max=12000,
                          precision=0, step=5000, update=_manual_changed,
                          description="In Kelvin. 6500 is neutral, higher is warmer and lower is cooler")
    tint: FloatProperty(name="Tint", default=0, min=-150, max=150, precision=0, step=100, update=_manual_changed,
                        description="Green (-) or magenta (+)")
    compensation: FloatProperty(name="Brightness", default=0, min=-10, max=10, soft_min=-3, soft_max=3,
                                step=10, precision=1, update=_manual_changed,
                                description="How many stops brighter or darker the Auto settings should expose")
    auto_iso: _auto("ISO", "Let ISO keep the picture correctly exposed")
    auto_shutter: _auto("Shutter", "Let the shutter keep the picture correctly exposed")
    auto_aperture: _auto("Aperture", "Let the aperture keep the picture correctly exposed")
    auto_white: _auto("White Balance", "Take the color out of the light. Needs Measure Light")
    iso_grain: BoolProperty(name="Grain from ISO", default=True, update=_manual_changed,
                            description="Add film grain when ISO is above 400")
    blur: BoolProperty(name="Motion Blur", default=True, update=_manual_changed,
                       description="Blur moving things by the shutter time")
    light_ev: FloatProperty(options={'HIDDEN'})            # the light in the scene, as an exposure value
    light_set: BoolProperty(options={'HIDDEN'})
    light_color: FloatVectorProperty(size=3, default=(1, 1, 1), options={'HIDDEN'})
    brightness: FloatProperty(options={'HIDDEN'})          # view exposure at which a measured scene is correct
    measured: BoolProperty(options={'HIDDEN'})
    solving: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    # render setup
    own_setup: BoolProperty(name="Only for This Camera", update=output.own_setup_changed,
                            description="This camera remembers its own size, frame rate, region and color. They come "
                                        "back whenever it is the active camera")
    setup: StringProperty(options={'HIDDEN'})
    # focus
    focus_follow: BoolProperty(name="Follow the Object", default=True,
                               description="Keep the focus on the clicked spot when the object moves or bends. Off "
                                           "keeps the focus at one distance")
    focus_frames: IntProperty(name="Focus Speed", default=24, min=1, soft_max=120, max=10000, options=set(),
                              description="How many frames the next smooth focus change takes. Fewer is faster")
    # guides
    guide_spiral: BoolProperty(name="Golden Spiral", update=_redraw,
                               description="Put the subject where the spiral ends")
    guide_flip_x: BoolProperty(name="Flip Sideways", update=_redraw, description="Mirror the spiral left to right")
    guide_flip_y: BoolProperty(name="Flip Upside Down", update=_redraw, description="Mirror the spiral top to bottom")
    guide_grid: BoolProperty(name="Own Grid", update=_redraw, description="A grid with your own columns and rows")
    guide_columns: IntProperty(name="Columns", default=4, min=1, max=50, soft_max=16, update=_redraw)
    guide_rows: IntProperty(name="Rows", default=4, min=1, max=50, soft_max=16, update=_redraw)
    guide_crop: EnumProperty(name="Crop Lines", update=_redraw,
                             description="Show how this picture looks when it is cropped to another shape",
                             items=[(k, "None" if k == 'NONE' else k, "") for k in overlay.CROPS])
    guide_dim: FloatProperty(name="Darken Outside", default=0.5, min=0, max=1, subtype='FACTOR', update=_redraw,
                             description="Darken what the crop cuts away")
    guide_color: FloatVectorProperty(name="Color", size=4, subtype='COLOR', min=0, max=1, default=(1, 1, 1, 0.6),
                                     update=_redraw, description="Color of the spiral, grid and crop lines")
    # rig
    rig_subject: PointerProperty(name="Subject", type=bpy.types.Object, update=follow_rig.subject_changed,
                                 poll=lambda self, obj: obj.type != 'CAMERA' and not obj.get("lens_gen_layer"),
                                 description="The object the rig looks at and follows")
    rig_turn: BoolProperty(name="Turn with Subject", update=follow_rig.turn_changed,
                           description="The camera turns when the subject turns, for example behind a driving car")
    use_marker: BoolProperty(name="Focus Marker", description="Focus on a marker you can move and animate",
                             get=_use_marker_get, set=_use_marker_set)


# ---------------------------------------------------------------- the browser

_items = []


def _icon_value(name):
    return bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items[name].value


def _family_items(self, context):
    items = [('ALL', "All Lenses", "Every look", 'PRESET', 0)]
    items += [(k, n, d, i, n_ + 1) for n_, (k, n, d, i) in enumerate(lenses.FAMILIES)]
    items.append((library.MINE, "My Lenses", "Looks you saved", 'BOOKMARKS', len(items)))
    return items


def _look_items(self, context):
    global _items
    looks = library.filtered(self.family, self.search)
    items = []
    for i, look in enumerate(looks):
        icon = library.icon(look) or _icon_value('OUTLINER_OB_CAMERA')
        items.append((look['id'], look['name'], look['desc'], icon, i))
    _items = items or [('NONE', "No lenses", "Nothing matches", _icon_value('INFO'), 0)]
    return _items


def _first(self):
    looks = library.filtered(self.family, self.search)
    self.picking = True
    try:
        if looks:
            self.look = looks[0]['id']
    finally:
        self.picking = False


def _filter_changed(self, context):
    _first(self)


def _look_picked(self, context):
    if self.picking or not self.auto_apply:
        return
    cam = context.scene.camera
    look = library.get(self.look)
    if look and cam is not None and cam.type == 'CAMERA':
        optics.apply(cam, look, context.scene)


class LENSGEN_PG_browser(bpy.types.PropertyGroup):
    family: EnumProperty(name="Family", items=_family_items, update=_filter_changed)
    search: StringProperty(name="Search", description="Find a look by name", options={'TEXTEDIT_UPDATE'},
                           update=_filter_changed)
    look: EnumProperty(name="Lens", items=_look_items, update=_look_picked)
    picking: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    auto_apply: BoolProperty(name="Apply on Click", default=True,
                             description="Put a look on the active camera as soon as you pick it")
    save_name: StringProperty(name="Name", default="My Lens")


# ---------------------------------------------------------------- per scene

class LENSGEN_PG_shot(bpy.types.PropertyGroup):
    use: BoolProperty(name="Render", default=True, description="Render this shot with Render All")
    camera: PointerProperty(type=bpy.types.Object)
    start: IntProperty(name="First Frame", default=1, min=-1048574, max=1048574)
    end: IntProperty(name="Last Frame", default=250, min=-1048574, max=1048574)


class LENSGEN_PG_scene(bpy.types.PropertyGroup):
    tab: EnumProperty(name="Section", items=[
        ('LENS', "Lens", "Manual Mode, lens looks, focus and lens character"),
        ('MOVE', "Move", "Camera moves, shake, path and bake"),
        ('RIG', "Rig", "Film an object: go around it with the mouse, and follow it"),
        ('RENDER', "Render", "Size, shape, frame rate, region, color and all shots")])
    focus_view: BoolProperty(name="Focus View", update=_redraw,
                             description="Color what is not sharp: blue is too close, red is too far away")
    keep_speed: BoolProperty(name="Keep the Same Speed", default=True, options=set(),
                             description="Everything takes as many seconds as before, and the scene gets more or "
                                         "fewer frames")
    shots: CollectionProperty(type=LENSGEN_PG_shot)
    shot: IntProperty(update=shots.picked)
    shot_folder: StringProperty(name="Folder", subtype='DIR_PATH', default="//shots/",
                                description="Where Render All saves. // is the folder of your project")
    # what the scene had before Manual Mode, so turning it off brings it back
    manual_on: BoolProperty(options={'HIDDEN'})
    base_exposure: FloatProperty(name="Exposure", min=-32, max=32, soft_min=-10, soft_max=10, options={'HIDDEN'})
    base_blur: BoolProperty(options={'HIDDEN'})
    base_shutter: FloatProperty(options={'HIDDEN'})
    base_white_on: BoolProperty(options={'HIDDEN'})
    base_white: FloatVectorProperty(size=3, options={'HIDDEN'})
    # which camera's render setup is on the scene
    setup_camera: PointerProperty(type=bpy.types.Object)
    own_active: BoolProperty(options={'HIDDEN'})
    shared_setup: StringProperty(options={'HIDDEN'})


classes = (LENSGEN_PG_camera, LENSGEN_PG_browser, LENSGEN_PG_shot, LENSGEN_PG_scene)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Camera.lens_gen = PointerProperty(type=LENSGEN_PG_camera)
    bpy.types.Scene.lens_gen = PointerProperty(type=LENSGEN_PG_scene)
    bpy.types.WindowManager.lens_gen = PointerProperty(type=LENSGEN_PG_browser)


def unregister():
    del bpy.types.WindowManager.lens_gen
    del bpy.types.Scene.lens_gen
    del bpy.types.Camera.lens_gen
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
