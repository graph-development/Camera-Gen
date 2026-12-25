"""Built-in looks, your own saved looks, and their thumbnails.

Saved looks live in Blender's config folder (graph_team/lens_gen/presets.json): it survives
updates and uninstalls, and Blender copies it to new versions.
"""

import json
import os
import re

import bpy
import bpy.utils.previews

from . import lenses

ASSETS = os.path.join(os.path.dirname(__file__), "assets")
THUMBS = os.path.join(ASSETS, "thumbs")
USER_PATH = "graph_team/lens_gen"
MINE = 'MINE'

_previews = None
_user = []          # saved looks, same shape as lenses.LOOKS
_setups = {}        # saved render setups: name -> values
problem = [""]      # what the panel says when the file could not be read
SAVED = lenses.KEYS + ('id', 'name', 'manual', 'sensor_size', 'sensor_fit')


def user_dir():
    return bpy.utils.user_resource('CONFIG', path=USER_PATH, create=True)


def user_file():
    return os.path.join(user_dir(), "presets.json")


def _read():
    """What is in the file now, or None when there is no file. Raises ValueError when it is damaged."""
    try:
        with open(user_file(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    if not isinstance(data, dict):
        raise ValueError("this is not a file with saved lenses")
    return data


def _list(data):
    if not isinstance(data.get("looks"), list):
        data["looks"] = []
    return data["looks"]


def _dict(data):
    if not isinstance(data.get("setups"), dict):
        data["setups"] = {}
    return data["setups"]


def _is_look(raw):
    return isinstance(raw, dict) and isinstance(raw.get("id"), str) and raw["id"] != ""


def _fits(value, default):
    """Whether a value from the file has the right kind, also after somebody edited it by hand."""
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float))
    if isinstance(default, tuple):
        return isinstance(value, (list, tuple)) and len(value) == len(default) and all(_fits(v, 0) for v in value)
    return isinstance(value, type(default))


def _use(data):
    """Take over what the file holds."""
    looks, neutral = [], {**lenses.OPTICS, **lenses.CHARACTER, 'name': "My Lens", 'id': "", 'manual': {},
                          'sensor_size': (0, 0), 'sensor_fit': ""}
    for raw in _list(data):
        if not _is_look(raw):
            continue
        look = {'family': MINE, 'desc': "Your saved lens", 'name': "My Lens", **lenses.OPTICS, **lenses.CHARACTER}
        look.update({k: raw[k] for k in SAVED if k in raw and _fits(raw[k], neutral[k])})
        look['streak_color'] = tuple(look['streak_color'])
        looks.append(look)
    _user[:] = looks
    _setups.clear()
    _setups.update({str(k): v for k, v in _dict(data).items() if isinstance(v, dict)})


def load_user():
    try:
        data, problem[0] = _read() or {}, ""
    except (OSError, ValueError) as exc:
        data, problem[0] = {}, "Your saved lenses and setups cannot be read"
        print(f"Camera Gen: {problem[0]}: {user_file()} ({exc})")
    _use(data)
    return _user


def _put_aside(path):
    """Keep a damaged file under another name."""
    base, n = os.path.splitext(path)[0] + "_damaged", 1
    while os.path.exists(f"{base}_{n}.json"):
        n += 1
    os.replace(path, f"{base}_{n}.json")
    problem[0] = f"The damaged file with your older lenses is kept as {os.path.basename(base)}_{n}.json"


def _change(edit):
    """Change one thing in the file as it is now: another open Blender may have saved something since we read it."""
    path = user_file()
    try:
        data = _read()
    except ValueError:
        _put_aside(path)
        data = None
    if data is None:                       # then what we still know is all there is
        data = {"format": 1, "looks": [{k: v for k, v in look.items() if k in SAVED} for look in _user],
                "setups": dict(_setups)}
    result = edit(data)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    _use(data)
    return result


def free_name(name, taken):
    """My Lens, My Lens 2, My Lens 3 and so on."""
    base, n = name, 2
    while name in taken:
        name, n = f"{base} {n}", n + 1
    return name


def setups():
    return _setups


def save_setup(name, values):
    _change(lambda data: _dict(data).update({name: values}))


def delete_setup(name):
    return _change(lambda data: _dict(data).pop(name, None)) is not None


def user_looks():
    return _user


def save_user(name, values):
    """Save a look. One with the same name is replaced."""
    name = name.strip() or "My Lens"
    base = "user_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "lens")

    def edit(data):
        looks = _list(data)
        look = {k: v for k, v in values.items() if k in SAVED}
        for n, old in enumerate(looks):
            if _is_look(old) and old.get('name') == name:
                looks[n] = {**look, 'id': old['id'], 'name': name}
                return old['id']
        look_id, n, taken = base, 2, {old['id'] for old in looks if _is_look(old)}
        while look_id in taken:
            look_id, n = f"{base}_{n}", n + 1
        looks.append({**look, 'id': look_id, 'name': name})
        return look_id
    look_id = _change(edit)
    return next(l for l in _user if l['id'] == look_id)


def delete_user(look_id):
    def edit(data):
        looks = _list(data)
        keep = [l for l in looks if not isinstance(l, dict) or l.get('id') != look_id]
        gone, looks[:] = len(looks) - len(keep), keep
        return gone > 0
    return _change(edit)


def get(look_id):
    return lenses.BY_ID.get(look_id) or next((l for l in _user if l['id'] == look_id), None)


def all_looks():
    return list(lenses.LOOKS) + list(_user)


def filtered(family, search=""):
    search = search.strip().lower()
    if search:
        return [l for l in all_looks() if search in l['name'].lower() or search in l['desc'].lower()]
    if family == 'ALL':
        return all_looks()
    return [l for l in all_looks() if l['family'] == family]


def thumb_path(look):
    return os.path.join(THUMBS, look['id'] + ".png")


def icon(look):
    """Preview icon id of a look (built-ins only; saved looks use a camera icon)."""
    global _previews
    if _previews is None:
        return 0
    key = look['id']
    if key not in _previews:
        path = thumb_path(look)
        if not os.path.isfile(path):
            return 0
        _previews.load(key, path, 'IMAGE')
    return _previews[key].icon_id


def register():
    global _previews
    _previews = bpy.utils.previews.new()
    load_user()


def unregister():
    global _previews
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
