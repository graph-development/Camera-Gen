"""Camera Gen: real camera settings, lens looks, moves, a camera rig and render setup in one panel."""

import bpy

from . import (bake, exposure, focus, follow_rig, library, links, live, motion, ops, output, overlay, path, props, rig,
               shots, ui)
from . import title_buttons
from . import gt_updates  # gt_updates


class LENSGEN_AP_preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    def draw(self, context):
        layout = self.layout
        row = layout.row()
        row.enabled = False
        row.label(text="Saved looks: " + library.user_file(), icon='FILE_FOLDER')
        gt_updates.draw_preferences(layout)  # gt_updates
        links.guide_button(layout)
        links.help_button(layout)


_modules = (library, rig, props, ops, exposure, focus, output, shots, motion, follow_rig, path, bake, overlay, ui, live)


def register():
    bpy.utils.register_class(LENSGEN_AP_preferences)
    for m in _modules:
        m.register()
    gt_updates.register(__package__)  # gt_updates


def unregister():
    gt_updates.unregister()  # gt_updates
    title_buttons.unregister()
    for m in reversed(_modules):
        m.unregister()
    bpy.utils.unregister_class(LENSGEN_AP_preferences)
