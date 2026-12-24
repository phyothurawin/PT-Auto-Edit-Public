"""Per-clip Details switches. The renderer receives a view of the saved edits."""
from copy import copy

FEATURES = {"captions", "motions", "look", "music", "title", "broll", "aicard", "cover"}
SHORTS_ONLY = {"title", "broll", "cover"}


def validate(project, name, request):
    feature = request.get("feature")
    if name not in project["resolved"]:
        raise ValueError("Select a video.")
    if feature not in FEATURES or type(request.get("enabled")) is not bool:
        raise ValueError("Choose a Details switch and an on/off value.")
    if feature in SHORTS_ONLY and project["mode"] != "vertical":
        raise ValueError("This switch is available for Shorts.")


def set_enabled(row, feature, on):
    if feature == "captions":
        row.setdefault("caption", {})["enabled"] = on
    elif feature == "cover":
        row.setdefault("cover", {})["enabled"] = on
        row["cover_switch_set"] = True
    elif feature == "music":
        row["music_off"] = not on
    elif feature == "title":
        row["card"] = on
    elif feature == "broll":
        row["broll_enabled"] = on
    else:
        row.setdefault("detail_switches", {})[feature] = on
    track = {"title": "title", "aicard": "graphic"}.get(feature)
    if on and track in row.get("hidden_tracks", []):
        row["hidden_tracks"] = [t for t in row["hidden_tracks"] if t != track]


def render_project(project, names):
    """Mute only the relevant render inputs. Keep the editor's layers and files intact."""
    changes = {}
    for name in names:
        row = project["decisions"].get(name, {})
        flags = row.get("detail_switches", {})
        if not any(value is False for value in flags.values()):
            continue
        effective = row.copy()
        if flags.get("look") is False:
            effective.update(grade={}, lut={}, layer_grades={}, shared_fx=[])
            effective["source_views"] = [{**v, "grade": {}} for v in row.get("source_views", [])]
        if flags.get("motions") is False:
            effective["motions"] = []
        if flags.get("aicard") is False:
            effective["footage"] = [r for r in row.get("footage", []) if not r.get("aiCard")]
        effective.pop("detail_switches")
        changes[name] = effective
    if not changes:
        return project
    result = copy(project)
    result["decisions"] = {**project["decisions"], **changes}
    return result
