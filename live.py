"""Keeps the scene in step with the active camera: its render setup, Manual Mode and lens character."""

import queue
import sys
import threading
import traceback

import bpy

from . import compat, exposure, finish, output

busy = [False]          # Render All Cameras switches cameras by itself


# ---------------------------------------------------------------- safe changes while a render runs
# Blender renders in a second thread. Changing a setting from there can crash the window (always possible, seen in
# 4.2), so the renderer hands the change to the main thread and waits for the few milliseconds it takes.
# It may only wait at the start of a frame. Later, EEVEE holds the graphics card while it looks at the moments between
# the frames for motion blur, and the main thread can be stuck waiting for exactly that (measured in 4.2 and 5.2).

_jobs = queue.SimpleQueue()
_pumping = [False]
_moment = ['OUTSIDE']   # of the frame that renders now: START until its settings are in, then BUSY


def _pump():
    """Runs in the main thread as long as some scene changes between frames."""
    while True:
        try:
            fn, args, taken, done = _jobs.get_nowait()
        except queue.Empty:
            break
        if not taken.acquire(blocking=False):
            continue                   # too late, the renderer did it itself
        try:
            fn(*args)
        except Exception:              # one bad setting must not stop this timer: every later frame needs it
            traceback.print_exc()
        finally:
            done.set()
    rendering = bpy.app.is_job_running('RENDER')
    if rendering or any(_changes_while_rendering(s) for s in bpy.data.scenes):
        return 0.0 if rendering else 0.25
    _pumping[0] = False
    return None


def _start_pump():
    if not bpy.app.background and not _pumping[0]:
        _pumping[0] = True
        bpy.app.timers.register(_pump, first_interval=0, persistent=True)


def _safely(fn, *args):
    if threading.current_thread() is threading.main_thread() or not _pumping[0]:
        fn(*args)
        return
    taken, done = threading.Lock(), threading.Event()
    _jobs.put((fn, args, taken, done))
    if done.wait(5):
        return
    if taken.acquire(blocking=False):  # the window is busy with something else, for example it is being dragged
        fn(*args)
    else:
        done.wait(5)


def _playing():
    wm = bpy.context.window_manager
    return any(w.screen and w.screen.is_animation_playing for w in wm.windows) if wm else False


def _free():
    return not busy[0] and not bpy.app.is_job_running('RENDER') and not _playing()


def _later():
    """A marker changed the camera while scrubbing or playing: use its setup as soon as that stops."""
    if not _free():
        return 0.3
    for scene in bpy.data.scenes:
        refresh(scene, setup=True)
    return None


def _soon():
    if not bpy.app.background and not bpy.app.timers.is_registered(_later):
        bpy.app.timers.register(_later, first_interval=0.1)


def _changes_while_rendering(scene):
    """Camera Gen has to change the scene between frames: other cameras by markers, or keyed settings."""
    if len({m.camera for m in scene.timeline_markers if m.camera}) > 1:
        return True
    cam = scene.camera
    if cam is None or cam.type != 'CAMERA':
        return False
    return any(p.startswith("lens_gen.") or p == "dof.aperture_fstop" and cam.data.lens_gen.use_manual
               for p in compat.animated_paths(cam.data.animation_data))


def ready_to_render(scene):
    """Before a render starts: get the main thread ready when settings change between the frames."""
    if _changes_while_rendering(scene):
        _start_pump()
        # Blender's own switch for this: the window waits while a frame renders, so both never collide
        if not scene.render.use_lock_interface:
            scene.render.use_lock_interface = True


def refresh(scene, force=False, setup=False, graph=None):
    if setup and _free():
        output.switch(scene)
        ready_to_render(scene)
    exposure.sync(scene, graph)
    finish.sync(scene, force=force, graph=graph)


def changed(data):
    """A camera's own settings changed."""
    for scene in bpy.data.scenes:
        if scene.camera and scene.camera.data == data:
            if exposure.grain(data) and not finish.is_installed(scene):
                finish.install(scene)
            refresh(scene, force=True)


@bpy.app.handlers.persistent
def _on_change(scene, depsgraph=None):
    if scene is not None:
        try:
            refresh(scene, setup=True)
        except AttributeError:         # Blender is drawing right now and allows no changes
            _soon()


@bpy.app.handlers.persistent
def _on_frame(scene, graph=None):
    if scene is None:
        return
    if threading.current_thread() is threading.main_thread():
        _frame(scene, graph)
    elif _moment[0] == 'START':
        _moment[0] = 'BUSY'            # the rest of this frame is motion blur or another view layer: nothing changes
        _safely(_frame, scene, graph)
    elif _moment[0] == 'OUTSIDE' and bpy.app.is_job_running('RENDER'):
        _frame(scene, graph)           # Viewport Render Animation in 5.x: Blender itself stops the window meanwhile


def _frame(scene, graph):
    refresh(scene, force=True, graph=graph)
    if threading.current_thread() is threading.main_thread():
        if scene.lens_gen.setup_camera != scene.camera:
            _soon()


@bpy.app.handlers.persistent
def _on_render(scene, *_):
    _moment[0] = 'START'
    # with keyed settings the frame that follows brings the right values by itself
    if scene is not None and not _changes_while_rendering(scene):
        refresh(scene, force=True)


@bpy.app.handlers.persistent
def _on_rendered(*_):
    _moment[0] = 'OUTSIDE'


class _At:
    """Camera settings as they will be at another time."""

    def __init__(self, item, keys, prefix=""):
        self._item, self._keys, self._prefix = item, keys, prefix

    def __getattr__(self, name):
        path = self._prefix + name
        value = getattr(self._item, name)
        if name in {"lens_gen", "dof"}:
            return _At(value, self._keys, path + ".")
        if path not in self._keys:
            return value
        if not hasattr(value, "__len__"):
            return type(value)(self._keys[path].get(0, value))
        return tuple(self._keys[path].get(i, v) for i, v in enumerate(value))


def _prepare(scene, frame):
    """Blender reads the compositor before it tells add-ons about the next frame, so be one frame ahead."""
    if not finish.is_installed(scene) or not _changes_while_rendering(scene):
        return
    cuts = sorted(((m.frame, m.camera) for m in scene.timeline_markers if m.camera and m.frame <= frame),
                  key=lambda cut: cut[0])
    camera = cuts[-1][1] if cuts else scene.camera
    keys, ad = {}, camera.data.animation_data if camera and camera.type == 'CAMERA' else None
    for fc in compat.action_curves(ad) if ad else ():
        if not fc.mute:
            keys.setdefault(fc.data_path, {})[fc.array_index] = fc.evaluate(compat.key_time(scene, frame))
    finish.prepare(scene, camera, _At(camera.data, keys) if keys else None)


def _is_animation():
    """Whether the render that starts now is an animation. Blender does not tell, but its running tool knows."""
    if bpy.app.background:
        return any(a in {"-a", "--render-anim"} for a in sys.argv)
    ops = [o for w in bpy.context.window_manager.windows for o in w.modal_operators if o.bl_idname == "RENDER_OT_render"]
    return any(o.properties.animation for o in ops)


@bpy.app.handlers.persistent
def _on_render_start(scene, *_):
    if scene is not None:
        _safely(_prepare, scene, scene.frame_start if _is_animation() else scene.frame_current)


@bpy.app.handlers.persistent
def _on_written(scene, *_):
    if scene is not None and scene.frame_current + scene.frame_step <= scene.frame_end:
        _safely(_prepare, scene, scene.frame_current + scene.frame_step)


@bpy.app.handlers.persistent
def _on_load(*_):
    output.forget()
    for scene in bpy.data.scenes:
        refresh(scene, force=True)


@bpy.app.handlers.persistent
def _on_undo(*_):
    output.forget()                    # the camera may hold an older setup again: look at it once more


HANDLERS = (("depsgraph_update_post", _on_change), ("frame_change_post", _on_frame), ("undo_post", _on_undo),
            ("redo_post", _on_undo),
            ("load_post", _on_load), ("render_init", _on_render_start), ("render_pre", _on_render),
            ("render_post", _on_rendered), ("render_write", _on_written), ("render_complete", _on_rendered),
            ("render_cancel", _on_rendered))


def register():
    for name, fn in HANDLERS:
        getattr(bpy.app.handlers, name).append(fn)


def unregister():
    for timer in (_later, _pump):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    _pumping[0] = False
    for name, fn in HANDLERS:
        lst = getattr(bpy.app.handlers, name)
        if fn in lst:
            lst.remove(fn)
