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
SAVED = lenses.KEYS + ('id', 'name', 'manual')


def user_dir():
    return bpy.utils.user_resource('CONFIG', path=USER_PATH, create=True)


def user_file():
    return os.path.join(user_dir(), "presets.json")


def load_user():
    global _user, _setups
    try:
        with open(user_file(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    looks = []
    for raw in data.get("looks", []):
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        look = {'family': MINE, 'desc': "Your saved lens"}
        look.update(lenses.OPTICS)
        look.update(lenses.CHARACTER)
        look.update({k: raw[k] for k in SAVED if k in raw})
        if isinstance(look['streak_color'], list):
            look['streak_color'] = tuple(look['streak_color'])
        looks.append(look)
    _user = looks
    _setups = {str(k): v for k, v in data.get("setups", {}).items() if isinstance(v, dict)}
    return _user


def _write_user():
    data = {"format": 1, "looks": [{k: (list(v) if isinstance(v, tuple) else v) for k, v in look.items()
                                    if k in SAVED} for look in _user], "setups": _setups}
    path = user_file()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def setups():
    return _setups


def save_setup(name, values):
    _setups[name] = values
    _write_user()


def delete_setup(name):
    if _setups.pop(name, None) is None:
        return False
    _write_user()
    return True


def user_looks():
    return _user


def save_user(name, values):
    name = name.strip() or "My Lens"
    base = "user_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "lens")
    existing = next((l for l in _user if l['name'] == name), None)
    look_id = existing['id'] if existing else base
    n = 2
    while not existing and look_id in {l['id'] for l in _user}:
        look_id = f"{base}_{n}"
        n += 1
    look = {'id': look_id, 'name': name, 'family': MINE, 'desc': "Your saved lens"}
    look.update(values)
    if existing:
        _user[_user.index(existing)] = look
    else:
        _user.append(look)
    _write_user()
    return look


def delete_user(look_id):
    before = len(_user)
    _user[:] = [l for l in _user if l['id'] != look_id]
    if len(_user) != before:
        _write_user()
        return True
    return False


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
