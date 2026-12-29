"""One panel with four tabs. What people use every day is open, the rest is folded away."""

import textwrap

import bpy

from . import exposure, finish, focus, follow_rig, library, links, motion, ops, output, shots, title_buttons, zoom
from . import gt_updates  # gt_updates

CATEGORY = "Camera Gen"


def fold(layout, idname, title, icon='NONE', closed=True, toggle=None):
    """A section that folds. Returns its body, or None while it is closed."""
    header, body = layout.panel("lens_gen_" + idname, default_closed=closed)
    if toggle:
        header.prop(*toggle, text="")
    header.label(text=title, icon=icon)
    return body


def split(layout):
    """Column with names on the left and values on the right."""
    col = layout.column()
    col.use_property_split = True
    col.use_property_decorate = False
    return col


def big(layout, scale=1.4):
    row = layout.row(align=True)
    row.scale_y = scale
    return row


def _wrap(layout, context, text):
    width = max(20, int(context.region.width / (7.5 * context.preferences.system.ui_scale)))
    col = layout.column(align=True)
    col.scale_y = 0.85
    for line in textwrap.wrap(text, width):
        col.label(text=line)


def _problem(layout, context):
    """Say it when the saved lenses and setups could not be read."""
    if library.problem[0]:
        col = layout.column()
        col.alert = True
        _wrap(col, context, library.problem[0])


# ---------------------------------------------------------------- guides

def guide_names(data):
    s = data.lens_gen
    names = [label for key, label in GUIDES if getattr(data, key, False)]
    names += [n for on, n in ((s.guide_spiral, "Golden Spiral"), (s.guide_grid, f"{s.guide_columns} x {s.guide_rows}"),
                              (s.guide_crop != 'NONE', f"Crop {s.guide_crop}")) if on]
    return names


GUIDES = (("show_composition_thirds", "Rule of Thirds"), ("show_composition_golden", "Golden Ratio"),
          ("show_composition_center", "Center Cross"), ("show_composition_center_diagonal", "Diagonals"),
          ("show_composition_golden_tria_a", "Golden Triangle A"), ("show_composition_golden_tria_b", "Golden Triangle B"),
          ("show_composition_harmony_tri_a", "Harmony A"), ("show_composition_harmony_tri_b", "Harmony B"),
          ("show_safe_areas", "Title Safe Areas"))


class LENSGEN_PT_guides(bpy.types.Panel):
    """Opens from the Guides button."""
    bl_label = "Guides"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_options = {'INSTANCED'}
    bl_ui_units_x = 13

    def draw(self, context):
        layout, cam = self.layout, ops.active_camera(context)
        if cam is None:
            return
        data = cam.data
        s = data.lens_gen
        col = layout.column(align=True)
        for key, label in GUIDES[:4]:
            col.prop(data, key, text=label)
        row = col.row(align=True)
        row.prop(s, "guide_spiral")
        sub = row.row(align=True)
        sub.active = s.guide_spiral
        sub.prop(s, "guide_flip_x", text="", icon='ARROW_LEFTRIGHT', toggle=True)
        sub.prop(s, "guide_flip_y", text="", icon='SORT_ASC', toggle=True)
        col = layout.column(align=True)
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for key, label in GUIDES[4:8]:
            grid.prop(data, key, text=label.replace("Golden Triangle", "Triangle"))
        layout.prop(data, "show_safe_areas", text="Title Safe Areas")
        layout.separator()
        row = layout.row(align=True)
        row.prop(s, "guide_grid")
        sub = row.row(align=True)
        sub.active = s.guide_grid
        sub.prop(s, "guide_columns", text="")
        sub.prop(s, "guide_rows", text="")
        col = layout.column(align=True)
        col.label(text="Crop Lines")
        grid = col.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        for item in s.bl_rna.properties["guide_crop"].enum_items:
            grid.prop_enum(s, "guide_crop", item.identifier)
        sub = col.row()
        sub.active = s.guide_crop != 'NONE'
        sub.prop(s, "guide_dim")
        native = hasattr(data, "composition_guide_color")
        layout.prop(data if native else s, "composition_guide_color" if native else "guide_color", text="Color")


# ---------------------------------------------------------------- Lens tab

def meter_text(stops):
    if abs(stops) < 0.05:
        return "Correct"
    return f"{abs(stops):.1f} stops too {'bright' if stops > 0 else 'dark'}"


def draw_manual(layout, context, data):
    s = data.lens_gen
    row = big(layout)
    row.prop(s, "use_manual", icon='CAMERA_DATA', toggle=True)
    row.menu("LENSGEN_MT_quick_start", text="Quick Start")
    if not s.use_manual:
        return
    box = layout.box()
    stops = exposure.meter(data)
    row = box.row(align=True)
    row.progress(factor=max(0.0, min(1.0, 0.5 + stops / 8)), type='BAR', text=meter_text(stops))
    row.operator("lens_gen.measure", text="", icon='LIGHT_SUN')
    col = box.column(align=True)
    for setting, owner, name, text, auto in (
            ('ISO', s, "iso", "ISO", "auto_iso"), ('SHUTTER', s, "shutter", "Shutter 1/", "auto_shutter"),
            ('APERTURE', data.dof, "aperture_fstop", "Aperture f/", "auto_aperture"),
            ('WHITE', s, "kelvin", "White Balance", "auto_white")):
        parts = col.split(factor=0.38, align=True)
        parts.label(text=text)
        row = parts.row(align=True)
        value = row.row(align=True)
        value.enabled = not getattr(s, auto)
        op = value.operator("lens_gen.stop", text="", icon='TRIA_LEFT')
        op.setting, op.up = setting, False
        value.prop(owner, name, text="")
        op = value.operator("lens_gen.stop", text="", icon='TRIA_RIGHT')
        op.setting, op.up = setting, True
        small = row.row(align=True)
        small.ui_units_x = 1.6
        small.prop(s, auto, text="Auto", toggle=True)
    if s.auto_white and not s.measured:
        box.label(text="Click the sun to measure the light", icon='INFO')
    body = fold(box, "manual_more", "More")
    if body:
        col = split(body)
        sub = col.row()
        sub.active = s.auto_iso or s.auto_shutter or s.auto_aperture
        sub.prop(s, "compensation", text="Brightness")
        col.prop(s, "tint")
        col.prop(s, "blur")
        col.prop(s, "iso_grain")
        angle = 360 * exposure.frame_rate(context.scene) / s.shutter
        body.label(text=f"Shutter angle {angle:.0f}°" + ("  (180° is the film look)" if abs(angle - 180) > 4 else
                                                         "  (film look)"))


class LENSGEN_MT_quick_start(bpy.types.Menu):
    bl_label = "Quick Start"

    def draw(self, context):
        for key, values in exposure.QUICK.items():
            self.layout.operator("lens_gen.quick_start", text=values[0]).preset = key


def draw_looks(layout, context, data):
    b = context.window_manager.lens_gen
    row = layout.row(align=True)
    row.prop(b, "family", text="")
    row.prop(b, "search", text="", icon='VIEWZOOM')
    if b.family == library.MINE:
        _problem(layout, context)
    layout.template_icon_view(b, "look", show_labels=True, scale=6.0, scale_popup=5.0)
    look = library.get(b.look)
    if look:
        info = f"{look['focal']:g} mm  f/{look['fstop']:g}"
        if look['ratio'] != 1.0:
            info += f"  {look['ratio']:g}x squeeze"
        if look['fisheye']:
            info += f"  {look['fisheye']:g}° fisheye"
        col = layout.column(align=True)
        col.label(text=f"{look['name']}   {info}")
        _wrap(col, context, look['desc'])
        if look['fisheye'] and context.scene.render.engine != 'CYCLES':
            col.label(text="Fisheye needs Cycles", icon='ERROR')
    row = big(layout, 1.2)
    row.operator("lens_gen.apply", icon='CHECKMARK')
    row.prop(b, "auto_apply", text="", icon='RESTRICT_SELECT_OFF')
    row.operator("lens_gen.save", text="", icon='ADD')
    if look and look['family'] == library.MINE:
        row.operator("lens_gen.delete", text="", icon='TRASH')


def draw_focus(layout, context, camera):
    data, scene = camera.data, context.scene
    s, dof = data.lens_gen, data.dof
    layout.active = dof.use_dof
    row = big(layout, 1.2)
    row.operator("lens_gen.pick_focus", icon='EYEDROPPER')
    row.operator("lens_gen.focus_selected", text="Selected", icon='RESTRICT_SELECT_OFF')
    m = focus.marker(camera)
    target = m.parent if m else dof.focus_object
    if dof.focus_object is None:
        split(layout).prop(dof, "focus_distance", text="Distance")
    else:
        row = layout.row(align=True)
        row.label(text=f"Follows {target.name}" if target else "Focus marker", icon='OBJECT_ORIGIN')
        row.operator("lens_gen.focus_clear", text="", icon='X')
    if data.type != 'PANO':
        near, far = focus.sharp_range(data, focus.current_distance(camera, context.evaluated_depsgraph_get()))
        layout.label(text=f"Sharp from {near:.2f} m " + (f"to {far:.2f} m" if far else "to the horizon"))
    layout.prop(scene.lens_gen, "focus_view", icon='OVERLAY', toggle=True)
    col = layout.column(align=True)
    row = col.row(align=True)
    row.operator("lens_gen.pick_focus", text="Change Focus Smoothly", icon='ANIM').change = True
    row.operator("lens_gen.focus_selected", text="", icon='RESTRICT_SELECT_OFF').change = True
    col.prop(s, "focus_frames", text="Frames")
    for con in focus.changes(m) if m else ():
        first, last = focus.change_frames(scene, m, con)
        to = con.target.parent if con.target else None
        row = col.row(align=True)
        row.label(text=f"{first} to {last}:  {to.name if to else 'a spot'}", icon='KEYFRAME_HLT')
        row.operator("lens_gen.focus_change_remove", text="", icon='X').name = con.name


def draw_optics(layout, cam):
    col = split(layout)
    if cam.type == 'PANO':
        col.prop(cam, "panorama_type", text="Projection")
        if cam.panorama_type == 'FISHEYE_EQUISOLID':
            col.prop(cam, "fisheye_lens", text="Focal Length")
            col.prop(cam, "fisheye_fov", text="Field of View")
    else:
        col.prop(cam, "lens", text="Focal Length")
    col.prop(cam.lens_gen, "sensor")
    col.prop(cam, "sensor_width", text="Sensor Width")
    dof = cam.dof
    if not cam.lens_gen.use_manual:
        col.prop(dof, "aperture_fstop", text="Aperture f/")
    col.prop(dof, "aperture_blades", text="Blades")
    sub = col.column()
    sub.active = dof.aperture_blades >= 3
    sub.prop(dof, "aperture_rotation", text="Blade Rotation")
    col.prop(dof, "aperture_ratio", text="Squeeze")
    col.separator()
    col.prop(cam.lens_gen, "focus_follow")
    col.prop(dof, "focus_object", text="Focus Object")


def draw_character(layout, context, s):
    if not finish.is_installed(context.scene):
        layout.operator("lens_gen.finish", text="Add to Compositor", icon='NODE_COMPOSITING')
        return
    col = split(layout)
    col.active = s.use_character
    for keys in (("distortion", "ca", "vignette"), ("bloom", "halation", "streaks"), ("softness", "warmth", "grain")):
        sub = col.column(align=True)
        for key in keys:
            sub.prop(s, key)
        if "streaks" in keys and s.streaks > 0:
            sub.prop(s, "streak_color")
    row = layout.row(align=True)
    row.operator("lens_gen.reset", icon='LOOP_BACK')
    row.operator("lens_gen.finish", text="", icon='X').remove = True


def draw_lens(layout, context, camera):
    data = camera.data
    draw_manual(layout, context, data)
    body = fold(layout, "looks", "Lens Looks", 'PRESET', closed=False)
    if body:
        draw_looks(body, context, data)
    body = fold(layout, "focus", "Focus", closed=False, toggle=(data.dof, "use_dof"))
    if body:
        draw_focus(body, context, camera)
    body = fold(layout, "character", "Lens Character", toggle=(data.lens_gen, "use_character"))
    if body:
        draw_character(body, context, data.lens_gen)
    body = fold(layout, "optics", "Optics", 'OPTIONS')
    if body:
        draw_optics(body, data)


# ---------------------------------------------------------------- Move tab

def draw_move(layout, context, camera):
    s, scene = camera.data.lens_gen, context.scene
    body = fold(layout, "moves", "Camera Moves", 'ANIM', closed=False)
    if body:
        is_zoom = s.move_preset in zoom.PRESETS
        col = body.column(align=True)
        col.prop(s, "move_category", text="")
        col.prop(s, "move_preset", text="")
        row = col.row(align=True)
        row.prop(s, "move_start")
        row.prop(s, "move_duration")
        col.prop(s, "move_amount", text="Distance" if is_zoom else "Amount")
        col.prop(s, "move_easing", text="")
        body.prop(s, "move_target")
        if is_zoom and not s.move_target:
            body.label(text="Pick a subject to hold", icon='INFO')
        active = motion.layer(camera, 'MOVE')
        row = big(body)
        row.operator("lens_gen.move", text=("Update " if active else "Apply ") + ("Dolly Zoom" if is_zoom else "Move"),
                     icon='PLAY')
        if active:
            row.operator("lens_gen.remove_move", text="", icon='X')
    body = fold(layout, "shake", "Camera Shake", 'FORCE_TURBULENCE')
    if body:
        col = body.column(align=True)
        col.prop(s, "shake_preset", text="")
        for key in ("shake_strength", "shake_speed", "shake_seed"):
            col.prop(s, key)
        row = col.row(align=True)
        row.prop(s, "shake_start")
        row.prop(s, "shake_loop")
        active = motion.layer(camera, 'SHAKE')
        row = big(body, 1.2)
        row.operator("lens_gen.shake", text="Update Shake" if active else "Apply Shake")
        if active:
            row.operator("lens_gen.remove_shake", text="", icon='X')
    body = fold(layout, "path", "Path Camera", 'CURVE_DATA')
    if body:
        row = body.row(align=True)
        row.prop(s, "path_curve", text="")
        row.operator("lens_gen.draw_path", text="Draw", icon='GREASEPENCIL')
        if s.path_curve and s.path_curve.type == 'CURVE' and not s.path_curve.data.use_path:
            body.prop(s.path_curve.data, "use_path", text="Path Animation")
        body.prop(s, "path_target")
        col = body.column(align=True)
        if not s.path_target:
            col.prop(s, "path_ahead", slider=True)
        col.prop(s, "path_progress", slider=True)
        active = motion.layer(camera, 'PATH')
        row = big(body, 1.2)
        row.operator("lens_gen.path", text="Update Path" if active else "Ride Path")
        if active:
            row.operator("lens_gen.remove_path", text="", icon='X')
    body = fold(layout, "bake", "Bake Camera", 'REC')
    if body:
        body.label(text=f"Scene frames {scene.frame_start} to {scene.frame_end}")
        body.operator("lens_gen.bake")


# ---------------------------------------------------------------- Render tab

def draw_size(layout, context):
    render = context.scene.render
    size, shape = output.current(render)
    col = layout.column(align=True)
    row = big(col, 1.2)
    for key in output.SIZES:
        op = row.operator("lens_gen.resolution", text=output.SIZE_NAMES[key], depress=key == size)
        op.size = key
    grid = col.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
    grid.scale_y = 1.2
    for key, (label, _ratio, _use) in output.SHAPES.items():
        op = grid.operator("lens_gen.resolution", text=label, depress=key == shape)
        op.shape = key
    k = render.resolution_percentage / 100
    row = layout.row(align=True)
    row.label(text=f"{int(render.resolution_x * k)} x {int(render.resolution_y * k)} pixels")
    row.operator("lens_gen.half_size", text="Half Size Test", depress=render.resolution_percentage == 50)


def draw_rate(layout, context):
    scene = context.scene
    row = layout.row(align=True)
    key = output.rate_key(scene.render)
    row.label(text="Frame Rate")
    row.menu("LENSGEN_MT_frame_rate", text=(key or f"{exposure.frame_rate(scene):.2f}") + " fps")
    layout.prop(scene.lens_gen, "keep_speed")


class LENSGEN_MT_frame_rate(bpy.types.Menu):
    bl_label = "Frame Rate"

    def draw(self, context):
        for key in output.RATES:
            self.layout.operator("lens_gen.frame_rate", text=key + " fps").rate = key


def draw_region(layout, context):
    render = context.scene.render
    row = layout.row(align=True)
    row.operator("lens_gen.region", icon='SELECT_SET', depress=render.use_border)
    if render.use_border:
        row.operator("lens_gen.region_clear", text="", icon='X')
        layout.prop(render, "use_crop_to_border", text="Cut the Picture to the Region")


def draw_color(layout, context):
    scene, view = context.scene, context.scene.view_settings
    row = layout.row(align=True)
    for key in ('AgX', 'Filmic', 'Standard'):
        row.prop_enum(view, "view_transform", key)
    big(layout, 1.2).operator("lens_gen.brand_colors", icon='COLOR', depress=output.is_brand_color(scene))
    col = split(layout)
    col.prop(view, "look", text="Look")
    if scene.lens_gen.manual_on:
        col.label(text="Exposure: Manual Mode", icon='CAMERA_DATA')
    else:
        col.prop(view, "exposure")
    col.prop(view, "gamma")


def draw_shots(layout, context):
    scene = context.scene
    st, state = scene.lens_gen, shots.state
    if state['total']:
        layout.progress(factor=state['done'] / state['total'], type='BAR',
                        text=f"Shot {state['done'] + 1} of {state['total']}: {state['name']}")
        return
    if len(st.shots):
        row = layout.row()
        row.template_list("LENSGEN_UL_shots", "", st, "shots", st, "shot", rows=3)
        col = row.column(align=True)
        for action, icon in (('REMOVE', 'REMOVE'), ('UP', 'TRIA_UP'), ('DOWN', 'TRIA_DOWN')):
            col.operator("lens_gen.shot_edit", text="", icon=icon).action = action
        if 0 <= st.shot < len(st.shots):
            row = layout.row(align=True)
            row.prop(st.shots[st.shot], "start", text="Start")
            row.prop(st.shots[st.shot], "end", text="End")
    row = layout.row(align=True)
    row.operator("lens_gen.shot_add", text="Add This Camera", icon='ADD').source = 'ACTIVE'
    row.operator("lens_gen.shot_add", text="Add All").source = 'ALL'
    if len(st.shots):
        layout.operator("lens_gen.shots_timeline", icon='MARKER_HLT')
        layout.prop(st, "shot_folder", text="")
        if st.shot_folder.startswith("//") and not bpy.data.filepath:
            layout.label(text="Save the project or pick a folder", icon='INFO')
        row = big(layout)
        row.operator("lens_gen.render_shots", text="Render Pictures", icon='RENDER_STILL').mode = 'PICTURES'
        row.operator("lens_gen.render_shots", text="Animations", icon='RENDER_ANIMATION').mode = 'ANIMATION'


def draw_setups(layout, context):
    _problem(layout, context)
    for name in library.setups():
        row = layout.row(align=True)
        row.operator("lens_gen.setup_use", text=name, icon='BOOKMARKS').name = name
        row.operator("lens_gen.setup_delete", text="", icon='TRASH').name = name
    layout.operator("lens_gen.setup_save", icon='ADD')


def draw_render(layout, context, camera):
    body = fold(layout, "size", "Size & Shape", 'IMAGE_PLANE', closed=False)
    if body:
        draw_size(body, context)
        draw_rate(body, context)
        draw_region(body, context)
        body.prop(camera.data.lens_gen, "own_setup")
    body = fold(layout, "color", "Color", 'COLOR', closed=False)
    if body:
        draw_color(body, context)
    body = fold(layout, "shots", "Shot List", 'SEQUENCE', closed=False)
    if body:
        draw_shots(body, context)
    body = fold(layout, "setups", "My Render Setups", 'BOOKMARKS')
    if body:
        draw_setups(body, context)


# ---------------------------------------------------------------- the panel

class LENSGEN_PT_main(bpy.types.Panel):
    bl_label = CATEGORY
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY

    def draw_header_preset(self, context):
        row = self.layout.row(align=True)
        title_buttons.draw(row, links.HELP_URL, links.GUIDE_URL)

    def draw(self, context):
        layout, scene, space = self.layout, context.scene, context.space_data
        gt_updates.draw_notice(layout)  # gt_updates
        row = layout.row(align=True)
        row.prop(scene, "camera", text="", icon='OUTLINER_OB_CAMERA')
        row.operator("lens_gen.add_camera", text="", icon='ADD')
        cam = ops.active_camera(context)
        st = scene.lens_gen
        if cam is None:
            layout.label(text="Add or pick a camera to start", icon='INFO')
            if st.tab == 'RIG':
                follow_rig.draw(layout, context, None, fold, big, _wrap)
            return
        row = big(layout, 1.2)
        inside = space.region_3d.view_perspective == 'CAMERA'
        row.operator("view3d.view_camera", text="Look Through", icon='VIEW_CAMERA', depress=inside)
        if follow_rig.pivot_of(cam):       # Blender's own switch cannot move a camera that is on a rig
            row.operator("lens_gen.rig_mouse", text="", icon='VIEW_PAN', depress=follow_rig.running[0] is not None)
        else:
            row.prop(space, "lock_camera", text="", icon='VIEW_PAN')
        shading = space.shading
        live = shading.use_compositor != 'DISABLED' and shading.type in {'RENDERED', 'MATERIAL'}
        op = row.operator("lens_gen.live_preview", text="", icon='SHADING_RENDERED', depress=live)
        op.enable = not live
        names = guide_names(cam.data)
        row = big(layout, 1.2)
        row.popover("LENSGEN_PT_guides", icon='MESH_GRID',
                    text="Guides" if not names else names[0] if len(names) == 1 else f"{len(names)} Guides")
        layout.separator(factor=0.3)
        row = big(layout, 1.3)
        row.prop(st, "tab", expand=True)
        {'LENS': lambda: draw_lens(layout, context, cam), 'MOVE': lambda: draw_move(layout, context, cam),
         'RIG': lambda: follow_rig.draw(layout, context, cam, fold, big, _wrap), 'RENDER': lambda: draw_render(layout, context, cam)}[st.tab]()


classes = (LENSGEN_PT_guides, LENSGEN_MT_quick_start, LENSGEN_MT_frame_rate, LENSGEN_PT_main)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
