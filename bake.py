"""Sample an evaluated shot into independent object and camera actions."""

import bpy
from mathutils import Vector

from . import compat, lenses, motion, ops, optics, output

LAYERS = ("move_", "shake_", "path_", "rig_")       # settings of what the bake replaces by keys
LOOK = (*lenses.CHARACTER, *optics.MANUAL, "use_character", "use_manual")


def focus_distance(camera, graph):
    dof = camera.data.dof
    if not dof.focus_object:
        return dof.focus_distance
    target = dof.focus_object.evaluated_get(graph)
    point = target.matrix_world.translation
    bone_name = getattr(dof, "focus_subtarget", "")
    if bone_name and target.type == 'ARMATURE':
        bone = target.pose.bones.get(bone_name)
        if bone:
            point = target.matrix_world @ bone.matrix.translation
    axis = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    return abs((point - camera.matrix_world.translation).dot(axis))


def sample(context, camera, first, last):
    scene = context.scene
    poses = []
    lens = {"lens": [], "dof.focus_distance": [], "dof.aperture_fstop": []}
    if camera.data.type == 'ORTHO':
        lens["ortho_scale"] = []
    if camera.data.type == 'PANO':
        lens.update(fisheye_lens=[], fisheye_fov=[])
    for name in ("shift_x", "shift_y", "sensor_width", "sensor_height"):
        lens[name] = []
    animated = compat.animated_paths(camera.data.animation_data)
    for name in LOOK:
        if "lens_gen." + name in animated:
            lens["lens_gen." + name] = []
    with motion.timeline(scene):
        for frame in range(first, last + 1):
            scene.frame_set(frame)
            graph = context.evaluated_depsgraph_get()
            evaluated = camera.evaluated_get(graph)
            matrix = evaluated.matrix_world.copy()
            poses.append((matrix.translation, matrix.to_quaternion()))
            for path, rows in lens.items():
                value = (focus_distance(evaluated, graph) if path == "dof.focus_distance"
                         else evaluated.data.path_resolve(path))
                rows.append(tuple(value) if hasattr(value, "__len__") else (value,))
    return motion.transform_keys(poses), lens


class LENSGEN_OT_bake(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.bake"
    bl_label = "Bake to New Camera"
    bl_description = ("Sample the scene frame range into independent camera and lens keys. "
                      "Keep the original camera active")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.mode == 'OBJECT' and compat.editable(context.scene)

    def execute(self, context):
        scene = context.scene
        camera = scene.camera
        first, last = scene.frame_start, scene.frame_end
        data = obj = None
        try:
            if context.view_layer.objects.get(camera.name) != camera:
                raise ValueError("Include the camera in the active view layer first")
            transforms, lens = sample(context, camera, first, last)
            data = camera.data.copy()
            data.animation_data_clear()
            s = data.lens_gen
            for prop in s.bl_rna.properties:
                if prop.identifier.startswith(LAYERS):
                    s.property_unset(prop.identifier)
            if s.own_setup:
                output.store(scene, data)
            data.dof.focus_object = None
            data.name = camera.data.name + " Baked"
            obj = bpy.data.objects.new(camera.name + " Baked", data)
            obj.rotation_mode = 'QUATERNION'
            scene.collection.objects.link(obj)
            motion.write_keys(scene, obj, first, transforms)
            motion.write_keys(scene, data, first, lens)
            scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
            scene.camera = camera
        except Exception as exc:
            if obj:
                motion.discard(obj)
            if data and not data.users:
                action = data.animation_data.action if data.animation_data else None
                bpy.data.cameras.remove(data)
                if action and action.users == 0 and action.get("lens_gen_generated"):
                    bpy.data.actions.remove(action)
            self.report({'WARNING'}, "Could not bake this shot. " + str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Created {obj.name} with {last - first + 1} frames")
        return {'FINISHED'}


classes = (LENSGEN_OT_bake,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
