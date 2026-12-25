"""Lens character: one node group in the scene's compositor.

The group sits just before the compositor's output. Its numbers come from the active camera, so
each camera keeps its own look and the picture follows camera switches (markers included).
"""

import bpy

from . import compat, exposure
from .compat import Mix, setv, set_mute

# The layout of the group. Blender 4 and 5 need other nodes, so a group from the other one is built again.
# 2: the blurs follow the size of the picture by themselves, so the 3D view looks like the render.
VERSION = 2 if compat.SCENE_GROUP else 1
NODE = "Lens Gen"           # name of the group node in the scene's compositor
GROUP_PREFIX = "Lens Gen Finish"
GRAIN_TEXTURE = "Lens Gen Grain"

WARM = (1.0, 0.7, 0.42, 1.0)
COOL = (0.42, 0.66, 1.0, 1.0)
HALATION = (1.0, 0.32, 0.12, 1.0)

SOFT_BLUR = 1.2         # % of the frame width
VIGNETTE_BLUR = 18.0
VIGNETTE_SIZE = 1.1      # of the frame width; the height follows the frame's shape

ZERO = {'distortion': 0.0, 'ca': 0.0, 'vignette': 0.0, 'bloom': 0.0, 'halation': 0.0, 'streaks': 0.0,
        'softness': 0.0, 'warmth': 0.0, 'grain': 0.0, 'streak_color': (0.35, 0.6, 1.0)}


# ---------------------------------------------------------------- building the group

def _glare(tree, name, kind, threshold, size, **extra):
    g = tree.nodes.new("CompositorNodeGlare")
    g.name = g.label = name
    setv(g, "Type", "glare_type", kind)
    setv(g, "Quality", "quality", 'MEDIUM')
    setv(g, "Threshold", "threshold", threshold)
    if compat.NEW_MIX or _has_socket(g, "Size"):
        setv(g, "Size", None, size)
    else:
        g.size = max(1, min(9, round(6 + 3 * size)))
    if not _has_socket(g, "Strength") and hasattr(g, "mix"):
        g.mix = 1.0                       # 4.x: glare only, we add it ourselves
    if kind == 'STREAKS':
        setv(g, "Streaks", "streaks", extra.get("streaks", 2))
        setv(g, "Streaks Angle", "angle_offset", 0.0)
        setv(g, "Fade", "fade", extra.get("fade", 0.96))
        setv(g, "Iterations", "iterations", 5)
    return g


def _has_socket(node, name):
    return any(s.name == name for s in node.inputs)


def glare_out(g):
    return g.outputs["Glare"] if "Glare" in g.outputs else g.outputs["Image"]


def _blur(tree, name, image, percent):
    """A soft blur of image. Its size is a part of the picture's width."""
    b = tree.nodes.new("CompositorNodeBlur")
    b.name = b.label = name
    tree.links.new(image, b.inputs["Image"])
    if hasattr(b, "filter_type"):
        b.filter_type = 'FAST_GAUSS'
        b.use_relative = True
        b.aspect_correction = 'NONE'
        return b
    setv(b, "Type", None, 'FAST_GAUSS')
    if hasattr(bpy.types, "CompositorNodeRelativeToPixel"):
        size = tree.nodes.new("CompositorNodeRelativeToPixel")
        size.name = size.label = name + " Size"
        size.data_type, size.reference_dimension = 'VECTOR', 'X'
        next(s for s in size.inputs if s.name == "Value" and s.enabled).default_value = (percent / 100, percent / 100)
        tree.links.new(image, size.inputs["Image"])
        tree.links.new(next(s for s in size.outputs if s.enabled), b.inputs["Size"])
    return b


def _grain(tree, image):
    """Random values per pixel and frame: (socket, scale, mean). image gives the frame size."""
    if "CompositorNodeImageCoordinates" in dir(bpy.types):
        coords = tree.nodes.new("CompositorNodeImageCoordinates")
        tree.links.new(image, coords.inputs[0])
        noise = tree.nodes.new("ShaderNodeTexWhiteNoise")
        noise.noise_dimensions = '4D'
        time = tree.nodes.new("CompositorNodeSceneTime")
        pixel = coords.outputs.get("Pixel") or coords.outputs[-1]
        tree.links.new(pixel, noise.inputs["Vector"])
        tree.links.new(time.outputs["Frame"], noise.inputs["W"])
        for n in (coords, noise, time):
            n.name = n.label = "LG Grain " + n.bl_idname[-8:]
        return noise.outputs["Value"], 1.0, 0.5        # uniform 0..1
    tex = bpy.data.textures.get(GRAIN_TEXTURE)
    if tex is None:
        tex = bpy.data.textures.new(GRAIN_TEXTURE, 'NOISE')
    node = tree.nodes.new("CompositorNodeTexture")
    node.name = node.label = "LG Grain Noise"
    node.texture = tex
    # Blender 4.x noise texture: mean 0.125, spread 0.206 (measured); scaled to match the 5.x grain
    return node.outputs["Value"], 1.4, 0.125


def build(tree):
    """(Re)fill a group with the lens chain."""
    tree.nodes.clear()
    link = tree.links.new
    gi = tree.nodes.new("NodeGroupInput")
    go = tree.nodes.new("NodeGroupOutput")

    lens = tree.nodes.new("CompositorNodeLensdist")
    lens.name = lens.label = "LG Lens"
    setv(lens, "Fit", "use_fit", True)
    setv(lens, "Jitter", "use_jitter", False)
    link(gi.outputs[0], lens.inputs["Image"])
    src = lens.outputs[0]

    blur = _blur(tree, "LG Soft Blur", src, SOFT_BLUR)
    soft = Mix.new(tree, 'LIGHTEN', "LG Soft")
    link(src, soft.a); link(blur.outputs[0], soft.b)
    base = soft.out

    chain = base
    for key, kind, threshold, size, tint in (("Bloom", 'BLOOM', 0.8, 0.75, None),
                                             ("Halation", 'FOG_GLOW', 0.55, 0.6, HALATION),
                                             ("Streaks", 'STREAKS', 0.9, 0.5, (1, 1, 1, 1))):
        g = _glare(tree, f"LG {key} Glare", kind, threshold, size)
        link(base, g.inputs["Image"])
        glow = glare_out(g)
        if tint is not None:
            t = Mix.new(tree, 'MULTIPLY', f"LG {key} Tint")
            t.set_fac(1.0)
            t.b.default_value = tint
            link(glow, t.a)
            glow = t.out
        add = Mix.new(tree, 'ADD', f"LG {key}")
        link(chain, add.a); link(glow, add.b)
        chain = add.out

    warm = Mix.new(tree, 'MULTIPLY', "LG Warmth")
    link(chain, warm.a)
    chain = warm.out

    mask = tree.nodes.new("CompositorNodeEllipseMask")
    mask.name = mask.label = "LG Vignette Mask"
    if hasattr(mask, "mask_width"):
        mask.x = mask.y = 0.5
        mask.mask_width = mask.mask_height = VIGNETTE_SIZE
    else:
        setv(mask, "Position", None, (0.5, 0.5))
        setv(mask, "Size", None, (VIGNETTE_SIZE, VIGNETTE_SIZE))
    mask.inputs["Value"].default_value = 1.0
    # a frame-sized black input, so the mask is a picture and not one value
    zero = compat.math(tree, 'MULTIPLY', "LG Vignette Zero", None, 0.0)
    link(gi.outputs[0], zero.inputs[0])
    link(zero.outputs[0], mask.inputs["Mask"])
    setv(mask, "Operation", "mask_type", 'ADD')
    vblur = _blur(tree, "LG Vignette Blur", mask.outputs[0], VIGNETTE_BLUR)
    vig = Mix.new(tree, 'MULTIPLY', "LG Vignette")
    link(chain, vig.a); link(vblur.outputs[0], vig.b)
    chain = vig.out

    # grain multiplies the picture by 0.5..1.5, so dark and bright parts keep their brightness
    noise, scale, mean = _grain(tree, gi.outputs[0])
    spread = compat.math(tree, 'MULTIPLY_ADD', "LG Grain Spread", None, scale, 1.0 - scale * mean)
    link(noise, spread.inputs[0])
    grain = Mix.new(tree, 'MULTIPLY', "LG Grain")
    link(chain, grain.a); link(spread.outputs[0], grain.b)
    chain = grain.out
    link(chain, go.inputs[0])

    # tidy layout, left to right in build order
    x = -200
    for n in tree.nodes:
        if n is go:
            continue
        n.location = (x, 0 if n.type != 'GROUP_INPUT' else 0)
        x += 220
    go.location = (x, 0)
    tree["lens_gen_version"] = VERSION
    return tree


def group_for(scene):
    node = find_node(scene)
    return node.node_tree if node else None


# ---------------------------------------------------------------- scene compositor

def find_node(scene):
    tree = compat.scene_tree(scene, create=False)
    if tree is None:
        return None
    node = tree.nodes.get(NODE)
    return node if node and node.type == 'GROUP' else None


def is_installed(scene):
    return find_node(scene) is not None


def install(scene):
    """Put the lens group just before the compositor output. Returns the group node."""
    if not is_installed(scene):
        scene.render.use_compositing = True
    tree = compat.scene_tree(scene, create=True)
    node = find_node(scene)                # in 4.2 it may have waited in nodes that were switched off
    if node:
        if node.node_tree is None:
            node.node_tree = compat.new_group(f"{GROUP_PREFIX} {scene.name}")
        sync(scene, force=True)            # fills it when it is empty or old
        return node
    out = compat.output_node(tree)
    rl = compat.render_layers(tree)
    if rl is None:
        rl = tree.nodes.new("CompositorNodeRLayers")
        rl.location = (-500, 0)
    if out is None:
        out = compat.new_output(tree)
        out.location = (400, 0)
    target = out.inputs[0]
    source = target.links[0].from_socket if target.links else rl.outputs["Image"]

    node = tree.nodes.new("CompositorNodeGroup")
    node.name = NODE
    node.label = "Camera Gen"
    node.node_tree = build(compat.new_group(f"{GROUP_PREFIX} {scene.name}"))
    node.location = (out.location.x - 60, out.location.y + 200)
    out.location.x += 220
    tree.links.new(source, node.inputs[0])
    tree.links.new(node.outputs[0], target)
    sync(scene, force=True)
    return node


def uninstall(scene):
    node = find_node(scene)
    if node is None:
        return False
    tree = compat.scene_tree(scene, create=False)
    source = node.inputs[0].links[0].from_socket if node.inputs[0].links else None
    targets = [l.to_socket for l in node.outputs[0].links]
    group = node.node_tree
    tree.nodes.remove(node)
    if source is not None:
        for t in targets:
            tree.links.new(source, t)
    if group and group.users == 0:
        bpy.data.node_groups.remove(group)
    return True


# ---------------------------------------------------------------- values

def values_for(camera_object, scene=None, graph=None, data=None):
    """The character values of a camera object, or neutral ones."""
    data = data or getattr(camera_object, "data", None)
    if graph and data is not None:
        data = data.evaluated_get(graph)
    s = getattr(data, "lens_gen", None) if data is not None and camera_object.type == 'CAMERA' else None
    if s is None:
        return dict(ZERO)
    values = {k: (tuple(getattr(s, k)) if k == 'streak_color' else getattr(s, k)) for k in ZERO}
    if not s.use_character:
        values = dict(ZERO)
    values['grain'] = min(1.0, values['grain'] + exposure.grain(data, exposure.solve(scene, data)[0] if scene else None))
    return values


def _pixels(scene, percent):
    r = scene.render
    return max(1, round(r.resolution_x * r.resolution_percentage / 100 * percent / 100))


def _blur_size(scene, node, percent):
    if hasattr(node, "factor_x"):
        if not node.use_relative:
            node.use_relative = True
        if abs(node.factor_x - percent) > 1e-4:
            node.factor_x = node.factor_y = percent
    elif not node.inputs["Size"].is_linked:
        px = _pixels(scene, percent)
        setv(node, "Size", None, (px, px))


def _res_key(scene):
    r = scene.render
    return f"{r.resolution_x}x{r.resolution_y}@{r.resolution_percentage}"


def sync(scene, force=False, graph=None):
    """Copy the active camera's values into the scene's lens group."""
    node = find_node(scene)
    if node is None or node.node_tree is None:
        return False
    if node.node_tree.get("lens_gen_version") != VERSION and compat.editable(node.node_tree):
        build(node.node_tree)
        force = True
    cam = scene.camera
    key = cam.name if cam else ""
    if not force and scene.get("_lens_gen_cam") == key and scene.get("_lens_gen_res") == _res_key(scene):
        return False
    if scene.get("_lens_gen_cam") != key:
        scene["_lens_gen_cam"] = key
    if scene.get("_lens_gen_res") != _res_key(scene):
        scene["_lens_gen_res"] = _res_key(scene)
    apply_values(scene, node.node_tree, values_for(cam, scene, graph) if cam else dict(ZERO))
    return True


def prepare(scene, camera, data):
    """Set the values of a frame that is about to render."""
    node = find_node(scene)
    if node and node.node_tree:
        apply_values(scene, node.node_tree, values_for(camera, scene, data=data) if camera else dict(ZERO))


def _same(a, b):
    return all(abs(x - y) < 1e-5 for x, y in zip(a, b))


def apply_values(scene, tree, v):
    n = tree.nodes
    if n.get("LG Lens") is None:
        build(tree)
        n = tree.nodes
    lens = n["LG Lens"]
    setv(lens, "Distortion", "distortion", -0.3 * v['distortion'])
    setv(lens, "Dispersion", "dispersion", 0.06 * v['ca'])
    set_mute(lens, not (v['distortion'] or v['ca']))

    _blur_size(scene, n["LG Soft Blur"], SOFT_BLUR)
    set_mute(n["LG Soft Blur"], not v['softness'])
    Mix(n["LG Soft"]).set_fac(0.7 * v['softness'])

    for key, amount, scale in (("Bloom", v['bloom'], 0.8), ("Halation", v['halation'], 1.0), ("Streaks", v['streaks'], 0.7)):
        set_mute(n[f"LG {key} Glare"], not amount)
        Mix(n[f"LG {key}"]).set_fac(scale * amount)
    tint = Mix(n["LG Streaks Tint"])
    color = tuple(v['streak_color'][:3]) + (1.0,)
    if not _same(tint.b.default_value, color):
        tint.b.default_value = color

    w = v['warmth']
    warm = Mix(n["LG Warmth"])
    warm.set_fac(0.6 * abs(w))
    color = WARM if w >= 0 else COOL
    if not _same(warm.b.default_value, color):
        warm.b.default_value = color

    r = scene.render
    aspect = (r.resolution_y * r.pixel_aspect_y) / max(1, r.resolution_x * r.pixel_aspect_x)
    mask = n["LG Vignette Mask"]
    if hasattr(mask, "mask_width"):
        if abs(mask.mask_height - VIGNETTE_SIZE * aspect) > 1e-5:
            mask.mask_width, mask.mask_height = VIGNETTE_SIZE, VIGNETTE_SIZE * aspect
    else:
        setv(mask, "Size", None, (VIGNETTE_SIZE, VIGNETTE_SIZE * aspect))
    _blur_size(scene, n["LG Vignette Blur"], VIGNETTE_BLUR)
    set_mute(n["LG Vignette Blur"], not v['vignette'])
    Mix(n["LG Vignette"]).set_fac(v['vignette'])

    Mix(n["LG Grain"]).set_fac(0.6 * v['grain'])
