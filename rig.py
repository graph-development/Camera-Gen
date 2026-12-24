# SPDX-License-Identifier: GPL-3.0-or-later
"""Camera Rig: dolly, crane, orbit, boom, aim target and shake on one set of sliders.

It moved here from Motion Forge and keeps the same property and operator names, so projects made
there open and stay editable. A Motion Forge from before the move still brings its own copy; while
that one is on, we use it instead of registering a second one.
"""

import math

import bpy
from bpy.app.handlers import persistent
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       PointerProperty)
from bpy.types import Operator, PropertyGroup

from . import compat

TRACK_CONSTRAINT_NAME = "Rig_Damped_Track"
PROP = "motion_cam_rig"


def is_rig(obj):
    cfg = getattr(obj, PROP, None)
    return bool(cfg and obj.type == "CAMERA" and cfg.is_rig_camera)


def resolve_rig_camera(context):
    """The rig camera of the active object or rig part, or the scene camera when that is a rig."""
    obj = context.active_object
    if obj:
        if is_rig(obj):
            return obj
        cam = getattr(getattr(obj, PROP, None), "rig_camera", None)
        if cam and is_rig(cam):
            return cam
    cam = context.scene.camera
    return cam if cam and is_rig(cam) else None


SHAKE_NAME = "RigHandheldShake"

# (rig part attribute, target data path, index, rig setting path). Each one becomes
# a driver, so keyframed sliders move the rig in playback and renders.
DRIVEN_CHANNELS = (
    ("dolly_obj", "location", 0, "motion_cam_rig.dolly_location[0]"),
    ("dolly_obj", "location", 1, "motion_cam_rig.dolly_location[1]"),
    ("dolly_obj", "location", 2, "motion_cam_rig.dolly_location[2]"),
    ("dolly_obj", "rotation_euler", 2, "motion_cam_rig.dolly_heading"),
    ("crane_obj", "location", 2, "motion_cam_rig.crane_height"),
    ("crane_obj", "rotation_euler", 0, "motion_cam_rig.crane_pitch"),
    ("crane_obj", "rotation_euler", 2, "motion_cam_rig.crane_swing"),
    ("orbit_obj", "rotation_euler", 0, "motion_cam_rig.orbit_pitch"),
    ("orbit_obj", "rotation_euler", 2, "motion_cam_rig.orbit_yaw"),
    ("CAMERA", "location", 2, "motion_cam_rig.boom_distance"),
    ("CAMERA", "rotation_euler", 2, "motion_cam_rig.local_roll"),
)
# Lens, f-stop and focus distance are not driven: a driver from the camera
# object onto its own camera data is a dependency cycle. The panel shows the
# camera's own (animatable) settings instead, and Keyframe Rig keys them there.


def _rig_part(cam_obj, attr):
    if attr == "CAMERA":
        return cam_obj
    if attr == "CAMERA_DATA":
        return cam_obj.data
    return getattr(cam_obj.motion_cam_rig, attr, None)


def _has_driver(owner, data_path, index):
    ad = owner.animation_data
    if ad is None:
        return False
    for fc in ad.drivers:
        if fc.data_path == data_path and (index < 0 or fc.array_index == index):
            return True
    return False


def ensure_rig_drivers(cam_obj):
    for attr, data_path, index, source in DRIVEN_CHANNELS:
        owner = _rig_part(cam_obj, attr)
        if owner is None or _has_driver(owner, data_path, index):
            continue
        fc = owner.driver_add(data_path, index) if index >= 0 else owner.driver_add(data_path)
        drv = fc.driver
        drv.type = "SCRIPTED"
        var = drv.variables.new()
        var.name = "v"
        var.type = "SINGLE_PROP"
        var.targets[0].id = cam_obj
        var.targets[0].data_path = source
        drv.expression = "v"


def _action_fcurves(obj, create=False):
    """F-Curves of an object's action, for legacy (4.2) and layered (4.4+) actions."""
    if obj.animation_data is None:
        if not create:
            return None
        obj.animation_data_create()
    ad = obj.animation_data
    if ad.action is None:
        if not create:
            return None
        ad.action = bpy.data.actions.new(name=f"{obj.name}_Shake")
    action = ad.action
    if hasattr(action, "fcurve_ensure_for_datablock"):
        if create:
            action.fcurve_ensure_for_datablock(obj, "location", index=0)
        try:
            from bpy_extras import anim_utils
            bag = anim_utils.action_get_channelbag_for_slot(action, ad.action_slot)
            return bag.fcurves if bag is not None else None
        except (ImportError, AttributeError):
            return None
    return action.fcurves


def _update_shake_modifiers(cam_obj, cfg):
    """Noise modifiers on the Shake empty's own channels, so shake never fights the rig drivers."""
    shake = cfg.shake_obj
    if shake is None:
        return
    fcurves = _action_fcurves(shake, create=cfg.enable_shake)
    if fcurves is None:
        return
    channels = [
        ("location", 0, cfg.shake_pos_amp, 0.0),
        ("location", 1, cfg.shake_pos_amp, 17.3),
        ("location", 2, cfg.shake_pos_amp, 41.9),
        ("rotation_euler", 0, cfg.shake_rot_amp, 73.1),
        ("rotation_euler", 1, cfg.shake_rot_amp, 109.7),
        ("rotation_euler", 2, cfg.shake_rot_amp * 0.65, 149.3),
    ]
    scale_val = max(0.05, 24.0 / max(0.1, cfg.shake_frequency))
    for data_path, idx, strength, phase_offset in channels:
        fcu = next((f for f in fcurves if f.data_path == data_path and f.array_index == idx), None)
        if fcu is None:
            if not cfg.enable_shake:
                continue
            action = shake.animation_data.action
            if hasattr(action, "fcurve_ensure_for_datablock"):
                fcu = action.fcurve_ensure_for_datablock(shake, data_path, index=idx)
            else:
                fcu = fcurves.new(data_path=data_path, index=idx)
        if not len(fcu.keyframe_points):
            fcu.keyframe_points.insert(1.0, 0.0)
        noise_mod = next((m for m in fcu.modifiers if m.type == "NOISE" and m.name == SHAKE_NAME), None)
        if noise_mod is None:
            noise_mod = fcu.modifiers.new(type="NOISE")
            noise_mod.name = SHAKE_NAME
        noise_mod.mute = not cfg.enable_shake
        noise_mod.scale = scale_val
        noise_mod.strength = strength
        noise_mod.phase = float(cfg.shake_seed) * 13.7 + phase_offset
        noise_mod.depth = 2


def _track(cam_obj, cfg):
    """Damped Track toward the target empty."""
    con = cam_obj.constraints.get(TRACK_CONSTRAINT_NAME)
    if cfg.enable_target_track and cfg.target_obj:
        if not con or con.type != "DAMPED_TRACK":
            con = cam_obj.constraints.new(type="DAMPED_TRACK")
            con.name = TRACK_CONSTRAINT_NAME
        con.target = cfg.target_obj
        con.track_axis = "TRACK_NEGATIVE_Z"
        con.influence = cfg.track_influence
    elif con:
        con.influence = 0.0


def _focus(cam_obj, cfg):
    dof = cam_obj.data.dof
    dof.use_dof = cfg.use_dof
    dof.focus_object = cfg.target_obj if cfg.auto_focus_target and cfg.target_obj else None


def _guides(cam_obj, cfg):
    cam = cam_obj.data
    cam.show_composition_thirds = cfg.show_thirds
    cam.show_composition_golden = cfg.show_golden
    cam.show_composition_center = cfg.show_center
    cam.show_safe_areas = cfg.show_safe_areas
    cam.passepartout_alpha = cfg.passepartout_alpha


def sync_camera_rig(cam_obj):
    """Set everything the drivers don't cover."""
    if not cam_obj or not is_rig(cam_obj):
        return
    cfg = cam_obj.motion_cam_rig
    ensure_rig_drivers(cam_obj)
    for part in (_track, _focus, _guides, _update_shake_modifiers):
        part(cam_obj, cfg)
    cam_obj.update_tag()


def _changed(part=None):
    """Each slider only touches its own part: turning the orbit never resets guides or focus."""
    def update(self, _context):
        obj = self.id_data
        cam_obj = obj if obj.type == "CAMERA" else obj.motion_cam_rig.rig_camera
        if not cam_obj or not is_rig(cam_obj):
            return
        ensure_rig_drivers(cam_obj)
        if part:
            part(cam_obj, cam_obj.motion_cam_rig)
        cam_obj.update_tag()
    return update


# ---------------------------------------------------------------------------
# Property Group
# ---------------------------------------------------------------------------

class MOTIONCAM_PG_RigSettings(PropertyGroup):
    is_rig_camera: BoolProperty(default=False, options={"HIDDEN"})
    rig_camera: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    root_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    dolly_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    crane_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    orbit_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    target_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})
    shake_obj: PointerProperty(type=bpy.types.Object, options={"HIDDEN"})

    # Dolly Controls
    dolly_location: FloatVectorProperty(
        name="Dolly Position",
        subtype="TRANSLATION",
        default=(0.0, 0.0, 0.0),
        update=_changed(),
    )
    dolly_heading: FloatProperty(
        name="Dolly Heading",
        subtype="ANGLE",
        default=0.0,
        update=_changed(),
    )

    # Crane Controls
    crane_height: FloatProperty(
        name="Crane Height",
        subtype="DISTANCE",
        default=1.5,
        update=_changed(),
    )
    crane_pitch: FloatProperty(
        name="Crane Arm Pitch",
        subtype="ANGLE",
        default=0.0,
        update=_changed(),
    )
    crane_swing: FloatProperty(
        name="Crane Arm Swing",
        subtype="ANGLE",
        default=0.0,
        update=_changed(),
    )

    # Orbit & Boom Controls
    orbit_yaw: FloatProperty(
        name="Orbit Yaw",
        subtype="ANGLE",
        default=math.radians(35.0),
        update=_changed(),
    )
    orbit_pitch: FloatProperty(
        name="Orbit Pitch",
        subtype="ANGLE",
        default=math.radians(70.0),
        update=_changed(),
    )
    boom_distance: FloatProperty(
        name="Boom Distance",
        subtype="DISTANCE",
        default=6.0,
        min=0.05,
        update=_changed(),
    )
    local_roll: FloatProperty(
        name="Dutch Roll",
        subtype="ANGLE",
        default=0.0,
        update=_changed(),
    )

    # Target & Focus Controls
    enable_target_track: BoolProperty(
        name="Aim at Target",
        default=True,
        update=_changed(_track),
    )
    track_influence: FloatProperty(
        name="Track Influence",
        subtype="FACTOR",
        default=1.0,
        min=0.0,
        max=1.0,
        update=_changed(_track),
    )
    use_dof: BoolProperty(
        name="Depth of Field",
        default=True,
        update=_changed(_focus),
    )
    auto_focus_target: BoolProperty(
        name="Auto-Focus on Target",
        default=True,
        update=_changed(_focus),
    )
    focus_distance: FloatProperty(
        name="Manual Focus Distance",
        subtype="DISTANCE",
        default=6.0,
        min=0.01,
        update=_changed(),
    )
    aperture_fstop: FloatProperty(
        name="Aperture F-Stop",
        default=2.8,
        min=0.1,
        max=64.0,
        update=_changed(),
    )

    # Lens & Composition Guides
    focal_length: FloatProperty(
        name="Focal Length (mm)",
        default=50.0,
        min=1.0,
        max=2000.0,
        update=_changed(),
    )
    show_thirds: BoolProperty(
        name="Rule of Thirds",
        default=True,
        update=_changed(_guides),
    )
    show_golden: BoolProperty(
        name="Golden Ratio",
        default=False,
        update=_changed(_guides),
    )
    show_center: BoolProperty(
        name="Center Cross",
        default=False,
        update=_changed(_guides),
    )
    show_safe_areas: BoolProperty(
        name="Safe Areas",
        default=False,
        update=_changed(_guides),
    )
    passepartout_alpha: FloatProperty(
        name="Passepartout",
        subtype="FACTOR",
        default=0.75,
        min=0.0,
        max=1.0,
        update=_changed(_guides),
    )

    # Procedural Handheld Shake
    enable_shake: BoolProperty(
        name="Handheld Shake",
        default=False,
        update=_changed(_update_shake_modifiers),
    )
    shake_pos_amp: FloatProperty(
        name="Position Amplitude",
        subtype="DISTANCE",
        default=0.03,
        min=0.0,
        update=_changed(_update_shake_modifiers),
    )
    shake_rot_amp: FloatProperty(
        name="Rotation Amplitude",
        subtype="ANGLE",
        default=math.radians(0.6),
        min=0.0,
        update=_changed(_update_shake_modifiers),
    )
    shake_frequency: FloatProperty(
        name="Frequency (Hz)",
        default=1.5,
        min=0.1,
        max=30.0,
        update=_changed(_update_shake_modifiers),
    )
    shake_seed: IntProperty(
        name="Shake Seed",
        default=1,
        update=_changed(_update_shake_modifiers),
    )


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MOTIONCAM_OT_CreateRig(Operator):
    bl_idname = "motion_camera_rig.create_rig"
    bl_label = "Create Camera Rig"
    bl_description = "Add a camera on a dolly, crane and orbit arm that aims at a target. It is placed at the selected object"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        subject = context.active_object
        base_loc = (subject.matrix_world.translation.copy() if subject and subject.select_get()
                    else context.scene.cursor.location.copy())

        # 1. Root Empty
        root = bpy.data.objects.new("CameraRig_Root", None)
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = 0.8
        root.location = base_loc
        context.collection.objects.link(root)

        # 2. Dolly Empty
        dolly = bpy.data.objects.new("CameraRig_Dolly", None)
        dolly.empty_display_type = "ARROWS"
        dolly.empty_display_size = 0.6
        dolly.parent = root
        context.collection.objects.link(dolly)

        # 3. Crane Empty
        crane = bpy.data.objects.new("CameraRig_Crane", None)
        crane.empty_display_type = "SINGLE_ARROW"
        crane.empty_display_size = 0.6
        crane.parent = dolly
        context.collection.objects.link(crane)

        # 4. Orbit Pivot Empty
        orbit = bpy.data.objects.new("CameraRig_Orbit", None)
        orbit.empty_display_type = "SPHERE"
        orbit.empty_display_size = 0.45
        orbit.parent = crane
        context.collection.objects.link(orbit)

        # 5. Aim Target Empty
        target = bpy.data.objects.new("CameraRig_Target", None)
        target.empty_display_type = "PLAIN_AXES"
        target.empty_display_size = 0.35
        target.parent = root
        target.location = (0.0, 0.0, 1.5)
        context.collection.objects.link(target)

        # 6. Shake Empty: carries the handheld noise, so it never fights the drivers
        shake = bpy.data.objects.new("CameraRig_Shake", None)
        shake.empty_display_type = "PLAIN_AXES"
        shake.empty_display_size = 0.2
        shake.parent = orbit
        context.collection.objects.link(shake)

        # 7. Camera Object
        cam_data = bpy.data.cameras.new("CameraRig_CameraData")
        cam_obj = bpy.data.objects.new("CameraRig_Camera", cam_data)
        cam_obj.parent = shake
        context.collection.objects.link(cam_obj)

        # Link references across all rig parts
        for part in (root, dolly, crane, orbit, target, shake, cam_obj):
            part.motion_cam_rig.rig_camera = cam_obj

        cfg = cam_obj.motion_cam_rig
        cfg.is_rig_camera = True
        cfg.root_obj = root
        cfg.dolly_obj = dolly
        cfg.crane_obj = crane
        cfg.orbit_obj = orbit
        cfg.target_obj = target
        cfg.shake_obj = shake
        cam_data.lens = cfg.focal_length
        cam_data.dof.aperture_fstop = cfg.aperture_fstop
        cam_data.dof.focus_distance = cfg.focus_distance

        sync_camera_rig(cam_obj)
        context.scene.camera = cam_obj

        bpy.ops.object.select_all(action="DESELECT")
        cam_obj.select_set(True)
        context.view_layer.objects.active = cam_obj
        self.report({"INFO"}, "Created Camera Rig and set it as the scene camera")
        return {"FINISHED"}


class MOTIONCAM_OT_SelectPart(Operator):
    bl_idname = "motion_camera_rig.select_part"
    bl_label = "Select Rig Part"
    bl_description = "Select this part of the rig in the 3D view"
    bl_options = {"REGISTER", "UNDO"}

    part: EnumProperty(
        items=[
            ("ROOT", "Root", ""),
            ("DOLLY", "Dolly", ""),
            ("CRANE", "Crane", ""),
            ("ORBIT", "Orbit", ""),
            ("TARGET", "Target", ""),
            ("CAMERA", "Camera", ""),
        ]
    )

    @classmethod
    def poll(cls, context):
        return resolve_rig_camera(context) is not None

    def execute(self, context):
        cam_obj = resolve_rig_camera(context)
        cfg = cam_obj.motion_cam_rig
        mapping = {
            "ROOT": cfg.root_obj,
            "DOLLY": cfg.dolly_obj,
            "CRANE": cfg.crane_obj,
            "ORBIT": cfg.orbit_obj,
            "TARGET": cfg.target_obj,
            "CAMERA": cam_obj,
        }
        chosen = mapping.get(self.part)
        if not chosen:
            return {"CANCELLED"}

        bpy.ops.object.select_all(action="DESELECT")
        chosen.select_set(True)
        context.view_layer.objects.active = chosen
        return {"FINISHED"}


class MOTIONCAM_OT_SnapTargetToSelected(Operator):
    bl_idname = "motion_camera_rig.snap_target_to_selected"
    bl_label = "Snap Target to Selected"
    bl_description = "Move the target to the selected object"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return resolve_rig_camera(context) is not None and context.active_object is not None

    def execute(self, context):
        cam_obj = resolve_rig_camera(context)
        cfg = cam_obj.motion_cam_rig
        target = cfg.target_obj
        active = context.active_object

        # Find a selected object that is not part of the rig itself
        rig_parts = {cfg.root_obj, cfg.dolly_obj, cfg.crane_obj, cfg.orbit_obj, cfg.target_obj,
                     cfg.shake_obj, cam_obj}
        subject = None
        for obj in context.selected_objects:
            if obj not in rig_parts:
                subject = obj
                break

        if not subject or not target:
            self.report({"WARNING"}, "Select the object to aim at first")
            return {"CANCELLED"}

        target.matrix_world.translation = subject.matrix_world.translation.copy()
        self.report({"INFO"}, f"Snapped Camera Target to '{subject.name}'")
        return {"FINISHED"}


class MOTIONCAM_OT_KeyframeRig(Operator):
    bl_idname = "motion_camera_rig.keyframe_rig"
    bl_label = "Keyframe All Rig Controls"
    bl_description = "Add a key for every rig slider, the lens, the aperture and the focus at the current frame"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return resolve_rig_camera(context) is not None

    def execute(self, context):
        cam_obj = resolve_rig_camera(context)
        frame = compat.key_time(context.scene)
        props = (
            "dolly_location",
            "dolly_heading",
            "crane_height",
            "crane_pitch",
            "crane_swing",
            "orbit_yaw",
            "orbit_pitch",
            "boom_distance",
            "local_roll",
        )
        for prop_name in props:
            cam_obj.motion_cam_rig.keyframe_insert(data_path=prop_name, frame=frame)
        cam_obj.data.keyframe_insert(data_path="lens", frame=frame)
        cam_obj.data.keyframe_insert(data_path="dof.aperture_fstop", frame=frame)
        if cam_obj.data.dof.focus_object is None:
            cam_obj.data.keyframe_insert(data_path="dof.focus_distance", frame=frame)

        self.report({"INFO"}, f"Keyed the whole rig at frame {context.scene.frame_current}")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

CLASSES = (
    MOTIONCAM_PG_RigSettings,
    MOTIONCAM_OT_CreateRig,
    MOTIONCAM_OT_SelectPart,
    MOTIONCAM_OT_SnapTargetToSelected,
    MOTIONCAM_OT_KeyframeRig,
)


def ready():
    return hasattr(bpy.types.Object, PROP)


def ensure():
    """Register the rig when nobody provides it right now."""
    if ready():
        return
    _remove()        # leftovers, when another copy replaced ours and has gone since
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    setattr(bpy.types.Object, PROP, PointerProperty(type=MOTIONCAM_PG_RigSettings))


def _ours():
    """False while the property belongs to the copy of an old Motion Forge."""
    prop = bpy.types.Object.bl_rna.properties.get(PROP)
    return bool(prop and MOTIONCAM_PG_RigSettings.is_registered
                and prop.fixed_type == MOTIONCAM_PG_RigSettings.bl_rna)


def _remove():
    if _ours():
        delattr(bpy.types.Object, PROP)
    for cls in reversed(CLASSES):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)


@persistent
def _on_load(*_args):
    ensure()


class LENSGEN_OT_rig_restore(Operator):
    bl_idname = "lens_gen.rig_restore"
    bl_label = "Turn On Camera Rig"
    bl_description = "Turn the Camera Rig back on after another add-on switched it off"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        ensure()
        return {'FINISHED'}


def register():
    bpy.utils.register_class(LENSGEN_OT_rig_restore)
    ensure()
    bpy.app.handlers.load_post.insert(0, _on_load)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    _remove()
    bpy.utils.unregister_class(LENSGEN_OT_rig_restore)
