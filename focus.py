"""Focus that follows: click a spot, move smoothly to the next subject, and see what is sharp.

A camera focuses on one small marker. The marker sticks to the spot that was clicked, also on a
moving or bending object. Every smooth focus change is a constraint on the marker that takes it
to the next spot, so both subjects may move while the focus changes.
"""

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from . import compat, ops, rig

MARKER_PREFIX = "Focus Marker"
CHANGE = "LG Focus Change "


def forward(camera_object):
    return (camera_object.matrix_world.to_quaternion() @ Vector((0.0, 0.0, -1.0))).normalized()


def distance_to(camera_object, point):
    """Focus distance for a world point: measured along the view axis, like a real lens."""
    d = (Vector(point) - camera_object.matrix_world.translation).dot(forward(camera_object))
    return max(0.001, d)


def _empty(name, camera_object, size):
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = 'SPHERE'
    obj.empty_display_size = size
    obj.show_in_front = True
    obj.hide_render = True
    collections = camera_object.users_collection
    (collections[0] if collections else bpy.context.scene.collection).objects.link(obj)
    return obj


def marker(camera_object, create=False):
    dof = camera_object.data.dof
    obj = dof.focus_object
    if obj and obj.get("lens_gen_marker"):
        return obj
    if not create:
        return None
    follow, point = obj, None
    if follow is None:
        point = camera_object.matrix_world.translation + forward(camera_object) * dof.focus_distance
    release_rig(camera_object)
    obj = _empty(f"{MARKER_PREFIX} {camera_object.name}", camera_object, 0.08)
    obj["lens_gen_marker"] = True
    if follow is None:
        obj.location = point
    else:
        stick(obj, follow.matrix_world.translation, follow)
    dof.focus_object = obj
    return obj


def own_marker(camera_object):
    """The marker of this camera, not shared any more. A duplicated camera starts on the marker of the first one."""
    m = marker(camera_object)
    if m is None or not _still_used(m, camera_object):
        return m
    m = compat.copy_helper(m)
    m.name = f"{MARKER_PREFIX} {camera_object.name}"
    for con in changes(m):
        if con.target:
            con.target = compat.copy_helper(con.target)
    camera_object.data.dof.focus_object = m
    return m


def release_rig(camera_object):
    """A camera rig focuses on its target; our own focus takes over from it."""
    if rig.is_rig(camera_object) and camera_object.motion_cam_rig.auto_focus_target:
        camera_object.motion_cam_rig.auto_focus_target = False


# ---------------------------------------------------------------- sticking to an object

def _bends(obj, graph):
    """True for a mesh that changes shape but keeps its points, such as a character."""
    if obj.type != 'MESH' or not (obj.modifiers or obj.data.shape_keys or obj.parent_type == 'ARMATURE'):
        return False
    return len(obj.evaluated_get(graph).data.vertices) == len(obj.data.vertices)


def stick(marker_object, point, obj=None, face=-1):
    """Put a marker on a world point. With an object it follows that object from now on."""
    m, point = marker_object, Vector(point)
    m.parent = None
    m.matrix_parent_inverse = Matrix()
    m.matrix_basis = Matrix.Translation(point)
    if obj is None:
        return
    layer = bpy.context.view_layer
    graph = bpy.context.evaluated_depsgraph_get()
    m.parent = obj
    m.parent_type = 'OBJECT'
    if face >= 0 and _bends(obj, graph):
        corners = list(obj.evaluated_get(graph).data.polygons[face].vertices)[:3]
        m.parent_type = 'VERTEX_3'
        m.parent_vertices = corners
    m.matrix_basis = Matrix()
    layer.update()
    base = m.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.copy()
    if abs(base.determinant()) < 1e-12:        # flattened to nothing: stay on the spot
        m.parent = None
    else:
        m.matrix_parent_inverse = base.inverted()
    m.matrix_basis = Matrix.Translation(point)     # a place in the world, so it stays there when the object is deleted
    layer.update()


def focus_at(camera_object, point, obj=None, face=-1):
    """Focus a camera on a world point, and stay on it when obj is given."""
    dof = camera_object.data.dof
    dof.use_dof = True
    m = own_marker(camera_object) or marker(camera_object, create=obj is not None)
    dof.focus_distance = distance_to(camera_object, point)     # also for the day the marker is deleted
    if m is None:
        release_rig(camera_object)
        dof.focus_object = None
        return
    stick(_current_spot(m), point, obj, face)


def _still_used(m, camera_object):
    return any(c.dof.focus_object == m for c in bpy.data.cameras if c.users and c != camera_object.data)


def set_marker(camera_object, use):
    dof = camera_object.data.dof
    m = marker(camera_object)
    if use and m is None:
        marker(camera_object, create=True)
    elif not use and m is not None:
        # matrix_world can be stale right after a move
        point = m.matrix_world.translation if m.parent or m.constraints else m.location
        dof.focus_distance = distance_to(camera_object, point)
        dof.focus_object = None
        if not m.children and not _still_used(m, camera_object):
            for change in changes(m):
                remove_change(m, change.name)
            bpy.data.objects.remove(m)


# ---------------------------------------------------------------- smooth focus changes

def _path(name):
    return f'constraints["{name}"].influence'


def changes(m):
    """The focus changes of a marker, in time order."""
    return [c for c in m.constraints if c.type == 'COPY_LOCATION' and c.name.startswith(CHANGE)]


def change_frames(scene, m, con):
    """(first, last) scene frame of a change, read from its keys."""
    fc = next((f for f in compat.action_curves(m.animation_data) if f.data_path == _path(con.name)), None)
    if fc is None or not fc.keyframe_points:
        return scene.frame_start, scene.frame_start
    k = scene.render.frame_map_new / scene.render.frame_map_old
    return round(fc.keyframe_points[0].co.x * k), round(fc.keyframe_points[-1].co.x * k)


def _current_spot(m):
    """What carries the focus at this frame: the marker itself, or the spot of the last change."""
    scene, spot = bpy.context.scene, m
    for con in changes(m):
        if con.target and change_frames(scene, m, con)[0] <= scene.frame_current:
            spot = con.target
    return spot


def add_change(camera_object, scene, point, obj=None, face=-1, start=None, frames=24):
    """Move the focus to a new spot, beginning at start and taking that many frames."""
    camera_object.data.dof.use_dof = True
    start = scene.frame_current if start is None else start
    m = own_marker(camera_object) or marker(camera_object, create=True)
    spot = _empty(f"{MARKER_PREFIX} Spot", camera_object, 0.05)
    spot["lens_gen_spot"] = True
    stick(spot, point, obj, face)
    numbers = [int(c.name[len(CHANGE):]) for c in changes(m) if c.name[len(CHANGE):].isdigit()]
    con = m.constraints.new('COPY_LOCATION')
    con.name = CHANGE + str(max(numbers, default=0) + 1)
    con.target = spot
    for frame, value in ((start, 0.0), (start + max(1, frames), 1.0)):
        con.influence = value
        m.keyframe_insert(_path(con.name), frame=compat.key_time(scene, frame))
    for fc in compat.action_curves(m.animation_data):
        if fc.data_path == _path(con.name):
            for key in fc.keyframe_points:
                key.interpolation = 'BEZIER'
                key.handle_left_type = key.handle_right_type = 'AUTO_CLAMPED'
            fc.update()
    # a later change must come later in the stack
    order = sorted(changes(m), key=lambda c: change_frames(scene, m, c)[0])
    names = [c.name for c in order]
    for n, name in enumerate(names):
        m.constraints.move(m.constraints.find(name), n)
    scene.frame_set(scene.frame_current)
    return m.constraints[names[names.index(con.name)]] if con.name in names else None


def remove_change(m, name):
    con = m.constraints.get(name)
    if con is None:
        return False
    spot = con.target
    m.constraints.remove(con)
    compat.remove_curve(m, _path(name))
    if spot and spot.get("lens_gen_spot") and not spot.children:
        bpy.data.objects.remove(spot)
    return True


# ---------------------------------------------------------------- what is sharp

def current_distance(camera_object, graph):
    from . import bake
    return bake.focus_distance(camera_object.evaluated_get(graph), graph)


def sharp_range(data, distance):
    """(near, far) distance that looks sharp. far is None when it never ends."""
    if data.type == 'PANO':
        return None
    focal = (data.lens if data.type == 'PERSP' else 50.0) / 1000
    blur = max(data.sensor_width, data.sensor_height) / 1000 / 1500       # smallest blur the eye notices
    hyper = focal * focal / (max(0.1, data.dof.aperture_fstop) * blur) + focal
    near = distance * (hyper - focal) / (hyper + distance - 2 * focal)
    far = distance * (hyper - focal) / (hyper - distance) if distance < hyper else None
    return near, far


# ---------------------------------------------------------------- picking

def selection_point(objects):
    points = []
    for obj in objects:
        if obj.type in {'CAMERA'} or obj.get("lens_gen_marker") or obj.get("lens_gen_spot"):
            continue
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        points.append(sum(corners, Vector()) / 8 if obj.type != 'EMPTY' else obj.matrix_world.translation)
    return sum(points, Vector()) / len(points) if points else None


def subject_of(context):
    """The selected object to focus on, the active one first."""
    objs = [o for o in context.selected_objects if o.type != 'CAMERA' and not o.get("lens_gen_marker")
            and not o.get("lens_gen_spot")]
    active = context.view_layer.objects.active
    return active if active in objs else objs[0] if objs else None


def ray_hit(context, event):
    """(point, object, face) under the mouse. The object is None for copies that cannot be followed."""
    region, rv3d = context.region, context.region_data
    coord = (event.mouse_region_x, event.mouse_region_y)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    graph = context.evaluated_depsgraph_get()
    hit, location, _normal, face, obj, matrix = context.scene.ray_cast(graph, origin, direction)
    if not hit:
        return None
    original = obj.original if obj else None
    if original is not None:
        own = original.evaluated_get(graph).matrix_world
        if any(abs(a - b) > 1e-4 for u, v in zip(own, matrix) for a, b in zip(u, v)):
            original = None                    # a clone: its own object is somewhere else
    return location, original, face


class LENSGEN_OT_pick_focus(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.pick_focus"
    bl_label = "Click to Focus"
    bl_options = {'REGISTER', 'UNDO'}

    change: BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.change:
            return "Click the next subject. The focus moves there smoothly, starting at the current frame"
        return "Click a spot in the 3D view to focus there. The focus follows the object when it moves"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and any(a.type == 'VIEW_3D' for a in context.screen.areas)

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        context.window.cursor_modal_set('EYEDROPPER')
        context.workspace.status_text_set("Click a spot to focus on   Esc / Right click: cancel")
        return {'RUNNING_MODAL'}

    def _done(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def cancel(self, context):
        self._done(context)

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._done(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            x, y = event.mouse_x, event.mouse_y

            def under(items):
                return next((i for i in items if i.x <= x < i.x + i.width and i.y <= y < i.y + i.height), None)
            area = under([a for a in context.screen.areas if a.type == 'VIEW_3D'])
            if area is None or under([r for r in area.regions if r.type != 'WINDOW' and r.width > 1]):
                return {'RUNNING_MODAL'}
            region = next(r for r in area.regions if r.type == 'WINDOW')

            class _E:
                mouse_region_x, mouse_region_y = x - region.x, y - region.y
            with context.temp_override(area=area, region=region):
                found = ray_hit(bpy.context, _E)
            self._done(context)
            if found is None:
                self.report({'WARNING'}, "Nothing there to focus on")
                return {'CANCELLED'}
            focus_on(context, self, *found, change=self.change)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


def focus_on(context, op, point, obj, face, change=False):
    camera = ops.active_camera(context)
    s = camera.data.lens_gen
    follow = obj if s.focus_follow else None
    if change:
        add_change(camera, context.scene, point, follow, face, frames=s.focus_frames)
        op.report({'INFO'}, f"Focus moves to {obj.name if obj else 'this spot'} in {s.focus_frames} frames")
    else:
        focus_at(camera, point, follow, face)
        if obj is None and s.focus_follow:
            op.report({'INFO'}, "This is a copy made by another tool, so the focus stays on the spot")
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()


class LENSGEN_OT_focus_selected(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.focus_selected"
    bl_label = "Focus on Selected"
    bl_options = {'REGISTER', 'UNDO'}

    change: BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.change:
            return "Move the focus smoothly to the selected object, starting at the current frame"
        return "Focus on the middle of the selected objects and follow them"

    def execute(self, context):
        point = selection_point(context.selected_objects)
        if point is None:
            self.report({'WARNING'}, "Select an object to focus on")
            return {'CANCELLED'}
        focus_on(context, self, point, subject_of(context), -1, change=self.change)
        return {'FINISHED'}


class LENSGEN_OT_focus_clear(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.focus_clear"
    bl_label = "Stop Following"
    bl_description = "Keep the focus at this distance and stop following. Removes the smooth focus changes too"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        camera = ops.active_camera(context)
        if marker(camera):
            set_marker(camera, False)
        else:
            distance = current_distance(camera, context.evaluated_depsgraph_get())
            release_rig(camera)
            camera.data.dof.focus_object = None
            camera.data.dof.focus_distance = distance
        return {'FINISHED'}


class LENSGEN_OT_focus_change_remove(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.focus_change_remove"
    bl_label = "Remove Focus Change"
    bl_description = "Remove this focus change and its keys"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty()

    def execute(self, context):
        m = own_marker(ops.active_camera(context))
        if m is None or not remove_change(m, self.name):
            return {'CANCELLED'}
        context.scene.frame_set(context.scene.frame_current)
        return {'FINISHED'}


classes = (LENSGEN_OT_pick_focus, LENSGEN_OT_focus_selected, LENSGEN_OT_focus_clear, LENSGEN_OT_focus_change_remove)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
