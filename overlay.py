"""Drawings in the 3D view: extra composition guides and the focus view. Never in the render."""

from math import cos, pi, sin, sqrt

import bpy
import gpu
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from . import focus

CROPS = {'NONE': None, '16:9': 16 / 9, '9:16': 9 / 16, '1:1': 1.0, '4:5': 4 / 5, '2.39:1': 2.388, '1.85:1': 1.85}
NEAR, FAR = (0.1, 0.45, 1.0, 0.38), (1.0, 0.25, 0.1, 0.38)        # too close, too far
_handles = []


# ---------------------------------------------------------------- shapes in a 0..1 frame

def spiral(flip_x=False, flip_y=False, turns=9, steps=72):
    """Golden spiral and its squares, stretched to the frame: (curve points, dividing lines)."""
    phi = (1 + sqrt(5)) / 2
    x0, y0, x1, y1 = 0.0, 0.0, phi, 1.0
    curve, lines = [], []
    for n in range(turns):
        side = n % 4
        size = min(x1 - x0, y1 - y0)
        if side == 0:          # square on the left; the arc turns around its lower right corner
            centre, start = (x0 + size, y0), pi
            x0 += size
            lines.append(((x0, y0), (x0, y1)))
        elif side == 1:        # on top
            centre, start = (x0, y1 - size), pi / 2
            y1 -= size
            lines.append(((x0, y1), (x1, y1)))
        elif side == 2:        # on the right
            centre, start = (x1 - size, y1), 0.0
            x1 -= size
            lines.append(((x1, y0), (x1, y1)))
        else:                  # at the bottom
            centre, start = (x1, y0 + size), -pi / 2
            y0 += size
            lines.append(((x0, y0), (x1, y0)))
        for i in range(steps + 1):
            a = start - pi / 2 * i / steps
            curve.append((centre[0] + size * cos(a), centre[1] + size * sin(a)))

    def place(p):
        x, y = p[0] / phi, p[1]
        return (1 - x if flip_x else x, 1 - y if flip_y else y)
    return [place(p) for p in curve], [tuple(place(p) for p in line) for line in lines]


def grid(columns, rows):
    return ([((i / columns, 0), (i / columns, 1)) for i in range(1, columns)] +
            [((0, i / rows), (1, i / rows)) for i in range(1, rows)])


def crop(frame_ratio, ratio):
    """The box of another shape inside the frame: (x0, y0, x1, y1)."""
    w, h = (ratio / frame_ratio, 1.0) if ratio < frame_ratio else (1.0, frame_ratio / ratio)
    return 0.5 - w / 2, 0.5 - h / 2, 0.5 + w / 2, 0.5 + h / 2


def color(data):
    """Blender's own guide color in 5.x. Its first setting is a mid gray that is hard to see, so ours is white then."""
    native = data.bl_rna.properties.get("composition_guide_color")
    if native is None:
        return tuple(data.lens_gen.guide_color)
    rgba = tuple(data.composition_guide_color)
    first = all(abs(a - b) < 1e-4 for a, b in zip(rgba, native.default_array))
    return (1.0, 1.0, 1.0, 0.8) if first else rgba


# ---------------------------------------------------------------- drawing

def _view_camera(context):
    space, scene = context.space_data, context.scene
    if space is None or space.type != 'VIEW_3D' or not space.overlay.show_overlays:
        return None
    cam = space.camera if space.use_local_camera else scene.camera
    return cam if cam is not None and cam.type == 'CAMERA' else None


def _pose(cam):
    loc, rot, _scale = cam.matrix_world.decompose()
    return loc, rot


def frame_box(context, cam):
    """Lower left and upper right corner of the camera frame in the region, in pixels."""
    loc, rot = _pose(cam)
    corners = [loc + rot @ v for v in cam.data.view_frame(scene=context.scene)]
    points = [view3d_utils.location_3d_to_region_2d(context.region, context.region_data, c) for c in corners]
    if any(p is None for p in points):
        return None
    xs, ys = [p.x for p in points], [p.y for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _lines(points, kind, rgba, width):
    """A line with a thin dark edge, so it shows on bright and on dark pictures."""
    _line(points, kind, (0, 0, 0, 0.55 * rgba[3]), width + 2 * bpy.context.preferences.system.ui_scale)
    _line(points, kind, rgba, width)


def _line(points, kind, rgba, width):
    shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.bind()
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", rgba)
    batch_for_shader(shader, kind, {"pos": [(x, y, 0.0) for x, y in points]}).draw(shader)


def _boxes(boxes, rgba):
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.uniform_float("color", rgba)
    verts, index = [], []
    for x0, y0, x1, y1 in boxes:
        n = len(verts)
        verts += [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        index += [(n, n + 1, n + 2), (n, n + 2, n + 3)]
    batch_for_shader(shader, 'TRIS', {"pos": verts}, indices=index).draw(shader)


def draw_guides():
    context = bpy.context
    cam = _view_camera(context)
    if cam is None or context.region_data.view_perspective != 'CAMERA':
        return
    s = cam.data.lens_gen
    ratio = CROPS.get(s.guide_crop)
    if not (s.guide_spiral or s.guide_grid or ratio):
        return
    box = frame_box(context, cam)
    if box is None:
        return
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w < 4 or h < 4:
        return

    def at(p):
        return x0 + p[0] * w, y0 + p[1] * h
    rgba, width = color(cam.data), context.preferences.system.ui_scale
    gpu.state.blend_set('ALPHA')
    try:
        if ratio:
            a, b, c, d = crop(w / h, ratio)
            (ax, ay), (cx, cy) = at((a, b)), at((c, d))
            if s.guide_dim:
                _boxes([(x0, y0, ax, y1), (cx, y0, x1, y1), (ax, y0, cx, ay), (ax, cy, cx, y1)],
                       (0, 0, 0, s.guide_dim))
            _lines([(ax, ay), (cx, ay), (cx, cy), (ax, cy), (ax, ay)], 'LINE_STRIP', rgba[:3] + (1.0,), 1.5 * width)
        if s.guide_grid:
            pairs = grid(s.guide_columns, s.guide_rows)
            if pairs:
                _lines([at(p) for line in pairs for p in line], 'LINES', rgba, width)
        if s.guide_spiral:
            curve, squares = spiral(s.guide_flip_x, s.guide_flip_y)
            _lines([at(p) for line in squares for p in line], 'LINES', rgba[:3] + (rgba[3] * 0.4,), width)
            _lines([at(p) for p in curve], 'LINE_STRIP', rgba, 1.5 * width)
    finally:
        gpu.state.blend_set('NONE')


def _plane(cam, scene, distance):
    """Four corners of the camera's picture at a distance."""
    frame = cam.data.view_frame(scene=scene)
    loc, rot = _pose(cam)
    if cam.data.type == 'ORTHO':
        return [loc + rot @ Vector((v.x, v.y, -distance)) for v in frame]
    return [loc + rot @ (v * (distance / -v.z)) for v in frame]


def draw_focus():
    context = bpy.context
    scene = context.scene
    if not scene.lens_gen.focus_view:
        return
    cam = _view_camera(context)
    if cam is None or cam.data.type == 'PANO':
        return
    found = focus.sharp_range(cam.data, focus.current_distance(cam, context.evaluated_depsgraph_get()))
    near, far = found
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_mask_set(False)
    try:
        # everything behind the far plane, then everything in front of the near one
        for distance, test, rgba in ((far, 'LESS_EQUAL', FAR), (near, 'GREATER', NEAR)):
            if distance is None or not cam.data.clip_start < distance:
                continue
            gpu.state.depth_test_set(test)
            shader.uniform_float("color", rgba)
            batch_for_shader(shader, 'TRIS', {"pos": _plane(cam, scene, distance)},
                             indices=[(0, 1, 2), (0, 2, 3)]).draw(shader)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(True)
        gpu.state.blend_set('NONE')


def register():
    if bpy.app.background:
        return
    add = bpy.types.SpaceView3D.draw_handler_add
    _handles.append(add(draw_guides, (), 'WINDOW', 'POST_PIXEL'))
    _handles.append(add(draw_focus, (), 'WINDOW', 'POST_VIEW'))


def unregister():
    for h in _handles:
        bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
    _handles.clear()
