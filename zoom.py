"""Perspective dolly zoom with a reversible focal-length driver."""

import bpy
from mathutils import Vector

from . import compat, moves


PRESETS = {'ZOOM_IN', 'ZOOM_OUT'}
FOCAL_PATH = '["lg_focal"]'


def _animates_lens(binding):
    # Empty channels can remain after keys are removed. Sampled curves and
    # curves with effective modifiers still need protection.
    return any(fc.data_path == "lens" and not fc.is_empty
               for fc in compat.action_curves(binding))


def _strips_animate_lens(strips):
    for strip in strips:
        if strip.type == 'CLIP' and _animates_lens(strip):
            return True
        if strip.type == 'META' and _strips_animate_lens(strip.strips):
            return True
    return False


def _driver(data):
    ad = data.animation_data
    if ad:
        return next((fc for fc in ad.drivers if fc.data_path == "lens"), None)


def _source(fc, obj):
    if fc and fc.driver.type == 'AVERAGE' and len(fc.driver.variables) == 1:
        var = fc.driver.variables[0]
        target = var.targets[0]
        if var.type == 'SINGLE_PROP' and target.id == obj and target.data_path == FOCAL_PATH:
            return target


def validate(data, current, zoom):
    previous = current.target if current else None
    was_zoom = previous is not None and "base_lens" in previous
    if was_zoom != zoom and current:
        raise ValueError("Remove the current move before switching to or from dolly zoom")
    if not zoom:
        return
    if data.type != 'PERSP':
        raise ValueError("Dolly zoom needs a perspective camera")
    if not compat.editable(data) or data.users > 1:
        raise ValueError("Use local, single-user camera data for dolly zoom")
    if not data.lens_gen.move_target:
        raise ValueError("Choose a subject in Look At for dolly zoom")
    ad = data.animation_data
    if _animates_lens(ad):
        raise ValueError("This camera already has focal length animation")
    if ad and any(_strips_animate_lens(track.strips) for track in ad.nla_tracks):
        raise ValueError("This camera already has focal length animation in the NLA")
    driver = _driver(data)
    if was_zoom and not _source(driver, previous):
        raise ValueError("The lens driver changed. Remove the move first")
    if driver and not was_zoom:
        raise ValueError("This camera already has a lens driver")
    return previous["base_lens"] if was_zoom else data.lens


def samples(context, settings, start_pose, lens):
    origin, rotation, _ = start_pose
    forward = rotation @ Vector((0, 0, -1))
    limits = settings.id_data.bl_rna.properties["lens"]
    sign = 1 if settings.move_preset == 'ZOOM_IN' else -1
    positions, rotations, focals = [], [], []
    for i in range(settings.move_duration + 1):
        context.scene.frame_set(settings.move_start + i)
        graph = context.evaluated_depsgraph_get()
        subject = settings.move_target.evaluated_get(graph).matrix_world.translation
        if i == 0:
            ray = subject - origin
            depth = ray.dot(forward)
            if depth <= 0.001:
                raise ValueError("Place the target in front of the camera")
        t = moves.ease(i / settings.move_duration, settings.move_easing)
        scale = 1 - sign * settings.move_amount * t / depth
        focal = lens * scale
        if scale <= 0 or not limits.hard_min <= focal <= limits.hard_max:
            raise ValueError("Reduce the amount to keep the target in front and the lens in range")
        # Move parallel to the optical axis. A constant lens/depth also keeps
        # an off-axis point at the same image coordinates, including lens shift.
        positions.append(subject - ray + forward * (depth * (1 - scale)))
        rotations.append(rotation)
        focals.append((focal,))
    return {"location": positions, "rotation_quaternion": rotations, FOCAL_PATH: focals}


def connect(data, obj, previous):
    if previous:
        _source(_driver(data), previous).id = obj
        return
    fc = data.driver_add("lens")
    try:
        fc.driver.type = 'AVERAGE'
        variable = fc.driver.variables.new()
        variable.type = 'SINGLE_PROP'
        variable.targets[0].id = obj
        variable.targets[0].data_path = FOCAL_PATH
    except Exception:
        data.driver_remove("lens")
        raise


def disconnect(data, obj):
    if "base_lens" in obj and _source(_driver(data), obj):
        data.driver_remove("lens")
        data.lens = obj["base_lens"]


def set_lens(camera, lens):
    """Another lens while a dolly zoom runs: scale the whole zoom, so that it begins with this lens."""
    fc = _driver(camera.data)
    obj = fc.driver.variables[0].targets[0].id if fc and fc.driver.variables else None
    if obj is None or "base_lens" not in obj or not _source(fc, obj):
        return
    held = [c for c in camera.constraints if c.type == 'COPY_TRANSFORMS' and c.target == obj]
    if any(c.type == 'COPY_TRANSFORMS' and c.target == obj for other in bpy.data.objects
           if other.type == 'CAMERA' and other.data != camera.data for c in other.constraints):
        shared, obj = obj, compat.copy_helper(obj)         # a duplicated camera must not change the first one
        _source(fc, shared).id = obj
        for con in held:
            con.target = obj
    factor = lens / obj["base_lens"]
    for curve in compat.action_curves(obj.animation_data):
        if curve.data_path == FOCAL_PATH:
            for key in curve.keyframe_points:
                key.co.y *= factor
                key.handle_left.y *= factor
                key.handle_right.y *= factor
            curve.update()
    obj["base_lens"] = float(lens)
    obj["lg_focal"] *= factor
    if obj.animation_data and obj.animation_data.action:
        obj.animation_data.action.update_tag()
    obj.update_tag()
