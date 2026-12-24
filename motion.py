"""Non-destructive camera layers. Only generated helpers receive motion keys."""

from contextlib import contextmanager

import bpy
from mathutils import Quaternion, Vector

from . import compat, moves, ops, shake, zoom


def layer(camera, kind):
    return next((c for c in camera.constraints if c.type == 'COPY_TRANSFORMS' and
                 c.target and c.target.get("lens_gen_layer") == kind), None)


def helper(scene, kind):
    obj = bpy.data.objects.new("Camera " + kind.replace("_", " ").title(), None)
    obj["lens_gen_layer"] = kind
    obj.empty_display_size = 0.08
    obj.hide_select = True
    obj.hide_render = True
    scene.collection.objects.link(obj)
    return obj


def path_helpers(rider):
    return [c.target for c in rider.constraints if c.type in {'TRACK_TO', 'COPY_LOCATION'}
            and c.target and c.target.get("lens_gen_layer") in {'PATH_AIM', 'PATH_POSITION'}]


def discard(obj):
    # A duplicated camera or another constraint may still need this helper.
    if obj.users > len(obj.users_collection) or obj.children:
        return
    # Check camera constraints explicitly before deleting a shared layer.
    if any(c.type == 'COPY_TRANSFORMS' and c.target == obj
           for other in bpy.data.objects if other.type == 'CAMERA' for c in other.constraints):
        return
    extras = path_helpers(obj)
    action = obj.animation_data.action if obj.animation_data else None
    bpy.data.objects.remove(obj, do_unlink=True)
    for extra in extras:
        discard(extra)
    if action and action.users == 0 and action.get("lens_gen_generated"):
        bpy.data.actions.remove(action)


def attach(camera, obj):
    kind = obj["lens_gen_layer"]
    con = layer(camera, kind)
    if con:
        previous = con.target
        con.target = obj
        discard(previous)
        return
    con = camera.constraints.new('COPY_TRANSFORMS')
    try:
        con.name = "Camera Gen " + kind.title()
        con.target = obj
        if kind == 'SHAKE':
            compat.mix_after(con)
        shake_layer = layer(camera, 'SHAKE')
        if shake_layer and kind != 'SHAKE':
            camera.constraints.move(len(camera.constraints) - 1, camera.constraints.find(shake_layer.name))
    except Exception:
        camera.constraints.remove(con)
        raise


def detach(camera, kind):
    con = layer(camera, kind)
    if not con:
        raise ValueError("There is no such layer on this camera")
    obj = con.target
    camera.constraints.remove(con)
    discard(obj)


@contextmanager
def timeline(scene):
    frame, subframe, camera = scene.frame_current, scene.frame_subframe, scene.camera
    try:
        yield
    finally:
        scene.frame_set(frame, subframe=subframe)
        scene.camera = camera


def world(context, obj):
    return obj.evaluated_get(context.evaluated_depsgraph_get()).matrix_world.copy()


def check_target(context, camera, target):
    if target is None:
        return
    if context.view_layer.objects.get(target.name) != target:
        raise ValueError("Pick a target in the active view layer")
    obj = target
    while obj:
        if obj == camera or obj.get("lens_gen_layer"):
            raise ValueError("Pick a target independent of the camera rig")
        obj = obj.parent


def anchor(context, camera):
    current = layer(camera, 'MOVE')
    if current:
        obj = current.target
        return Vector(obj["origin"]), Quaternion(obj["orientation"]), obj["distance"]
    shake_layer = layer(camera, 'SHAKE')
    if shake_layer:
        muted = shake_layer.mute
        shake_layer.mute = True
    try:
        matrix = world(context, camera)
        dof = camera.data.dof
        distance = dof.focus_distance
        if dof.focus_object:
            distance = (world(context, dof.focus_object).translation - matrix.translation).length
        return matrix.translation, matrix.to_quaternion(), max(0.01, distance)
    finally:
        if shake_layer:
            shake_layer.mute = muted


def write_keys(scene, owner, start, channels, loop=False):
    """Write dense linear samples in bulk to an unused data block."""
    curves = compat.new_curves(owner, owner.name + " Keys")
    owner.animation_data.action["lens_gen_generated"] = True
    linear = bpy.types.Keyframe.bl_rna.properties["interpolation"].enum_items['LINEAR'].value
    for path, rows in channels.items():
        for index, values in enumerate(zip(*rows)):
            fc = curves.new(path, index=index)
            points = fc.keyframe_points
            points.add(len(values))
            coords = [n for frame, value in enumerate(values, start) for n in (compat.key_time(scene, frame), value)]
            points.foreach_set("co", coords)
            points.foreach_set("interpolation", [linear] * len(values))
            if loop:
                fc.modifiers.new('CYCLES')
            fc.update()
    owner.animation_data.action.update_tag()
    owner.update_tag()


def transform_keys(samples):
    positions, rotations = [], []
    for p, q in samples:
        if rotations and q.dot(rotations[-1]) < 0:
            q.negate()
        positions.append(p)
        rotations.append(q)
    return {"location": positions, "rotation_quaternion": rotations}


def move_samples(context, settings, start_pose):
    origin, initial, distance = start_pose
    target = settings.move_target
    pivot = Vector((0, 0, -distance))
    for i in range(settings.move_duration + 1):
        t = moves.ease(i / settings.move_duration, settings.move_easing)
        if target:
            context.scene.frame_set(settings.move_start + i)
            point = world(context, target).translation
            if i == 0:
                pivot = initial.inverted() @ (point - origin)
        offset, rotation = moves.pose(settings.move_preset, t, settings.move_amount, pivot)
        position = origin + initial @ offset
        if target:
            weight = moves.ease(min(1, 4 * t), 'SMOOTH')
            if settings.move_category == 'TURN':
                rotation = moves.aim(initial, point - position, weight) @ rotation
            else:
                rotation = moves.aim(initial @ rotation, point - position, weight)
        else:
            rotation = initial @ rotation
        yield position, rotation


def apply_move(context, camera):
    if layer(camera, 'PATH'):
        raise ValueError("Leave the path before applying a camera move")
    s = camera.data.lens_gen
    if s.move_start + s.move_duration > 1048574:
        raise ValueError("Shorten the move to fit Blender's frame range")
    check_target(context, camera, s.move_target)
    current = layer(camera, 'MOVE')
    lens = zoom.validate(camera.data, current, s.move_preset in zoom.PRESETS)
    start = anchor(context, camera)
    with timeline(context.scene):
        if lens:
            channels = zoom.samples(context, s, start, lens)
        else:
            channels = transform_keys(move_samples(context, s, start))
    obj = helper(context.scene, 'MOVE')
    try:
        obj["origin"], obj["orientation"], obj["distance"] = list(start[0]), list(start[1]), start[2]
        obj.rotation_mode = 'QUATERNION'
        if lens:
            obj["base_lens"] = obj["lg_focal"] = float(lens)
        write_keys(context.scene, obj, s.move_start, channels)
        if lens:
            zoom.connect(camera.data, obj, current.target if current else None)
        try:
            attach(camera, obj)
        except Exception:
            zoom.disconnect(camera.data, obj)
            raise
    except Exception:
        discard(obj)
        raise


class _CameraTool(ops._NeedsCamera):
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        camera = ops.active_camera(context)
        return camera is not None and compat.editable(camera) and context.mode == 'OBJECT'

    def execute(self, context):
        camera = ops.active_camera(context)
        if context.view_layer.objects.get(camera.name) != camera:
            self.report({'WARNING'}, "Include the camera in this view layer first")
            return {'CANCELLED'}
        try:
            self.run(context, camera)
            context.view_layer.update()
        except Exception as exc:
            self.report({'WARNING'}, str(exc) or "Check the camera and target")
            return {'CANCELLED'}
        return {'FINISHED'}


class LENSGEN_OT_move(_CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.move"
    bl_label = "Apply Move"
    bl_description = ("Use the current view as the first pose. Update resamples the target from the "
                      "original pose. The move takes over framing until removed and keeps existing keys")

    def run(self, context, camera):
        apply_move(context, camera)


class LENSGEN_OT_remove_move(_CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.remove_move"
    bl_label = "Remove Move"
    bl_description = "Remove the move and return to the underlying camera animation"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and layer(context.scene.camera, 'MOVE') is not None

    def run(self, context, camera):
        zoom.disconnect(camera.data, layer(camera, 'MOVE').target)
        detach(camera, 'MOVE')


class LENSGEN_OT_shake(_CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.shake"
    bl_label = "Apply Shake"
    bl_description = "Layer repeating local shake over the existing shot, including paths and moves"

    def run(self, context, camera):
        s = camera.data.lens_gen
        obj = helper(context.scene, 'SHAKE')
        try:
            write_keys(context.scene, obj, s.shake_start, shake.samples(context.scene, s), loop=True)
            attach(camera, obj)
        except Exception:
            discard(obj)
            raise


class LENSGEN_OT_remove_shake(_CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.remove_shake"
    bl_label = "Remove Shake"
    bl_description = "Remove only the shake layer"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and layer(context.scene.camera, 'SHAKE') is not None

    def run(self, context, camera):
        detach(camera, 'SHAKE')


classes = (LENSGEN_OT_move, LENSGEN_OT_remove_move, LENSGEN_OT_shake, LENSGEN_OT_remove_shake)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
