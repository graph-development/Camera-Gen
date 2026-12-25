"""A live path rig and a viewport tool for sketching a new Bezier route."""

import bpy
from bpy_extras import view3d_utils

from . import compat, motion, ops


def _follow(obj, curve, data, expression="progress"):
    con = obj.constraints.new('FOLLOW_PATH')
    con.target = curve
    con.use_fixed_location = True
    con.use_curve_follow = False
    con.use_curve_radius = False
    driver = con.driver_add("offset_factor").driver
    driver.type = 'SCRIPTED'
    for name in ("progress", "ahead"):
        if name not in expression:
            continue
        var = driver.variables.new()
        var.name = name
        var.type = 'SINGLE_PROP'
        source = var.targets[0]
        source.id_type = 'CAMERA'
        source.id = data
        source.data_path = "lens_gen.path_" + name
    driver.expression = expression


def _aim(obj, target):
    con = obj.constraints.new('TRACK_TO')
    con.target = target
    con.track_axis = 'TRACK_NEGATIVE_Z'
    con.up_axis = 'UP_Y'


class LENSGEN_OT_path(motion._CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.path"
    bl_label = "Ride Path"
    bl_description = "Follow the first spline with the scene camera. Key Progress to set the speed"

    def run(self, context, camera):
        if motion.layer(camera, 'MOVE'):
            raise ValueError("Remove the camera move before riding a path")
        s = camera.data.lens_gen
        curve = s.path_curve
        if not curve or curve.type != 'CURVE' or not curve.data.splines:
            raise ValueError("Draw or pick a curve first")
        motion.check_target(context, camera, curve)
        motion.check_target(context, camera, s.path_target)
        spline = curve.data.splines[0]
        if len(spline.bezier_points) + len(spline.points) < 2:
            raise ValueError("Add at least two points to the curve")
        if not curve.data.use_path:
            raise ValueError("Enable Path Animation on the curve first")
        scene = context.scene
        rider = motion.helper(scene, 'PATH')
        extras = []
        try:
            if s.path_target:
                _follow(rider, curve, camera.data)
                _aim(rider, s.path_target)
            else:
                # Compute heading between two samples, then place the camera
                # exactly at progress. Keep the chord nonzero at an open end.
                extras.append(motion.helper(scene, 'PATH_AIM'))
                extras.append(motion.helper(scene, 'PATH_POSITION'))
                lead, position = extras
                cyclic = spline.use_cyclic_u
                _follow(rider, curve, camera.data, "progress" if cyclic else "min(progress,1-ahead)")
                _follow(lead, curve, camera.data,
                        "progress+ahead-floor(progress+ahead)" if cyclic else "min(progress+ahead,1)")
                _follow(position, curve, camera.data)
                _aim(rider, lead)
                rider.constraints.new('COPY_LOCATION').target = position
            motion.attach(camera, rider)
        except Exception:
            # Extras may not have been connected yet.
            rider.constraints.clear()
            motion.discard(rider)
            for obj in extras:
                motion.discard(obj)
            raise


class LENSGEN_OT_remove_path(motion._CameraTool, bpy.types.Operator):
    bl_idname = "lens_gen.remove_path"
    bl_label = "Leave Path"
    bl_description = "Detach the camera and keep the curve and progress keys"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and motion.layer(context.scene.camera, 'PATH') is not None

    def run(self, context, camera):
        motion.detach(camera, 'PATH')


def _draw_curve(obj, points):
    splines = obj.data.splines
    splines.clear()
    if not points:
        return
    spline = splines.new('BEZIER')
    if len(points) > 1:
        spline.bezier_points.add(len(points) - 1)
    for point, co in zip(spline.bezier_points, points):
        point.co = co
        point.handle_left_type = point.handle_right_type = 'AUTO'
    obj.data.update_tag()


class LENSGEN_OT_draw_path(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.draw_path"
    bl_label = "Draw Path"
    bl_description = "Click points on a plane through the 3D cursor. Press Enter to keep the curve"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return (super().poll(context) and context.mode == 'OBJECT' and compat.editable(context.scene.camera.data)
                and context.area is not None and context.area.type == 'VIEW_3D')

    def invoke(self, context, event):
        self._points = []
        self._curve = None
        self._depth = context.scene.cursor.location.copy()
        self._camera = context.scene.camera
        context.workspace.status_text_set("Click to add points   Backspace: undo point   Enter: finish   Esc: cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        context.workspace.status_text_set(None)
        if self._curve:
            data = self._curve.data
            bpy.data.objects.remove(self._curve, do_unlink=True)
            if not data.users:
                bpy.data.curves.remove(data)
            self._curve = None

    def modal(self, context, event):
        try:
            if event.type in {'ESC', 'RIGHTMOUSE'}:
                self.cancel(context)
                return {'CANCELLED'}
            if event.value != 'PRESS':
                return {'RUNNING_MODAL'}
            if event.type in {'RET', 'NUMPAD_ENTER'}:
                if len(self._points) < 2:
                    self.report({'WARNING'}, "Click at least two points first")
                    return {'RUNNING_MODAL'}
                self._camera.data.lens_gen.path_curve = self._curve
                context.workspace.status_text_set(None)
                return {'FINISHED'}
            if event.type == 'BACK_SPACE' and self._points:
                self._points.pop()
            elif event.type == 'LEFTMOUSE':
                under = [r for r in context.area.regions if r.width > 1 and r.x <= event.mouse_x < r.x + r.width
                         and r.y <= event.mouse_y < r.y + r.height]
                if [r.type for r in under] != ['WINDOW']:      # the side panel and the toolbar lie on top of the view
                    return {'RUNNING_MODAL'}
                region = under[0]
                xy = (event.mouse_x - region.x, event.mouse_y - region.y)
                point = view3d_utils.region_2d_to_location_3d(region, context.space_data.region_3d, xy, self._depth)
                if point is None or (self._points and (point - self._points[-1]).length < 1e-5):
                    return {'RUNNING_MODAL'}
                if self._curve is None:
                    data = bpy.data.curves.new("Camera Path", 'CURVE')
                    data.dimensions = '3D'
                    data.use_path = True
                    self._curve = bpy.data.objects.new("Camera Path", data)
                    context.scene.collection.objects.link(self._curve)
                self._points.append(point)
            else:
                return {'RUNNING_MODAL'}
            _draw_curve(self._curve, self._points)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as exc:
            self.cancel(context)
            self.report({'WARNING'}, "Could not draw the path. " + str(exc))
            return {'CANCELLED'}


classes = (LENSGEN_OT_path, LENSGEN_OT_remove_path, LENSGEN_OT_draw_path)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
