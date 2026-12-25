"""The Rig tab: a camera that circles its subject, frames it and follows it.

The rig is a layer on the camera you already have, like the moves and the shake, so removing it brings
the old view back. A pivot sits in the middle of the subject and turns, and the camera hangs on it.
The settings are custom properties of the pivot: they can be keyed, and a project keeps working on a
computer without this add-on.
"""

import math
import time

import bpy
from bpy.props import EnumProperty
from bpy_extras import view3d_utils
from mathutils import Euler, Vector

from . import compat, focus, motion, ops, rig

SETTINGS = {
    "around": (math.radians(35), -math.tau * 100, math.tau * 100, -math.pi, math.pi, 'ANGLE',
               "Circle around the subject. 0 is the front"),
    "height": (math.radians(15), -math.pi / 2, math.pi / 2, -math.pi / 2, math.pi / 2, 'ANGLE',
               "0 is level with the subject, 90 looks straight down on it"),
    "distance": (6.0, 0.001, 1e6, 0.1, 100.0, 'DISTANCE', "How far the camera is from the middle of the subject"),
    "tilt": (0.0, -math.tau, math.tau, -math.pi / 2, math.pi / 2, 'ANGLE', "Lean the camera to one side"),
    "side": (0.0, -10.0, 10.0, -0.5, 0.5, 'NONE', "Move the subject to the left or right in the picture"),
    "up": (0.0, -10.0, 10.0, -0.5, 0.5, 'NONE', "Move the subject down or up in the picture"),
}
VIEWS = (('FRONT', "Front", 0, 0), ('CORNER', "Corner", 35, 15), ('SIDE', "Side", 90, 0),
         ('LOW', "Low", None, -12), ('HIGH', "High", None, 40), ('TOP', "Top", None, 90))
SIZES = (('WIDE', "Wide", 0.35, "The subject with a lot of room around it"),
         ('MEDIUM', "Medium", 0.75, "The whole subject fills most of the picture"),
         ('CLOSE', "Close", 1.5, "Go close, only a part of the subject is in the picture"))
NO_SUBJECT = {'CAMERA', 'LIGHT', 'SPEAKER', 'LIGHT_PROBE'}


# ---------------------------------------------------------------- the parts

def pivot_of(camera):
    """The pivot of the rig on this camera, or None."""
    con = motion.layer(camera, 'RIG') if camera else None
    return con.target.parent if con else None


def _constraint(pivot, kind):
    return next((c for c in pivot.constraints if c.type == kind), None)


def shared_with(camera):
    """Another camera on the same rig: happens when a camera is duplicated."""
    con = motion.layer(camera, 'RIG')
    for other in bpy.data.objects:
        if other.type == 'CAMERA' and other != camera:
            found = motion.layer(other, 'RIG')
            if found and found.target == con.target:
                return other
    return None


def _drive(obj, path, index, expression, pivot, *names):
    driver = obj.driver_add(path, index).driver
    driver.type = 'SCRIPTED'
    for name in names:
        var = driver.variables.new()
        var.name = name
        var.type = 'SINGLE_PROP'
        var.targets[0].id = pivot
        var.targets[0].data_path = f'["{name}"]'
    driver.expression = expression


def _build(scene):
    """A pivot with its settings, and the arm that carries the camera."""
    pivot = motion.helper(scene, 'RIG_PIVOT')
    for name, (value, low, high, soft_low, soft_high, subtype, text) in SETTINGS.items():
        pivot[name] = float(value)
        pivot.id_properties_ui(name).update(min=low, max=high, soft_min=soft_low, soft_max=soft_high, default=value,
                                            subtype=subtype, description=text)
    con = pivot.constraints.new('COPY_LOCATION')
    con.name = "Follow Subject"
    con = pivot.constraints.new('COPY_ROTATION')
    con.name = "Turn with Subject"
    con.use_x = con.use_y = False
    con.mix_mode = 'ADD'
    con.mute = True
    arm = motion.helper(scene, 'RIG')
    arm.parent = pivot
    _drive(pivot, "rotation_euler", 0, "1.570796327 - height", pivot, "height")
    _drive(pivot, "rotation_euler", 2, "around", pivot, "around")
    _drive(arm, "location", 0, "-side * distance", pivot, "side", "distance")
    _drive(arm, "location", 1, "-up * distance", pivot, "up", "distance")
    _drive(arm, "location", 2, "distance", pivot, "distance")
    _drive(arm, "rotation_euler", 2, "tilt", pivot, "tilt")
    return pivot, arm


def _spot(pivot):
    return _constraint(pivot, 'COPY_LOCATION').target


def _delete(obj):
    action = obj.animation_data.action if obj.animation_data else None
    bpy.data.objects.remove(obj)
    if action and not action.users:
        bpy.data.actions.remove(action)


def remove(camera):
    con = motion.layer(camera, 'RIG')
    arm, others = con.target, shared_with(camera)
    camera.constraints.remove(con)
    if others:
        return
    pivot = arm.parent
    spot = _spot(pivot)
    for obj in (arm, pivot, spot):
        if obj:
            _delete(obj)


# ---------------------------------------------------------------- the subject

def _is_thing(obj):
    """Something to film: no camera, light or helper of ours."""
    ours = ("lens_gen_layer", "lens_gen_marker", "lens_gen_spot")
    return obj.type not in NO_SUBJECT and not any(obj.get(k) for k in ours)


def _rendered():
    """A test for objects: is it switched on for renders in this view layer? Boolean cutters are not."""
    shown = set()

    def walk(layer):
        if not layer.collection.hide_render:
            if not layer.exclude:
                shown.update(layer.collection.objects)
            for child in layer.children:
                walk(child)
    walk(bpy.context.view_layer.layer_collection)
    return lambda obj: obj in shown and not obj.hide_render


def _family(objects):
    """The objects with everything that hangs on them, but without parts that are not in the picture."""
    out, rendered = {}, _rendered()
    for obj in objects:
        parts = [o for o in (obj, *obj.children_recursive) if _is_thing(o)]
        shown = [o for o in parts if rendered(o)]
        for o in (obj, *shown) if shown else parts:        # still all switched off: take it as it is
            out[o] = True
    return list(out)


def _parts(group):
    """What renders show of a collection."""
    yield from (o for o in group.objects if o.type != 'EMPTY' and _is_thing(o) and not o.hide_render)
    for child in group.children:
        if not child.hide_render:
            yield from _parts(child)


def corners(objects):
    """World corners of everything that belongs to the subject, so a car is framed with its wheels."""
    graph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in _family(objects):
        if obj.type == 'EMPTY':
            m, group = obj.evaluated_get(graph).matrix_world, obj.instance_collection
            for part in _parts(group) if group else ():
                points += [m @ (part.matrix_world @ Vector(c) - group.instance_offset) for c in part.bound_box]
        elif any(any(c) for c in obj.bound_box):
            ev = obj.evaluated_get(graph)
            points += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    if not points:                         # a bone, an empty: give it a small size to frame
        p = objects[0].evaluated_get(graph).matrix_world.translation
        points = [p + Vector((x, y, z)) * 0.5 for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    return points


def _middle(points):
    low, high = (Vector(f(p[i] for p in points) for i in range(3)) for f in (min, max))
    return (low + high) / 2


def set_subject(camera, objects):
    """Hang the rig on these objects. It follows the first one."""
    pivot = pivot_of(camera)
    follow = _constraint(pivot, 'COPY_LOCATION')
    spot = follow.target
    before = (spot.parent, motion.world(bpy.context, spot).translation) if spot else None
    if spot is None:                       # new, or somebody deleted it
        spot = motion.helper(bpy.context.scene, 'RIG_SPOT')
        follow.target = spot
    turn = _constraint(pivot, 'COPY_ROTATION')
    if not objects:                        # stay where it is
        focus.stick(spot, motion.world(bpy.context, spot).translation)
        turn.target = None
        return
    points = corners(objects)
    middle = _middle(points)
    focus.stick(spot, middle, objects[0])
    if before and before[0] != objects[0]:
        for cam in [o for o in bpy.data.objects if o.type == 'CAMERA' and pivot_of(o) == pivot]:
            _refocus(cam, *before, middle, objects[0])
    turn.target = objects[0]
    # the corners seen from the subject, to frame it again later
    if len(objects) > 1:
        pivot["group"] = [v for p in points for v in (p - middle)]
    elif "group" in pivot:
        del pivot["group"]


def _refocus(camera, old, place, middle, subject):
    """The focus goes along to the new subject when it was on the old one. Smooth focus changes stay as they are."""
    m = focus.marker(camera)
    if m is None or focus.changes(m):
        return
    on_it = old and m.parent and m.parent in {old, *old.children_recursive}
    # without an old subject, because it was deleted or the field was emptied, the place tells
    if on_it or (motion.world(bpy.context, m).translation - place).length < 1e-3:
        focus.stick(focus.own_marker(camera), middle, subject)


def subject_changed(self, context):
    if _quiet[0]:
        return
    for cam in [o for o in bpy.data.objects if o.data == self.id_data and pivot_of(o)]:
        subject = self.rig_subject
        if subject and not usable(cam, subject):
            _set_quietly(self, "rig_subject", None)
            subject = None
        set_subject(cam, [subject] if subject else [])
        if subject and not keys(pivot_of(cam)):
            size(context.scene, cam, 'MEDIUM')


def turn_changed(self, context):
    """The view stays as it is when this is switched: Around takes over the part of the subject's turn."""
    for cam in [o for o in bpy.data.objects if o.data == self.id_data and pivot_of(o)]:
        pivot = pivot_of(cam)
        con = _constraint(pivot, 'COPY_ROTATION')
        if con.mute == (not self.rig_turn):
            continue
        if con.target and not keys(pivot):
            angle = motion.world(context, con.target).to_euler().z
            pivot["around"] = _short(pivot["around"] - angle if self.rig_turn else pivot["around"] + angle)
        con.mute = not self.rig_turn
        touch(pivot)


_quiet = [False]


def _set_quietly(settings, name, value):
    _quiet[0] = True
    try:
        setattr(settings, name, value)
    finally:
        _quiet[0] = False


def usable(camera, obj):
    """The subject may not hang on the camera or on the rig itself."""
    while obj:
        if obj == camera or obj.type == 'CAMERA' or obj.get("lens_gen_layer"):
            return False
        obj = obj.parent
    return True


def chosen(context, camera):
    """The selected objects to film, the active one first."""
    objs = [o for o in context.selected_objects if _is_thing(o) and usable(camera, o)]
    active = context.view_layer.objects.active
    if active in objs:
        objs.remove(active)
        objs.insert(0, active)
    return objs


# ---------------------------------------------------------------- framing

def _short(angle):
    return (angle + math.pi) % math.tau - math.pi


def touch(pivot):
    pivot.update_tag(refresh={'OBJECT'})


def _seen(pivot, subject, around, height):
    """The corners of the subject as the camera sees them from this side, around the middle."""
    if "group" in pivot:
        values = list(pivot["group"])
        points = [Vector(values[i:i + 3]) for i in range(0, len(values), 3)]
    elif subject:
        points = corners([subject])
        middle = _middle(points)
        points = [p - middle for p in points]
    else:
        points = [Vector((x, y, z)) * 0.5 for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    con = _constraint(pivot, 'COPY_ROTATION')
    if con.target and not con.mute:
        around += motion.world(bpy.context, con.target).to_euler().z
    inverse = Euler((math.pi / 2 - height, 0, around)).to_matrix().inverted()
    return [inverse @ p for p in points]


def _half_frame(scene, data):
    """Half of the picture's width and height, one metre in front of the camera."""
    frame = data.view_frame(scene=scene)
    wide, tall = (max(c[i] for c in frame) - min(c[i] for c in frame) for i in (0, 1))
    if data.type == 'ORTHO':
        return wide / 2, tall / 2
    if data.type == 'PANO':
        return 1.0, tall / wide
    depth = max(1e-6, -frame[0].z)
    return wide / 2 / depth, tall / 2 / depth


def filled(scene, data, points, distance):
    """How much of the picture the subject fills: 1 touches the edge."""
    w, h = _half_frame(scene, data)
    if data.type == 'ORTHO':
        return max(max(abs(p.x) / w, abs(p.y) / h) for p in points)
    return max(max(abs(p.x) / w, abs(p.y) / h) / max(1e-6, distance - p.z) for p in points)


def frame(scene, camera, pivot, points, amount):
    """Go to the distance where the subject fills this much of the picture."""
    data = camera.data
    w, h = _half_frame(scene, data)
    reach = max(p.length for p in points) or 1.0
    if data.type == 'ORTHO':
        data.ortho_scale *= filled(scene, data, points, 1) / amount
        pivot["distance"] = float(max(pivot["distance"], reach * 2))
        return
    need = max(max(abs(p.x) / w, abs(p.y) / h) / amount + p.z for p in points)
    nearest = max(p.z for p in points) + max(data.clip_start * 2, reach * 0.1)
    pivot["distance"] = float(max(need, nearest))


def _low(pivot, points_down, distance, wanted):
    """As low as wanted, but not under the ground the subject stands on."""
    room = max(0.0, points_down * 0.9)
    return max(wanted, -math.asin(min(1.0, room / max(distance, 1e-6))))


def view(scene, camera, name):
    """One of the ready-made sides, with the subject as big in the picture as before."""
    pivot, subject = pivot_of(camera), camera.data.lens_gen.rig_subject
    around, height = next((a, h) for key, _, a, h in VIEWS if key == name)
    around = pivot["around"] if around is None else math.radians(around)
    before = filled(scene, camera.data, _seen(pivot, subject, pivot["around"], pivot["height"]), pivot["distance"])
    height = math.radians(height)
    if height < 0:
        level = _seen(pivot, subject, 0, 0)
        height = _low(pivot, -min(p.y for p in level), pivot["distance"], height)
    # the short way round, also after a full turn
    pivot["around"] = float(pivot["around"] + _short(around - pivot["around"]))
    pivot["height"] = float(height)
    if camera.data.type != 'ORTHO':
        frame(scene, camera, pivot, _seen(pivot, subject, pivot["around"], height), max(0.05, before))
    pivot["tilt"] = 0.0
    touch(pivot)


def size(scene, camera, name):
    pivot = pivot_of(camera)
    points = _seen(pivot, camera.data.lens_gen.rig_subject, pivot["around"], pivot["height"])
    frame(scene, camera, pivot, points, next(s[2] for s in SIZES if s[0] == name))
    touch(pivot)


def create(context, camera, objects):
    """Put a rig on this camera. It stays on its side of the subject when that gives a usable picture."""
    scene, s = context.scene, camera.data.lens_gen
    before = motion.world(context, camera).translation
    look = focus.forward(camera.evaluated_get(context.evaluated_depsgraph_get()))
    pivot, arm = _build(scene)
    motion.attach(camera, arm)
    con = motion.layer(camera, 'RIG')      # the rig is under the moves, the path and the shake
    camera.constraints.move(camera.constraints.find(con.name), _first_layer(camera))
    set_subject(camera, objects)
    _set_quietly(s, "rig_subject", objects[0])
    _constraint(pivot, 'COPY_ROTATION').mute = True
    s.rig_turn = False
    points = corners(objects)
    middle = _middle(points)
    away, reach = before - middle, max((p - middle).length for p in points)
    if reach * 1.1 < away.length < reach * 30 and look.dot(-away.normalized()) > 0.5:
        pivot["around"] = float(math.atan2(away.x, -away.y))
        pivot["height"] = float(math.asin(max(-1, min(1, away.z / away.length))))
        pivot["distance"] = float(away.length)
    else:
        frame(scene, camera, pivot, _seen(pivot, objects[0], pivot["around"], pivot["height"]), 0.75)
    touch(pivot)
    context.view_layer.update()
    dof = camera.data.dof
    if dof.focus_object is None:           # also ready for when depth of field is switched on
        blurry = dof.use_dof
        focus.focus_at(camera, middle, objects[0])
        dof.use_dof = blurry
    return pivot


def _first_layer(camera):
    """Where the first of our layers sits, after the user's own constraints."""
    for n, c in enumerate(camera.constraints):
        if c.type == 'COPY_TRANSFORMS' and c.target and c.target.get("lens_gen_layer"):
            return n
    return len(camera.constraints) - 1


# ---------------------------------------------------------------- keys

def _path(name):
    return f'["{name}"]'


def keys(pivot):
    """The key frames of the rig, or an empty list."""
    ad = pivot.animation_data
    paths = {_path(n) for n in SETTINGS}
    return sorted({k.co.x for fc in (compat.action_curves(ad) if ad else ()) if fc.data_path in paths
                   for k in fc.keyframe_points})


def has_key(scene, pivot, at):
    t = compat.key_time(scene, at)
    return any(abs(k - t) < 0.01 for k in keys(pivot))


def write_key(scene, pivot, at):
    for name in SETTINGS:
        pivot.keyframe_insert(_path(name), frame=compat.key_time(scene, at))


def clear_keys(pivot):
    for name in SETTINGS:
        compat.remove_curve(pivot, _path(name))


def keep(context, pivot):
    """After a change: with Auto Keying it is keyed. Otherwise only Start View and End View save a view."""
    scene = context.scene
    if scene.tool_settings.use_keyframe_insert_auto:
        write_key(scene, pivot, scene.frame_current)


# ---------------------------------------------------------------- buttons

class _OnRig(ops._NeedsCamera):
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return super().poll(context) and pivot_of(context.scene.camera) is not None


class LENSGEN_OT_rig_create(bpy.types.Operator):
    bl_idname = "lens_gen.rig_create"
    bl_label = "Film Selected"
    bl_description = "Put the camera on a rig around the selected object. It keeps looking at the object and follows it"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT' or not chosen(context, context.scene.camera):
            cls.poll_message_set("Select the object you want to film first")
            return False
        return True

    def execute(self, context):
        scene = context.scene
        camera = ops.active_camera(context)
        objects = chosen(context, camera)
        fresh = camera is None
        if fresh:
            data = bpy.data.cameras.new("Camera Gen Camera")
            camera = bpy.data.objects.new("Camera Gen Camera", data)
            scene.collection.objects.link(camera)
            camera.location = (0, 0, 1e6)      # nowhere, so the subject is framed fresh
            scene.camera = camera
            context.view_layer.update()
        if context.view_layer.objects.get(camera.name) != camera:
            self.report({'WARNING'}, "The camera is not in this view layer")
            return {'CANCELLED'}
        if pivot_of(camera):               # already on a rig: go to the new subject, keep the settings
            set_subject(camera, objects)
            _set_quietly(camera.data.lens_gen, "rig_subject", objects[0])
            size(scene, camera, 'MEDIUM')
            keep(context, pivot_of(camera))
        else:
            create(context, camera, objects)
            if fresh:                      # where it stands without the rig
                camera.matrix_world = motion.world(context, camera)
        space = context.space_data
        if space and space.type == 'VIEW_3D' and space.region_3d:
            space.region_3d.view_perspective = 'CAMERA'
        self.report({'INFO'}, f"{camera.name} films {objects[0].name}")
        return {'FINISHED'}


class LENSGEN_OT_rig_remove(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_remove"
    bl_label = "Remove Rig"
    bl_description = "Take the camera off the rig. It goes back to where it was before"

    def execute(self, context):
        remove(context.scene.camera)
        return {'FINISHED'}


class LENSGEN_OT_rig_own(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_own"
    bl_label = "Give This Camera Its Own Rig"
    bl_description = "This camera is a copy and shares its rig with the first one. Give it a rig that moves on its own"

    def execute(self, context):
        camera = context.scene.camera
        if camera.data.users > 1:
            camera.data = camera.data.copy()
        old = pivot_of(camera)
        pivot, arm = _build(context.scene)
        for name in SETTINGS:
            pivot[name] = float(old[name])
        if "group" in old:
            pivot["group"] = list(old["group"])
        for kind in ('COPY_LOCATION', 'COPY_ROTATION'):
            a, b = _constraint(old, kind), _constraint(pivot, kind)
            b.target, b.mute = a.target, a.mute
        spot = _spot(old)
        if spot:                           # a spot of its own, so its subject can change
            new = spot.copy()
            context.scene.collection.objects.link(new)
            _constraint(pivot, 'COPY_LOCATION').target = new
        was = old.animation_data
        if was and was.action:
            now = pivot.animation_data
            now.action = was.action.copy()
            if getattr(was, "action_slot", None):
                now.action_slot = next(x for x in now.action.slots if x.identifier == was.action_slot.identifier)
        motion.layer(camera, 'RIG').target = arm
        context.scene.frame_set(context.scene.frame_current)
        return {'FINISHED'}


class LENSGEN_OT_rig_view(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_view"
    bl_label = "Camera Side"
    bl_description = "Look at the subject from this side"

    side: EnumProperty(items=[(k, n, "") for k, n, _, _ in VIEWS], options={'SKIP_SAVE'})

    def execute(self, context):
        view(context.scene, context.scene.camera, self.side)
        keep(context, pivot_of(context.scene.camera))
        return {'FINISHED'}


class LENSGEN_OT_rig_size(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_size"
    bl_label = "Shot Size"

    size: EnumProperty(items=[(k, n, text) for k, n, _, text in SIZES], options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return next(text for k, _, _, text in SIZES if k == properties.size)

    def execute(self, context):
        size(context.scene, context.scene.camera, self.size)
        keep(context, pivot_of(context.scene.camera))
        return {'FINISHED'}


class LENSGEN_OT_rig_animate(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_animate"
    bl_label = "Animate the Rig"

    action: EnumProperty(items=[('START', "Start View", ""), ('END', "End View", ""), ('TURN', "Full Turn", ""),
                                ('CLEAR', "Remove Animation", "")], options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return {'START': "The shot starts with what the camera sees now",
                'END': "The shot ends with what the camera sees now. Then press Space to play it",
                'TURN': "Circle once around the subject, from the first to the last frame of the scene. It repeats "
                        "without a jump",
                'CLEAR': "Remove the animation of the rig. The camera stays where it is now"}[properties.action]

    def execute(self, context):
        scene, pivot = context.scene, pivot_of(context.scene.camera)
        first, last = scene.frame_start, scene.frame_end
        if self.action in {'START', 'END'}:
            if first == last:
                self.report({'WARNING'}, "The scene has only one frame")
                return {'CANCELLED'}
            write_key(scene, pivot, first if self.action == 'START' else last)
            if self.action == 'START' and not has_key(scene, pivot, last):
                self.report({'INFO'}, "Now move the camera to the last view and click End View")
            elif has_key(scene, pivot, first) and has_key(scene, pivot, last):
                scene.frame_set(first)
                self.report({'INFO'}, "Press Space to play the shot")
            return {'FINISHED'}
        if self.action == 'CLEAR':
            values = {n: float(pivot[n]) for n in SETTINGS}
            clear_keys(pivot)
            for name, value in values.items():
                pivot[name] = value
            touch(pivot)
            return {'FINISHED'}
        start = float(pivot["around"])
        clear_keys(pivot)
        for at, value in ((first, start), (last + 1, start + math.tau)):
            pivot["around"] = value
            pivot.keyframe_insert(_path("around"), frame=compat.key_time(scene, at))
        for fc in compat.action_curves(pivot.animation_data):
            if fc.data_path == _path("around"):
                for k in fc.keyframe_points:
                    k.interpolation = 'LINEAR'
                fc.update()
        scene.frame_set(first)
        self.report({'INFO'}, "Press Space to play the turn")
        return {'FINISHED'}


# ---------------------------------------------------------------- moving with the mouse

HELP = (("Drag", "Go around"), ("Scroll", "Closer or farther"), ("Shift + drag", "Place in the picture"),
        ("Ctrl + drag", "Tilt"), ("Enter", "Done"), ("Esc", "Cancel"))
running = [None]                           # the operator that is active now
_ended = [0.0]


class LENSGEN_OT_rig_mouse(_OnRig, bpy.types.Operator):
    bl_idname = "lens_gen.rig_mouse"
    bl_label = "Move with Mouse"
    bl_description = "Drag in the 3D view to go around the subject, and scroll to go closer"

    def invoke(self, context, event):
        # the click on Done has just ended it, and must not start it again
        if running[0] or time.monotonic() - _ended[0] < 0.4:
            return {'CANCELLED'}
        area = context.area
        if area is None or area.type != 'VIEW_3D':
            return {'CANCELLED'}
        self._area, self._region = area, next(r for r in area.regions if r.type == 'WINDOW')
        self._camera = context.scene.camera
        self._r3d = area.spaces.active.region_3d
        self._r3d.view_perspective = 'CAMERA'
        pivot = pivot_of(self._camera)
        self._before = {n: float(pivot[n]) for n in SETTINGS}
        self._ortho = self._camera.data.ortho_scale
        self._drag, self._moved = None, False
        running[0] = self
        text = "     ".join(f"{a}: {b}" for a, b in HELP)
        area.header_text_set(text)
        context.workspace.status_text_set(text)
        context.window.cursor_modal_set('SCROLL_XY')
        context.window_manager.modal_handler_add(self)
        area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _end(self, context):
        running[0] = None
        _ended[0] = time.monotonic()
        self._area.header_text_set(None)
        context.workspace.status_text_set(None)
        context.window.cursor_modal_restore()
        self._area.tag_redraw()

    def cancel(self, context):
        self._end(context)

    def _done(self, context):
        self._end(context)
        if self._moved:
            keep(context, pivot_of(self._camera))
            return {'FINISHED'}
        return {'CANCELLED'}

    def _inside(self, event):
        def on(r):
            return r.x <= event.mouse_x < r.x + r.width and r.y <= event.mouse_y < r.y + r.height
        return on(self._region) and not any(on(r) for r in self._area.regions if r.type != 'WINDOW' and r.width > 1)

    def _closer(self, pivot, factor):
        if self._camera.data.type == 'ORTHO':
            self._camera.data.ortho_scale *= factor
        pivot["distance"] = float(max(0.01, pivot["distance"] * factor))

    def _place(self, context, pivot, dx, dy):
        """The subject stays under the mouse."""
        graph = context.evaluated_depsgraph_get()
        cam = self._camera.evaluated_get(graph).matrix_world
        middle = cam @ Vector((0, 0, -pivot["distance"]))
        points = [view3d_utils.location_3d_to_region_2d(self._region, self._r3d, p) for p in
                  (middle, middle + cam.to_quaternion() @ Vector((pivot["distance"] * 0.1, 0, 0)))]
        if None in points or (points[1] - points[0]).length < 1e-3:
            return
        per_pixel = 0.1 / (points[1] - points[0]).length
        turn = pivot["tilt"]
        x, y = dx * math.cos(turn) - dy * math.sin(turn), dx * math.sin(turn) + dy * math.cos(turn)
        for name, value in (("side", x), ("up", y)):
            pivot[name] = float(max(-10, min(10, pivot[name] + value * per_pixel)))

    def _move(self, context, dx, dy, how):
        pivot = pivot_of(self._camera)
        if how == 'PLACE':
            self._place(context, pivot, dx, dy)
        elif how == 'TILT':
            pivot["tilt"] = float(_short(pivot["tilt"] + dx * 0.005))
        elif how == 'CLOSER':
            self._closer(pivot, math.exp(-dy * 0.005))
        else:
            pivot["around"] = float(pivot["around"] - dx * 0.007)
            pivot["height"] = float(max(-math.pi / 2, min(math.pi / 2, pivot["height"] - dy * 0.007)))
        self._moved = True
        touch(pivot)
        self._area.tag_redraw()

    def modal(self, context, event):
        pivot = pivot_of(self._camera) if context.scene.camera == self._camera else None
        if pivot is None or self._r3d.view_perspective != 'CAMERA':
            self._end(context)
            return {'CANCELLED'}
        kind, press = event.type, event.value == 'PRESS'
        if kind in {'ESC', 'RIGHTMOUSE'} and press:
            for name, value in self._before.items():
                pivot[name] = value
            self._camera.data.ortho_scale = self._ortho
            touch(pivot)
            self._end(context)
            return {'CANCELLED'}
        if kind in {'RET', 'NUMPAD_ENTER'} and press:
            return self._done(context)
        if kind in {'LEFTMOUSE', 'MIDDLEMOUSE'}:
            if event.value == 'RELEASE':
                self._drag = None
            elif not self._inside(event):          # a click on the panel: done, and the panel gets the click
                return self._done(context) | {'PASS_THROUGH'}
            else:
                self._drag = (event.mouse_x, event.mouse_y)
            return {'RUNNING_MODAL'}
        if kind == 'MOUSEMOVE':
            if self._drag:
                dx, dy = event.mouse_x - self._drag[0], event.mouse_y - self._drag[1]
                self._drag = (event.mouse_x, event.mouse_y)
                if dx or dy:
                    self._move(context, dx, dy, 'PLACE' if event.shift else
                               'TILT' if event.ctrl or event.oskey else 'AROUND')
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}
        if not self._inside(event):
            return {'PASS_THROUGH'}
        if kind in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            self._closer(pivot, 0.92 if kind == 'WHEELUPMOUSE' else 1 / 0.92)
            self._moved = True
            touch(pivot)
            self._area.tag_redraw()
        elif kind in {'TRACKPADPAN', 'TRACKPADZOOM'}:
            dx, dy = event.mouse_x - event.mouse_prev_x, event.mouse_y - event.mouse_prev_y
            zoom = kind == 'TRACKPADZOOM'
            self._move(context, dx, dx if zoom else dy, 'CLOSER' if zoom or event.ctrl else
                       'PLACE' if event.shift else 'AROUND')
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------- panel

def _rows(layout, operator, key, items):
    """Three buttons in a row, all of the same width."""
    for n, item in enumerate(items):
        if n % 3 == 0:
            row = layout.row(align=True)
        setattr(row.operator(operator, text=item[1]), key, item[0])


def draw(layout, context, camera, fold, big, wrap):
    pivot = pivot_of(camera)
    if pivot is None:
        objects = chosen(context, camera)
        name = objects[0].name if objects else ""
        big(layout).operator("lens_gen.rig_create", icon='CON_CAMERASOLVER',
                             text=f"Film {name}" if name else "Film Selected")
        wrap(layout, context, "The camera looks at the object and follows it. You go around it with the mouse." if name
             else "Select the object you want to film, then click.")
        if camera and rig.ready() and rig.is_rig(camera):
            draw_old(layout, camera, fold)
        return
    s, scene = camera.data.lens_gen, context.scene
    other = shared_with(camera)
    if other:
        layout.label(text=f"Same rig as {other.name}", icon='LINKED')
        layout.operator("lens_gen.rig_own", icon='UNLINKED')
    above = [k for k in ('MOVE', 'PATH') if motion.layer(camera, k)]
    if above:
        box = layout.box()
        box.label(text="A camera move is on now" if 'MOVE' in above else "The camera rides a path now", icon='INFO')
        box.operator("lens_gen.remove_move" if 'MOVE' in above else "lens_gen.remove_path", icon='X',
                     text="Remove It to Use the Rig")
    layout.prop(s, "rig_subject", text="")
    on = running[0] is not None
    big(layout).operator("lens_gen.rig_mouse", text="Done" if on else "Move with Mouse", depress=on,
                         icon='CHECKMARK' if on else 'MOUSE_LMB_DRAG')
    col = layout.column(align=True)
    _rows(col, "lens_gen.rig_view", "side", VIEWS)
    col.separator()
    _rows(col, "lens_gen.rig_size", "size", SIZES)
    col = layout.column(align=True)
    for name, text in (("around", "Around"), ("height", "Low / High"), ("distance", "Distance"), ("tilt", "Tilt")):
        col.prop(pivot, _path(name), text=text)
    body = fold(layout, "rig_animate", "Animate", 'ANIM', closed=False)
    if body:
        row = big(body, 1.2)
        for action, text, at in (('START', "Start View", scene.frame_start), ('END', "End View", scene.frame_end)):
            row.operator("lens_gen.rig_animate", text=text,
                         icon='CHECKMARK' if has_key(scene, pivot, at) else 'KEYFRAME').action = action
        row = body.row(align=True)
        row.operator("lens_gen.rig_animate", text="Full Turn", icon='FILE_REFRESH').action = 'TURN'
        if keys(pivot):
            row.operator("lens_gen.rig_animate", text="", icon='X').action = 'CLEAR'
    body = fold(layout, "rig_more", "More", 'OPTIONS')
    if body:
        col = body.column(align=True)
        col.prop(pivot, _path("side"), text="Subject Left / Right")
        col.prop(pivot, _path("up"), text="Subject Down / Up")
        body.prop(s, "rig_turn")
        body.operator("lens_gen.rig_remove", icon='X')


def draw_old(layout, camera, fold):
    """A rig from Motion Forge: it plays as before, and its sliders are still here."""
    cfg = camera.motion_cam_rig
    body = fold(layout, "rig_old", "Rig from Motion Forge", 'CON_CAMERASOLVER', closed=False)
    if body:
        col = body.column(align=True)
        for key, text in (("orbit_yaw", "Around"), ("orbit_pitch", "Up / Down"), ("boom_distance", "Distance"),
                          ("local_roll", "Tilt")):
            col.prop(cfg, key, text=text)
        row = body.row(align=True)
        row.operator("motion_camera_rig.keyframe_rig", text="Key All", icon='KEY_HLT')
        row.operator("motion_camera_rig.snap_target_to_selected", text="Aim at Selected")
    body = fold(layout, "rig_old_more", "More Sliders", 'OPTIONS')
    if body:
        col = body.column(align=True)
        for axis in range(3):
            col.prop(cfg, "dolly_location", index=axis, text="Move " + "XYZ"[axis])
        for key, text in (("dolly_heading", "Turn"), ("crane_height", "Height"), ("crane_pitch", "Arm Up / Down"),
                          ("crane_swing", "Arm Swing")):
            col.prop(cfg, key, text=text)
        col = body.column(align=True)
        col.prop(cfg, "enable_target_track")
        col.prop(cfg, "track_influence", text="Strength")
        col.prop(cfg, "auto_focus_target", text="Focus on Target")
        col = body.column(align=True)
        col.prop(cfg, "enable_shake")
        for key, text in (("shake_pos_amp", "Movement"), ("shake_rot_amp", "Rotation"), ("shake_frequency", "Speed"),
                          ("shake_seed", "Seed")):
            col.prop(cfg, key, text=text)
        grid = body.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
        for part in ("ROOT", "DOLLY", "CRANE", "ORBIT", "TARGET", "CAMERA"):
            grid.operator("motion_camera_rig.select_part", text=part.title()).part = part


classes = (LENSGEN_OT_rig_create, LENSGEN_OT_rig_remove, LENSGEN_OT_rig_own, LENSGEN_OT_rig_view, LENSGEN_OT_rig_size,
           LENSGEN_OT_rig_animate, LENSGEN_OT_rig_mouse)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    running[0] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
