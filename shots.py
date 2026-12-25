"""Shot list: which camera films which frames, on the timeline and rendered one after the other."""

import os

import bpy
from bpy.props import EnumProperty, IntProperty

from . import compat, live, ops, output

state = {'left': [], 'total': 0, 'done': 0, 'name': ""}         # what the panel shows while rendering


def _scene_shots(scene):
    return scene.lens_gen.shots


_adding = [False]


def add(scene, camera, start, end):
    shot = _scene_shots(scene).add()
    shot.camera, shot.start, shot.end = camera, start, max(start, end)
    scene.lens_gen.shot = len(_scene_shots(scene)) - 1
    return shot


def add_all(scene, items):
    """Several shots at once. The active camera stays as it is."""
    _adding[0] = True
    try:
        for item in items:
            add(scene, *item)
        shots = _scene_shots(scene)
        scene.lens_gen.shot = next((n for n, s in enumerate(shots) if s.camera == scene.camera), len(shots) - 1)
    finally:
        _adding[0] = False


def _from_markers(scene):
    """(camera, start, end) of every camera marker on the timeline."""
    marks = sorted((m for m in scene.timeline_markers if m.camera), key=lambda m: m.frame)
    cuts = []
    for n, m in enumerate(marks):
        if m.camera.type == 'CAMERA':
            last = marks[n + 1].frame - 1 if n + 1 < len(marks) else output.frames(scene, m.camera)[1]
            cuts.append((m.camera, m.frame, max(m.frame, last)))
    return cuts


def ready(scene):
    """The shots that will be rendered."""
    return [s for s in _scene_shots(scene) if s.use and s.camera and s.camera.type == 'CAMERA'
            and scene.objects.get(s.camera.name) == s.camera]


def _view(context):
    for area in context.screen.areas if context.screen else ():
        if area.type == 'VIEW_3D':
            area.spaces.active.region_3d.view_perspective = 'CAMERA'


def picked(self, context):
    """A click on a shot looks through its camera."""
    scene = context.scene
    shots = _scene_shots(scene)
    if live.busy[0] or _adding[0] or not 0 <= self.shot < len(shots):
        return
    shot = shots[self.shot]
    if shot.camera and shot.camera.type == 'CAMERA' and scene.objects.get(shot.camera.name):
        scene.camera = shot.camera
        live.refresh(scene, force=True, setup=True)
        if not shot.start <= scene.frame_current <= shot.end:
            scene.frame_set(shot.start)
        _view(context)


class _Shots:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.scene is not None and not state['left']


class LENSGEN_OT_shot_add(_Shots, bpy.types.Operator):
    bl_idname = "lens_gen.shot_add"
    bl_label = "Add Shot"

    source: EnumProperty(items=[('ACTIVE', "This Camera", "Add the active camera with the scene's frames"),
                                ('ALL', "All Cameras", "Add every camera that is not in the list yet. Camera "
                                                       "markers on the timeline give the frames")])

    @classmethod
    def description(cls, context, properties):
        return cls.bl_rna.properties['source'].enum_items[properties.source].description

    def execute(self, context):
        scene = context.scene
        if self.source == 'ACTIVE':
            camera = ops.active_camera(context)
            if camera is None:
                self.report({'WARNING'}, "Pick a camera first")
                return {'CANCELLED'}
            add(scene, camera, scene.frame_start, scene.frame_end)
            return {'FINISHED'}
        have = {s.camera for s in _scene_shots(scene)}
        marks = [m for m in _from_markers(scene) if m[0] not in have]
        have |= {m[0] for m in marks}
        rest = [(o, *output.frames(scene, o)) for o in sorted(scene.objects, key=lambda o: o.name)
                if o.type == 'CAMERA' and o not in have]
        if not marks and not rest:
            self.report({'INFO'}, "Every camera is in the list")
            return {'CANCELLED'}
        add_all(scene, marks + rest)
        return {'FINISHED'}


class LENSGEN_OT_shot_edit(_Shots, bpy.types.Operator):
    bl_idname = "lens_gen.shot_edit"
    bl_label = "Change Shot List"

    action: EnumProperty(items=[('REMOVE', "Remove", "Take this shot off the list. The camera stays"),
                                ('UP', "Up", "Move this shot up"), ('DOWN', "Down", "Move this shot down")])

    @classmethod
    def description(cls, context, properties):
        return cls.bl_rna.properties['action'].enum_items[properties.action].description

    @classmethod
    def poll(cls, context):
        return super().poll(context) and 0 <= context.scene.lens_gen.shot < len(_scene_shots(context.scene))

    def execute(self, context):
        st = context.scene.lens_gen
        n = st.shot
        if self.action == 'REMOVE':
            st.shots.remove(n)
            st.shot = min(n, len(st.shots) - 1)
        else:
            to = n + (-1 if self.action == 'UP' else 1)
            if not 0 <= to < len(st.shots):
                return {'CANCELLED'}
            st.shots.move(n, to)
            st.shot = to
        return {'FINISHED'}


class LENSGEN_OT_shots_timeline(_Shots, bpy.types.Operator):
    bl_idname = "lens_gen.shots_timeline"
    bl_label = "Cut on Timeline"
    bl_description = "Put a camera marker at the first frame of every shot, so playback switches cameras by itself"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and bool(ready(context.scene))

    def execute(self, context):
        scene = context.scene
        shots = ready(scene)
        starts = [s.start for s in shots]
        if len(set(starts)) < len(starts):
            self.report({'WARNING'}, "Two shots start at the same frame. Give each shot its own first frame")
            return {'CANCELLED'}
        for m in [m for m in scene.timeline_markers if m.camera]:
            scene.timeline_markers.remove(m)
        for shot in shots:
            scene.timeline_markers.new(shot.camera.name, frame=shot.start).camera = shot.camera
        return {'FINISHED'}


# ---------------------------------------------------------------- rendering

def folder(scene):
    """Where the pictures go, or None when the project has no place yet."""
    path = scene.lens_gen.shot_folder
    if path.startswith("//") and not bpy.data.filepath:
        return None
    return bpy.path.abspath(path)


def file_names(shots):
    """One clean file name per shot, numbered so that they sort in list order and never clash."""
    return [f"{n:02d}_{bpy.path.clean_name(s.camera.name)}" for n, s in enumerate(shots, 1)]


class Job:
    """Renders the shots one by one and puts the scene back afterwards."""

    def __init__(self, scene, animation):
        self.scene, self.animation = scene, animation
        r = scene.render
        self.saved = {'lock': r.use_lock_interface, 'camera': scene.camera, 'path': r.filepath, 'frame': scene.frame_current,
                      'markers': [(m, m.camera) for m in scene.timeline_markers if m.camera],
                      'format': (getattr(r.image_settings, "media_type", None), r.image_settings.file_format)}
        r.use_lock_interface = True          # settings change between the frames
        self.range = (scene.frame_start, scene.frame_end)      # of the setup that is on now
        shots = ready(scene)
        root = folder(scene)
        self.shots = [(s.camera, s.start, s.end, os.path.join(root, name))
                      for s, name in zip(shots, file_names(shots))]
        for m, _camera in self.saved['markers']:       # a marker would take over the camera
            m.camera = None
        if not animation and compat.is_movie(scene):
            compat.still_format(scene)

    def _use(self, camera):
        scene = self.scene
        scene.frame_start, scene.frame_end = self.range
        scene.camera = camera
        output.switch(scene)
        self.range = (scene.frame_start, scene.frame_end)

    def prepare(self, n):
        scene, (camera, start, end, path) = self.scene, self.shots[n]
        live.busy[0] = True
        self._use(camera)
        scene.frame_start, scene.frame_end = start, end
        scene.frame_set(start)
        live.refresh(scene, force=True)
        live.ready_to_render(scene)
        if self.animation and not compat.is_movie(scene):
            path = os.path.join(path, os.path.basename(path) + "_")
        scene.render.filepath = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        state['name'] = camera.name

    def finish(self):
        scene, saved = self.scene, self.saved
        self._use(saved['camera'])
        live.busy[0] = False
        for m, camera in saved['markers']:
            m.camera = camera
        scene.render.filepath = saved['path']
        scene.render.use_lock_interface = saved['lock']
        media, kind = saved['format']
        if media:
            scene.render.image_settings.media_type = media
        scene.render.image_settings.file_format = kind
        scene.frame_set(saved['frame'])
        live.refresh(scene, force=True)
        state.update(left=[], total=0, done=0, name="")


class LENSGEN_OT_render_shots(ops._NeedsCamera, bpy.types.Operator):
    bl_idname = "lens_gen.render_shots"
    bl_label = "Render All Shots"

    mode: EnumProperty(items=[('PICTURES', "Pictures", "Render the first frame of every ticked shot"),
                              ('ANIMATION', "Animations", "Render all frames of every ticked shot")])

    _job = _timer = None

    @classmethod
    def description(cls, context, properties):
        return (cls.bl_rna.properties['mode'].enum_items[properties.mode].description +
                ", each with its own camera settings. Esc stops")

    @classmethod
    def poll(cls, context):
        return bool(ready(context.scene)) and not state['left'] and not bpy.app.is_job_running('RENDER')

    def _start(self, context):
        if folder(context.scene) is None:
            self.report({'WARNING'}, "Save your project first, or choose a folder for the shots")
            return False
        self._job = Job(context.scene, self.mode == 'ANIMATION')
        state.update(left=list(range(len(self._job.shots))), total=len(self._job.shots), done=0)
        return True

    def execute(self, context):
        """Without a window: everything in one go."""
        if not self._start(context):
            return {'CANCELLED'}
        try:
            while state['left']:
                self._job.prepare(state['left'][0])
                bpy.ops.render.render(animation=self._job.animation, write_still=not self._job.animation,
                                      scene=context.scene.name)
                state['left'].pop(0)
                state['done'] += 1
            total = state['total']
        finally:
            self._job.finish()
        self.report({'INFO'}, f"Rendered {total} shots to {folder(context.scene)}")
        return {'FINISHED'}

    # ---- with a window: one render job after the other

    def _render_done(self, *_):
        if self._event != 'STOPPED':
            self._event = 'DONE'

    def _render_stopped(self, *_):
        self._event = 'STOPPED'

    def invoke(self, context, event):
        if bpy.app.background:
            return self.execute(context)
        if not self._start(context):
            return {'CANCELLED'}
        self._event = 'NEXT'
        bpy.app.handlers.render_complete.append(self._render_done)
        bpy.app.handlers.render_cancel.append(self._render_stopped)
        self._timer = context.window_manager.event_timer_add(0.2, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        for lst, fn in ((bpy.app.handlers.render_complete, self._render_done),
                        (bpy.app.handlers.render_cancel, self._render_stopped)):
            if fn in lst:
                lst.remove(fn)
        context.window_manager.event_timer_remove(self._timer)
        self._job.finish()
        for area in context.screen.areas:
            area.tag_redraw()

    def cancel(self, context):
        self._end(context)

    def modal(self, context, event):
        if event.type != 'TIMER' or bpy.app.is_job_running('RENDER'):
            return {'PASS_THROUGH'}
        if self._event == 'STOPPED':
            done = state['done']
            self._end(context)
            self.report({'WARNING'}, f"Stopped after {done} shots")
            return {'CANCELLED'}
        if self._event == 'DONE':
            state['left'].pop(0)
            state['done'] += 1
            self._event = 'NEXT'
        if self._event == 'NEXT':
            if not state['left']:
                total = state['total']
                self._end(context)
                self.report({'INFO'}, f"Rendered {total} shots to {folder(context.scene)}")
                return {'FINISHED'}
            try:
                self._job.prepare(state['left'][0])
                self._event = 'RENDERING'
                bpy.ops.render.render('INVOKE_DEFAULT', animation=self._job.animation,
                                      write_still=not self._job.animation, scene=context.scene.name)
            except (RuntimeError, OSError) as exc:
                self._end(context)
                self.report({'ERROR'}, str(exc).strip())
                return {'CANCELLED'}
            for area in context.screen.areas:
                area.tag_redraw()
        return {'PASS_THROUGH'}


class LENSGEN_UL_shots(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        split = layout.split(factor=0.62, align=True)
        row = split.row(align=True)
        row.prop(item, "use", text="")
        if item.camera:
            row.prop(item.camera, "name", text="", emboss=False, icon='CAMERA_DATA')
        else:
            row.label(text="Camera is gone", icon='ERROR')
        row = split.row(align=True)
        row.alignment = 'RIGHT'
        row.label(text=f"{item.start} - {item.end}")


classes = (LENSGEN_UL_shots, LENSGEN_OT_shot_add, LENSGEN_OT_shot_edit, LENSGEN_OT_shots_timeline,
           LENSGEN_OT_render_shots)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
