import bpy
from bpy.props import BoolProperty, StringProperty

from . import finish, library
from .base import _NeedsCamera, active_camera


class LENSGEN_OT_apply(_NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.apply"
    bl_label = "Use Lens"
    bl_description = "Put the chosen look on the active camera"
    bl_options = {'REGISTER', 'UNDO'}

    look: StringProperty(name="Look", options={'SKIP_SAVE'})

    def execute(self, context):
        look = library.get(self.look or context.window_manager.lens_gen.look)
        if look is None:
            self.report({'WARNING'}, "Pick a lens first")
            return {'CANCELLED'}
        from . import optics
        optics.apply(active_camera(context), look, context.scene)
        if look['fisheye'] and context.scene.render.engine != 'CYCLES':
            self.report({'INFO'}, "Fisheye lenses render in Cycles only")
        return {'FINISHED'}


class LENSGEN_OT_add_camera(bpy.types.Operator):
    bl_idname = "lens_gen.add_camera"
    bl_label = "Add Camera"
    bl_description = "Add a camera where you are looking and make it the active camera"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        data = bpy.data.cameras.new("Camera Gen Camera")
        obj = bpy.data.objects.new("Camera Gen Camera", data)
        context.collection.objects.link(obj)
        rv3d = getattr(context.space_data, "region_3d", None) if context.space_data else None
        if rv3d is not None and context.space_data.type == 'VIEW_3D':
            obj.matrix_world = rv3d.view_matrix.inverted()
        else:
            obj.location = (0.0, -8.0, 1.6)
            obj.rotation_euler = (1.5708, 0.0, 0.0)
        data.dof.use_dof = True
        data.dof.focus_distance = 5.0
        context.scene.camera = obj
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        finish.sync(context.scene, force=True)
        return {'FINISHED'}


class LENSGEN_OT_finish(bpy.types.Operator):
    bl_idname = "lens_gen.finish"
    bl_label = "Lens Character"
    bl_description = "Add or remove the lens node in this scene's compositor"
    bl_options = {'REGISTER', 'UNDO'}

    remove: BoolProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        if self.remove:
            finish.uninstall(context.scene)
        else:
            finish.install(context.scene)
        return {'FINISHED'}


class LENSGEN_OT_reset(_NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.reset"
    bl_label = "Reset Character"
    bl_description = "Set every lens character slider of the active camera back to zero"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from . import optics
        optics.reset_character(active_camera(context), context.scene)
        return {'FINISHED'}


class LENSGEN_OT_live(bpy.types.Operator):
    bl_idname = "lens_gen.live_preview"
    bl_label = "Live Preview"
    bl_description = "Show the finished picture in the 3D view: light, lens look and grain. Click again to go back"

    enable: BoolProperty(default=True, options={'SKIP_SAVE'})
    _before = {}            # how each view was shaded

    def execute(self, context):
        if self.enable and not finish.is_installed(context.scene):
            finish.install(context.scene)
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                shading = area.spaces.active.shading
                shading.use_compositor = 'CAMERA' if self.enable else 'DISABLED'
                space = area.spaces.active.as_pointer()
                if not self.enable:
                    shading.type = self._before.pop(space, shading.type)
                elif shading.type not in {'RENDERED', 'MATERIAL'}:
                    self._before[space] = shading.type
                    shading.type = 'RENDERED'
                area.tag_redraw()
        return {'FINISHED'}


class LENSGEN_OT_save(_NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.save"
    bl_label = "Save Lens"
    bl_description = "Save this camera's lens, look and Manual Mode settings to use in any project"

    name: StringProperty(name="Name", default="My Lens", options={'TEXTEDIT_UPDATE'})

    def _exists(self):
        return (self.name.strip() or "My Lens") in {look['name'] for look in library.user_looks()}

    def invoke(self, context, event):
        library.load_user()
        self.name = library.free_name("My Lens", {look['name'] for look in library.user_looks()})
        return context.window_manager.invoke_props_dialog(self)

    def check(self, context):
        return True                        # draw again while the name is typed

    def draw(self, context):
        self.layout.prop(self, "name")
        if self._exists():
            self.layout.label(text="This replaces your saved lens", icon='INFO')

    def execute(self, context):
        from . import optics
        known, before = self._exists(), library.problem[0]
        try:
            look = library.save_user(self.name, optics.capture(active_camera(context)))
        except OSError as exc:
            self.report({'ERROR'}, f"Could not save the lens. {exc}")
            return {'CANCELLED'}
        browser = context.window_manager.lens_gen
        browser.picking = True
        try:
            browser.search = ""
            browser.family = library.MINE
            browser.look = look['id']
        finally:
            browser.picking = False
        s = active_camera(context).data.lens_gen
        s.look, s.look_name = look['id'], look['name']
        self.report({'INFO'}, f"{'Replaced' if known else 'Saved'} {look['name']}")
        if library.problem[0] != before:
            self.report({'WARNING'}, library.problem[0])
        return {'FINISHED'}


class LENSGEN_OT_delete(bpy.types.Operator):
    bl_idname = "lens_gen.delete"
    bl_label = "Delete Saved Lens"
    bl_description = "Delete the selected saved look (built-in looks cannot be deleted)"

    @classmethod
    def poll(cls, context):
        look = library.get(context.window_manager.lens_gen.look)
        return look is not None and look['family'] == library.MINE

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        browser = context.window_manager.lens_gen
        try:
            library.delete_user(browser.look)
        except OSError as exc:
            self.report({'ERROR'}, f"Could not delete the lens. {exc}")
            return {'CANCELLED'}
        from . import props
        props._first(browser)
        return {'FINISHED'}


classes = (LENSGEN_OT_apply, LENSGEN_OT_add_camera, LENSGEN_OT_finish, LENSGEN_OT_reset, LENSGEN_OT_live, LENSGEN_OT_save, LENSGEN_OT_delete)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
