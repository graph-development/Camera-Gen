"""Compositor and animation differences between Blender 4.2 and 5.x, in one place.

4.2 keeps most node settings as properties; 5.x turned them into input sockets and replaced the
compositor's own Mix/Math nodes with the shader ones. Each helper tries the 5.x way first.
"""

import bpy

NEW_MIX = not hasattr(bpy.types, "CompositorNodeMixRGB")        # 5.0+
SCENE_GROUP = "compositing_node_group" in bpy.types.Scene.bl_rna.properties  # 5.0+

# values of 5.x menu sockets, by the 4.2 enum identifier
MENU_NAMES = {
    'BLOOM': "Bloom", 'FOG_GLOW': "Fog Glow", 'STREAKS': "Streaks", 'SIMPLE_STAR': "Simple Star",
    'GHOSTS': "Ghosts", 'HIGH': "High", 'MEDIUM': "Medium", 'LOW': "Low",
    'GAUSS': "Gaussian", 'FAST_GAUSS': "Fast Gaussian", 'MULTIPLY': "Multiply", 'ADD': "Add",
}


def _socket(node, name):
    for s in node.inputs:
        if s.name == name and s.enabled:
            return s
    return None


def _equal(a, b):
    """The same value, though Blender keeps numbers less exactly than Python."""
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= 1e-6 * max(1.0, abs(b))
    return a == b


def setv(node, socket, prop, value):
    """Set a node setting that is a socket in 5.x and a property in 4.2.

    Writes only on change: this also runs while frames render, and a needless write there can crash Blender.
    """
    s = _socket(node, socket) if socket else None
    if s is not None:
        if s.type == 'MENU':
            value = MENU_NAMES.get(value, value)
        current = s.default_value
        try:
            same = all(_equal(a, b) for a, b in zip(tuple(current), tuple(value)))
        except TypeError:
            same = _equal(current, value)
        if not same:
            s.default_value = value
        return
    if prop and hasattr(node, prop):
        if not _equal(getattr(node, prop), value):
            setattr(node, prop, value)
        return
    raise AttributeError(f"{node.bl_idname} has neither {socket!r} nor {prop!r}")


def getv(node, socket, prop):
    s = _socket(node, socket) if socket else None
    if s is not None:
        return s.default_value
    return getattr(node, prop)


def set_mute(node, mute):
    if node.mute != mute:
        node.mute = mute


class Mix:
    """A colour mix node with the same face in every version."""

    def __init__(self, node):
        self.node = node
        if NEW_MIX:
            self.fac, self.a, self.b = node.inputs[0], node.inputs[6], node.inputs[7]
            self.out = node.outputs[2]
        else:
            self.fac, self.a, self.b = node.inputs[0], node.inputs[1], node.inputs[2]
            self.out = node.outputs[0]

    @classmethod
    def new(cls, tree, blend, name):
        if NEW_MIX:
            node = tree.nodes.new("ShaderNodeMix")
            node.data_type = 'RGBA'
        else:
            node = tree.nodes.new("CompositorNodeMixRGB")
        node.blend_type = blend
        node.name = node.label = name
        return cls(node)

    def set_fac(self, value):
        value = max(0.0, min(1.0, float(value)))
        if abs(self.fac.default_value - value) > 1e-6:
            self.fac.default_value = value


def math(tree, operation, name, *values):
    """A math node; unlinked inputs get the given values."""
    node = tree.nodes.new("ShaderNodeMath" if NEW_MIX else "CompositorNodeMath")
    node.operation = operation
    node.name = node.label = name
    for socket, value in zip(node.inputs, values):
        if value is not None:
            socket.default_value = value
    return node


def new_group(name):
    tree = bpy.data.node_groups.new(name, 'CompositorNodeTree')
    tree.interface.new_socket("Image", in_out='INPUT', socket_type='NodeSocketColor')
    tree.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    return tree


def scene_tree(scene, create=True):
    """The scene's compositor node tree (made if missing and create is True)."""
    if SCENE_GROUP:
        tree = scene.compositing_node_group
        if tree is None and create:
            tree = bpy.data.node_groups.new(f"{scene.name} Compositor", 'CompositorNodeTree')
            tree.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
            rl = tree.nodes.new("CompositorNodeRLayers")
            rl.location = (-300, 0)
            out = tree.nodes.new("NodeGroupOutput")
            out.location = (300, 0)
            tree.links.new(rl.outputs["Image"], out.inputs[0])
            scene.compositing_node_group = tree
        return tree
    if create and not scene.use_nodes:
        scene.use_nodes = True
    return scene.node_tree if scene.use_nodes else None        # switched off: Blender does not use the nodes


def output_node(tree):
    """The node that makes the final picture."""
    kind = 'GROUP_OUTPUT' if SCENE_GROUP else 'COMPOSITE'
    nodes = [n for n in tree.nodes if n.type == kind]
    if SCENE_GROUP:
        nodes = [n for n in nodes if n.is_active_output] or nodes
    return nodes[0] if nodes else None


def new_output(tree):
    """Add the node that makes the final picture."""
    if not SCENE_GROUP:
        return tree.nodes.new("CompositorNodeComposite")
    if not any(i.item_type == 'SOCKET' and i.in_out == 'OUTPUT' for i in tree.interface.items_tree):
        tree.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    return tree.nodes.new("NodeGroupOutput")


def render_layers(tree):
    return next((n for n in tree.nodes if n.type == 'R_LAYERS'), None)


def new_curves(owner, name):
    """A fresh action on a generated object or camera, with a slot where supported."""
    ad = owner.animation_data_create()
    if ad.action:
        raise ValueError("This camera already has animation")
    action = bpy.data.actions.new(name)
    ad.action = action
    if not hasattr(action, "slots"):
        return action.fcurves
    slot = action.slots.new(owner.id_type, owner.name)
    ad.action_slot = slot
    layer = action.layers.new("Motion")
    strip = layer.strips.new(type='KEYFRAME')
    return strip.channelbag(slot, ensure=True).fcurves


def action_curves(ad):
    """Curves bound to this AnimData or NLA strip, never another action slot."""
    if ad is None or ad.action is None:
        return
    action = ad.action
    if not hasattr(action, "slots"):
        yield from action.fcurves
        return
    slot = ad.action_slot
    if slot is None:
        return
    for layer in action.layers:
        for strip in layer.strips:
            if strip.type == 'KEYFRAME':
                bag = strip.channelbag(slot, ensure=False)
                if bag is not None:
                    yield from bag.fcurves


def animated_paths(ad):
    """The settings that keys, drivers or NLA strips change."""
    paths = set()

    def add(strips):
        for strip in strips:
            if strip.type == 'META':
                add(strip.strips)
            else:
                paths.update(fc.data_path for fc in action_curves(strip))
    if ad is not None:
        paths.update(fc.data_path for fc in (*action_curves(ad), *ad.drivers))
        for track in ad.nla_tracks:
            add(track.strips)
    return paths


def key_time(scene, frame=None):
    """Where a key belongs for a scene frame. Differs only when the frame rate keeps the old speed."""
    r = scene.render
    return (scene.frame_current if frame is None else frame) * r.frame_map_old / r.frame_map_new


def editable(block):
    return getattr(block, "is_editable", block.library is None or block.override_library is not None)


def mix_after(constraint):
    """Apply a camera-space transform after the main shot."""
    modes = constraint.bl_rna.properties["mix_mode"].enum_items
    for mode in ('AFTER_FULL', 'AFTER'):
        if mode in modes:
            constraint.mix_mode = mode
            return
    raise ValueError("This Blender build cannot layer camera shake")


def remove_curve(owner, path):
    """Take one animation channel off an object, and its action too when nothing is left in it."""
    ad = owner.animation_data
    if ad is None or ad.action is None:
        return
    action = ad.action
    groups = [action.fcurves] if not hasattr(action, "slots") else [
        bag.fcurves for layer in action.layers for strip in layer.strips if strip.type == 'KEYFRAME'
        for bag in [strip.channelbag(ad.action_slot, ensure=False)] if bag is not None]
    for curves in groups:
        for fc in [f for f in curves if f.data_path == path]:
            curves.remove(fc)
    if not any(len(curves) for curves in groups):
        ad.action = None
        if not action.users:
            bpy.data.actions.remove(action)
        if not ad.drivers and not ad.nla_tracks:
            owner.animation_data_clear()


def copy_helper(obj):
    """The same empty once more, with its own keys."""
    new = obj.copy()
    for collection in obj.users_collection:
        collection.objects.link(new)
    ad = new.animation_data
    if ad and ad.action:
        slot = getattr(ad, "action_slot", None)
        name = slot.identifier if slot else None
        ad.action = ad.action.copy()
        if name and ad.action_slot is None:
            ad.action_slot = next(s for s in ad.action.slots if s.identifier == name)
    return new


def still_format(scene, kind='PNG'):
    """Set a picture format (5.x keeps pictures and movies apart)."""
    settings = scene.render.image_settings
    if hasattr(settings, "media_type") and settings.media_type != 'IMAGE':
        settings.media_type = 'IMAGE'
    settings.file_format = kind


def is_movie(scene):
    settings = scene.render.image_settings
    return getattr(settings, "media_type", 'IMAGE') == 'VIDEO' or settings.file_format == 'FFMPEG'
