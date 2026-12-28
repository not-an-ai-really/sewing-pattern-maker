#!/usr/bin/env python3
"""
design.py — a person's own design of a garment: which details it has, and hand edits to the
outlines. Both live in the person's file next to the measurements:

    "design": {
      "vest": {
        "options": {"collar": "none", "closure": "buttons", "buttons": 6, "chest_pocket": false},
        "edits":   [{"piece": "FRONT", "at": [312.0, 690.0], "d": [0.0, 25.0], "r": 120.0}]
      }
    }

versions   a garment can have several saved designs, one of them selected (the one built):
             "vest": {"current": "zip, no collar", "versions": {"zip, no collar": {...},
                                                                "buttons": {...}}}
           A single design saved before there were versions (the form above) reads as one
           version called "my design" and is written back in that form. Each version is
           built into its own folder (folder(): vest/zip, no collar) and named in the stamp.
OPTIONS    what can be switched per garment: collar style, zip or buttons and how many,
           each pocket and its flaps, sleeve length, belt loops, storm flap, drawstring ...
           Every garment has some (the three fitting muslins have none). The builders in
           garments.py / coats.py / womens.py read them with design.opts(m, key): pieces,
           placement marks, notions, seam checks and sewing steps all follow
           (drafting.Garment.feature takes an optional detail out again cleanly).
edits      "handles" on a piece's seam line: the point `at` (piece mm, on the outline as
           drafted) is moved by `d`, and the outline within `r` mm along the seam follows
           smoothly (cosine falloff), so a pulled point makes a fair curve, not a spike.
           Points on a PLACE ON FOLD edge only slide along the fold, so the fold stays
           straight. The seam allowance, notches and edge names ride along.
link       (default on; "link": false turns it off) everything that has to follow a moved
           edge follows:
           * the edge it is SEWN TO one to one moves the same way on its own piece: front
             side seam -> back side seam, shoulder -> shoulder, inseam -> inseam ...
             (seam_pairs / linked_edits);
           * the same edge in another layer (facing, lining) gets the identical move
             (layer_pairs / _sync_layers);
           * a piece sewn ON to several edges is re-drafted to the new seam length: the
             sleeve cap into the armhole (made taller or flatter, as it is drafted), a
             collar / collar stand / neckband / hood onto the neckline and a waistband onto
             the waist (stretched along the seam), and whatever is sewn to those in turn
             (the collar on its stand) (attached_seams / refit_attached).
           * a facing follows its shell wherever it is drawn on the shell's outline, and a
             lining follows the piece it sits behind also where its seams are not on the
             shell's line (the centre back moved out for the pleat, a longer neck, a hem
             that covers part of the shell's): _sync_facings, _sync_linings. A lining cut on
             the fold cannot follow the shell across its fold; its pleat takes that up and a
             note says so.
           Not followed, and reported instead: two-piece sleeves.
move       (IMPROVEMENTS.md, 31) what a pull on a seam does, saved with each edit made since
           2026-12-25: "fit" takes the garment in or lets it out (both sides of the seam move out
           or in); "line" moves the seam across the garment, one piece giving what the other takes,
           so the garment's size stays. These edits follow the 3D seam graph (seam_links): every seam,
           stretch by stretch, also where a step lists more than two edges (the trousers' side
           seam, a yoke). An edit without "move" was saved before and is linked as it was then.
marks      what is drawn INSIDE a piece moves too (marks()):
           * a placement (pocket placement, pocket mouth, slit: lines that touch, with the
             words inside or right beside them) or a piece's row of buttons and buttonholes
             can be moved by hand: {"piece": "FRONT", "mark": "CHEST POCKET", "d": [20, 0]}.
             A row of buttons moves along itself; {"end": "first" | "last"} moves only the
             top or bottom one and respaces the row between them.
           * a mark not moved by hand follows the outline: it shifts with the nearest point
             of the stitching line, by less the further it is from it (none beyond
             FOLLOW_R), so a pocket near a pulled side seam keeps its distance. Fold, hem
             and centre lines, darts, words, the grain arrow and the piece name follow
             point by point (the grain arrow keeps its direction).
           * a placement that ends up closer than MARK_CLEAR to the stitching line (or a
             button off the piece) gets a note.

apply_edits() also compares every edited edge with its drafted length and says which
other edges it is sewn to, so a changed side seam is not forgotten on the other piece.
designer.py is the window that edits all this with the mouse.
"""
import copy
import math
import os
import re

import numpy as np

# (key, label, kind, default, extra)   kind: choice -> extra = [(value, label)],
#                                            int -> extra = (lo, hi), bool -> extra = None
# a 5th item of extra "when" dicts is kept simple: WHEN[garment][key] = (other key, value)

# Shared parts (IMPROVEMENTS.md, 24): each kind is drafted once and a garment says which kinds
# it takes; its option lists exactly those, first the one it is drafted with by default.
#   sleeve  garments.sleeve_with_end (the cuff and the band too)
#   collar  stand: garments.stand_collar; point: garments.point_collar (vest, jacket) and
#           coats.point_collar (coats, pajamas; within 0.5 mm of the first, kept apart so
#           printed patterns stay as they are); classic / band: the shirt's collar on a stand
#   neck    drafting.neck_shape, in the block: facings, bands, linings and steps follow it (crew / round: the garment's own)
#   leg     garments.leg_shape: how wide a trouser leg is at the knee and the hem (regular: as it has always been drafted)
#   skirt   womens.make_skirt, and the dress from the hips down
SLEEVE_KINDS = [("none", "No sleeves"), ("short", "Short sleeves"), ("three_quarter", "Three-quarter sleeves"), ("long", "Long sleeves")]
PARTS = {"sleeve": dict(SLEEVE_KINDS + [("long_cuff", "Long sleeves with buttoned cuffs"),
                                        ("long_band", "Long sleeves with a band"), ("puff", "Short puff sleeves"),
                                        ("bell", "Long bell sleeves"), ("bishop", "Full sleeves with a band")]),
         "collar": {"stand": "Stand-up collar", "point": "Point collar (folds over)",
                    "none": "No collar (faced neckline)", "classic": "Collar on a stand",
                    "band": "Band collar (stand only)", "flat": "Flat collar, round ends", "flat_point": "Flat collar, pointed ends"},
         "neck": {"crew": "Crew neck", "round": "Round neckline", "scoop": "Scoop neck", "v": "V-neck", "square": "Square neckline",
                  "boat": "Boat neck"},
         "leg": {"regular": "Regular leg", "slim": "Slim leg", "wide": "Wide leg", "flared": "Flared from the knee"},
         "skirt": {"a_line": "A-line", "straight": "Straight", "flared": "Flared", "gathered": "Gathered, full", "shift": "Straight (shift)",
                   "waist_gathered": "Waist seam, gathered skirt", "waist_flared": "Waist seam, flared skirt"}}
_WOVEN_SLEEVES = ["none", "short", "three_quarter", "long", "long_cuff", "long_band"]
_FULL_SLEEVES = ["puff", "bell", "bishop"]              # gathered or flared: for the thin cloth of a blouse or a dress
TAKES = {
    "tee": {"sleeve": ["none", "short", "three_quarter", "long", "long_band"],     # a knit band, stretched on
            "neck": ["crew", "scoop", "v"]},
    "blouse": {"sleeve": _WOVEN_SLEEVES + _FULL_SLEEVES, "neck": ["round", "scoop", "v", "square", "boat"], "collar": ["none", "flat", "flat_point"]},
    "dress": {"sleeve": _WOVEN_SLEEVES + _FULL_SLEEVES, "neck": ["round", "scoop", "v", "square", "boat"], "skirt": ["shift", "a_line", "waist_gathered", "waist_flared"],
              "collar": ["none", "flat", "flat_point"]},
    "skirt": {"skirt": ["a_line", "straight", "flared", "gathered"]},
    "pants": {"leg": ["regular", "slim", "wide", "flared"]},
    "jeans": {"leg": ["regular", "slim", "wide", "flared"]},
    "womens_pants": {"leg": ["regular", "slim", "wide"]},
    "pajamas": {"sleeve": _WOVEN_SLEEVES[1:]},
    "vest": {"collar": ["stand", "point", "none"]},
    "jacket": {"collar": ["point", "stand", "none"]},
    "summer_jacket": {"collar": ["point", "stand", "none"]},
    "shirt": {"collar": ["classic", "band"]},
    "womens_shirt": {"sleeve": ["long_cuff", "three_quarter", "short", "none", "puff", "bishop"], "collar": ["classic", "band"]},
    "sweatshirt": {"sleeve": ["long_band", "short"], "neck": ["crew", "v"]},      # rib bands (more_garments.py)
    "hoodie": {"sleeve": ["long_band", "short"]},
}


def takes(garment, part):
    """[(kind, label)] of a shared part that a garment takes (TAKES)."""
    return [(k, PARTS[part][k]) for k in TAKES.get(garment, {}).get(part, [])]


OPTIONS = {
    "vest": [
        ("collar", "Collar", "choice", "stand", takes("vest", "collar")),
        ("closure", "Front closure", "choice", "zip",
         [("zip", "Separating zip"), ("buttons", "Buttons")]),
        ("buttons", "Buttons", "int", 5, (3, 9)),
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("flaps", "Flaps on the lower pockets", "bool", True, None),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
    "jacket": [
        ("collar", "Collar", "choice", "point", takes("jacket", "collar")),
        ("closure", "Front closure", "choice", "buttons", [("buttons", "Buttons"), ("zip", "Separating zip")]),
        ("buttons", "Buttons", "int", 6, (4, 9)),
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("flaps", "Flaps on the lower pockets", "bool", False, None),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
}
# which lining (linings.py). "none" is how these garments are drafted; winter coat and sport coat always have one
LINED_BODY = [("none", "No lining"), ("body", "Lined")]
LINED_TOP = [("none", "No lining"), ("body", "Lined body"), ("full", "Lined body and sleeves")]
LINED_LEGS = [("none", "No lining"), ("knee", "Lined to below the knee"), ("full", "Lined to the hem")]
LINED_ALL = [("none", "No lining"), ("full", "Lined")]


def _lining(kinds, key="lining", label="Lining"):
    return (key, label, "choice", "none", kinds)


_TROUSERS = [
    ("back_pockets", "Back pockets", "bool", True, None),
    ("belt_loops", "Belt loops", "bool", True, None),
]
_FRONT = ("front", "Front", "choice", "flat", [("flat", "Flat front"), ("pleats", "Pleated front")])
_JEANS = list(_TROUSERS) + [("coin_pocket", "Coin pocket", "bool", True, None)]
_WORK_COAT = [
    ("chest_pockets", "Chest pockets", "bool", True, None),
    ("chest_flaps", "Flaps on the chest pockets", "bool", True, None),
    ("lower_pockets", "Lower patch pockets", "bool", True, None),
    ("closure", "Front closure", "choice", "zip", [("zip", "Separating zip"), ("buttons", "Snaps")]),
    ("buttons", "Snaps", "int", 7, (4, 10)),
    ("storm_flap", "Storm flap over the zip", "bool", True, None),
    _lining(LINED_TOP),
]
OPTIONS["vest"].append(_lining(LINED_BODY))
OPTIONS["jacket"].append(_lining(LINED_TOP))
OPTIONS.update({
    "tee": [
        ("neck", "Neckline", "choice", "crew", takes("tee", "neck")),
        ("sleeves", "Sleeves", "choice", "short", takes("tee", "sleeve")),
        ("chest_pocket", "Chest pocket", "bool", False, None),
        # how far the knit stretches: 100 mm pulled comfortably across the width becomes
        # 100 + this many mm (35 = 35%); below 20 a knit is too firm for a pull-on T-shirt
        ("stretch", "Knit stretch (%)", "int", 35, (20, 100)),
        _lining(LINED_TOP),
    ],
    "shirt": [
        ("collar", "Collar", "choice", "classic", takes("shirt", "collar")),
        ("sleeves", "Sleeves", "choice", "long",
         [("long", "Long sleeves with cuffs"), ("short", "Short sleeves")]),
        ("buttons", "Front buttons (0 = automatic)", "int", 0, (0, 12)),
        ("chest_pocket", "Chest pocket", "bool", True, None),
        _lining(LINED_TOP),
    ],
    "pants": [("leg", "Leg", "choice", "regular", takes("pants", "leg")), _FRONT] + list(_TROUSERS) + [_lining(LINED_LEGS)],
    "shorts": [_FRONT] + list(_TROUSERS) + [_lining(LINED_ALL)],
    "jeans": [("leg", "Leg", "choice", "regular", takes("jeans", "leg"))] + list(_JEANS) + [_lining(LINED_LEGS)],
    "sport_coat": [
        ("chest_pocket", "Chest welt pocket", "bool", True, None),
        ("flaps", "Flaps on the hip pockets", "bool", True, None),
    ],
    "winter_coat": [
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("flaps", "Flaps on the lower pockets", "bool", True, None),
        ("closure", "Front closure", "choice", "zip", [("zip", "Separating zip"), ("buttons", "Snaps")]),
        ("buttons", "Snaps", "int", 7, (4, 10)),
        ("storm_flap", "Storm flap over the zip", "bool", True, None),
    ],
    "summer_jacket": [
        ("collar", "Collar", "choice", "point", takes("summer_jacket", "collar")),
        ("closure", "Front closure", "choice", "zip", [("zip", "Separating zip"), ("buttons", "Snaps")]),
        ("buttons", "Snaps", "int", 6, (4, 9)),
        ("pockets", "Welt pockets", "bool", True, None),
        _lining(LINED_TOP),
    ],
    "work_coat": list(_WORK_COAT),
    "work_coat_hood": list(_WORK_COAT),
    "pajamas": [
        ("sleeves", "Sleeves", "choice", "long", takes("pajamas", "sleeve")),
        ("buttons", "Buttons", "int", 5, (4, 7)),
        ("chest_pocket", "Chest pocket", "bool", True, None),
        _lining(LINED_TOP, label="Lining of the top"),
        _lining(LINED_LEGS, "pants_lining", "Lining of the pants"),
    ],
    "skirt": [("shape", "Shape", "choice", "a_line", takes("skirt", "skirt")), ("pockets", "In-seam pockets", "bool", True, None), _lining(LINED_ALL)],
    "blouse": [("neck", "Neckline", "choice", "round", takes("blouse", "neck")), ("collar", "Collar", "choice", "none", takes("blouse", "collar")),
               ("sleeves", "Sleeves", "choice", "short", takes("blouse", "sleeve")), _lining(LINED_TOP)],
    "dress": [
        ("neck", "Neckline", "choice", "round", takes("dress", "neck")),
        ("collar", "Collar", "choice", "none", takes("dress", "collar")),
        ("sleeves", "Sleeves", "choice", "short", takes("dress", "sleeve")),
        ("shape", "Skirt", "choice", "shift", takes("dress", "skirt")),
        ("patch_pockets", "Patch pockets at the hip", "bool", False, None),
        _lining(LINED_TOP),
    ],
    "womens_pants": [("leg", "Leg", "choice", "regular", takes("womens_pants", "leg")), ("drawstring", "Drawstring (with the elastic)", "bool", True, None), _lining(LINED_LEGS)],
    "womens_shirt": [
        ("collar", "Collar", "choice", "classic", takes("womens_shirt", "collar")),
        ("sleeves", "Sleeves", "choice", "long_cuff", takes("womens_shirt", "sleeve")),
        ("buttons", "Front buttons (0 = automatic)", "int", 0, (0, 12)),
        _lining(LINED_TOP),
    ],
    "sweatshirt": [
        ("neck", "Neckline", "choice", "crew", takes("sweatshirt", "neck")),
        ("sleeves", "Sleeves", "choice", "long_band", takes("sweatshirt", "sleeve")),
        ("pocket", "Kangaroo pocket", "bool", False, None),
        ("stretch", "Knit stretch (%)", "int", 25, (15, 100)),
        _lining(LINED_TOP),
    ],
    "hoodie": [
        ("sleeves", "Sleeves", "choice", "long_band", takes("hoodie", "sleeve")),
        ("pocket", "Kangaroo pocket", "bool", True, None),
        ("stretch", "Knit stretch (%)", "int", 25, (15, 100)),
        _lining(LINED_TOP),
    ],
})
_ZIP_OR_SNAPS = {"buttons": ("closure", "buttons"), "storm_flap": ("closure", "zip")}
_FLAT = {"collar": ("neck", "round")}      # (a flat collar follows a round neckline: flat_collar.py)
WHEN = {"blouse": _FLAT, "dress": _FLAT,
        "vest": {"buttons": ("closure", "buttons"), "flaps": ("lower_pockets", True)},
        "jacket": {"flaps": ("lower_pockets", True), "buttons": ("closure", "buttons")},
        "summer_jacket": {"buttons": ("closure", "buttons")},
        "winter_coat": dict(_ZIP_OR_SNAPS, flaps=("lower_pockets", True)),
        "work_coat": dict(_ZIP_OR_SNAPS, chest_flaps=("chest_pockets", True)),
        "work_coat_hood": dict(_ZIP_OR_SNAPS, chest_flaps=("chest_pockets", True))}


def applies(garment, key, options):
    """Does this option do anything with the garment's other options as they are (WHEN)? One value of the other option, or several."""
    cond = WHEN.get(garment, {}).get(key)
    return cond is None or options.get(cond[0], defaults(garment).get(cond[0])) in (cond[1] if isinstance(cond[1], tuple) else (cond[1],))


MAX_MOVE = 200.0      # mm: a handle is never moved further than this
MAX_WHOLE = 800.0     # mm: nor a whole edge than this (a top pulled down to a dress)
MIN_R, MAX_R = 5.0, 600.0
STALE = 30.0          # mm: an edit whose anchor is further than this from the outline is skipped
DENSE = 10.0          # mm: edited outlines are resampled to at most this between points
FOLLOW_R = 80.0       # mm: marks further than this from a moved stitching line stay put
MARK_CLEAR = 6.0      # mm: a placement is kept at least this far inside the stitching line (drafting.PLACE_CLEAR)
MARK_STYLES = {"place": "placement", "pocket": "pocket mouth", "slit": "slit"}
BODY_LINES = ("SEAT", "CROTCH", "WAIST", "HIP", "KNEE", "ELBOW")      # words of a line across the body, not of a pocket that lies on it
RENAMED = {("BACK", "SEAT"): "BACK POCKET"}                            # what a mark was called in designs saved before 2026-12-27


def defaults(garment):
    return {k: d for k, _, _, d, _ in OPTIONS.get(garment, [])}


def choices(garment, key, options):
    """[(value, label)] of a choice that go with the other options: without sleeves there are none to line."""
    extra = next(o[4] for o in OPTIONS.get(garment, []) if o[0] == key)
    return [c for c in extra if not (key == "lining" and c[0] == "full" and options.get("sleeves") == "none")]


def clean_options(garment, given):
    """Defaults overlaid with the valid part of `given`."""
    out = defaults(garment)
    for k, _, kind, d, extra in OPTIONS.get(garment, []):
        if k not in (given or {}):
            continue
        v = given[k]
        if kind == "bool":
            out[k] = bool(v)
        elif kind == "int":
            try:
                out[k] = max(extra[0], min(extra[1], int(v)))
            except (TypeError, ValueError):
                pass
        elif v in [c for c, _ in extra]:
            out[k] = v
    if out.get("sleeves") == "none" and out.get("lining") == "full":        # (choices)
        out["lining"] = "body"
    return out


def is_mark(e):
    """True for an edit that moves a mark inside a piece (not the outline), and for a part that was added."""
    return "mark" in e


def is_part(e):
    """True for a pocket, button or zip that was added (parts.py)."""
    return "part" in e


def is_whole(e):
    """True for an edit that moves a whole edge or a corner (edges.py), not a point of the outline."""
    return "grab" in e


def counts(e):
    """True for an edit that changes something: a part, or a point or mark that moved, or a pocket of another size."""
    return is_part(e) or math.hypot(*e["d"]) >= 0.05 or (is_mark(e) and any(k in e for k in ("w", "h", "rot")))


def clean_edits(edits):
    out = []
    for e in edits or []:
        try:
            if is_part(e):
                import parts
                out.append(parts.clean(e))
                continue
            if is_mark(e):
                d = [float(e["d"][0]), float(e["d"][1])]
                n = math.hypot(*d)
                if n > MAX_MOVE:
                    d = [d[0] * MAX_MOVE / n, d[1] * MAX_MOVE / n]
                me = {"piece": str(e["piece"]), "mark": str(e["mark"]), "d": d}
                me["mark"] = RENAMED.get((me["piece"], me["mark"]), me["mark"])
                if e.get("end") in ("first", "last"):
                    me["end"] = e["end"]
                if any(k in e for k in ("w", "h", "rot", "all")):
                    import pockets
                    me.update(pockets.clean(e))
                out.append(me)
                continue
            at = [float(e["at"][0]), float(e["at"][1])]
            d = [float(e["d"][0]), float(e["d"][1])]
            r = max(MIN_R, min(MAX_R, float(e.get("r", 80.0))))
            n, most = math.hypot(*d), MAX_WHOLE if e.get("grab") == "edge" else MAX_MOVE
            if n > most:
                d = [d[0] * most / n, d[1] * most / n]
            out.append({"piece": str(e["piece"]), "at": at, "d": d, "r": r})
            if e.get("grab") in ("edge", "corner"):
                out[-1].update(grab=e["grab"], move="line" if e.get("move") == "line" else "fit")
            elif e.get("move") in ("fit", "line"):
                out[-1]["move"] = e["move"]
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


OLD_NAME = "my design"      # what a design saved before there were versions is called
CURRENT = "<current>"       # for_garment / store: the version the person's file has selected
UNSET = object()            # store(freeform=...): leave the version's free-form part as it is


def _entry(cfg, garment):
    """(selected version or None for the standard design, {name: raw design}) of a garment.
    The flat form of a single design (before versions) reads as one version, OLD_NAME."""
    d = ((cfg or {}).get("design") or {}).get(garment) or {}
    if "versions" in d:
        vers = {str(k): (v or {}) for k, v in (d.get("versions") or {}).items()}
        cur = d.get("current")
        return (cur if cur in vers else None), vers
    if any(k in d for k in ("options", "edits", "link", "freeform")):
        return OLD_NAME, {OLD_NAME: d}
    return None, {}


def _write(cfg, garment, cur, vers):
    """Store a garment's versions in the person's data. One version called OLD_NAME that is
    selected is written in the old flat form, so files from before versions do not change."""
    allg = dict(cfg.get("design") or {})
    if not vers:
        allg.pop(garment, None)
    elif cur == OLD_NAME and list(vers) == [OLD_NAME]:
        allg[garment] = vers[OLD_NAME]
    else:
        allg[garment] = dict({"current": cur} if cur else {}, versions=vers)
    if allg:
        cfg["design"] = allg
    else:
        cfg.pop("design", None)
    return cfg


def versions(cfg, garment):
    """Names of a garment's saved versions, in the order they were made."""
    return list(_entry(cfg, garment)[1])


def current_version(cfg, garment):
    """The selected version's name, or None for the standard design."""
    return _entry(cfg, garment)[0]


def safe_name(name):
    """A version name as a folder name (Windows forbids <>:"/ backslash |?* and trailing dots)."""
    out = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(name)).strip().rstrip(".")
    return out or "version"


def folder(cfg, garment):
    """Where a garment's files go under the person's output folder: <garment> for the
    standard design, <garment>/<version> for a saved version, so two prints never mix."""
    cur = current_version(cfg, garment)
    return garment if not cur else garment + "/" + safe_name(cur)


def stamp_cfg(cfg, garment):
    """What a garment's stamp code is made from (fit.measurement_code): the person's file
    without designs, plus this garment's selected version only (named, unless it is the
    old unnamed design), so editing the vest does not date the shirt."""
    own = {k: v for k, v in (cfg or {}).items() if k not in ("design", "adjust_garment")}
    mine_adj = ((cfg or {}).get("adjust_garment") or {}).get(garment)
    if mine_adj:
        own["adjust_garment"] = {garment: mine_adj}
    cur, vers = _entry(cfg, garment)
    if cur:
        mine = dict(vers[cur])
        if cur != OLD_NAME:
            mine["version"] = cur
        own["design"] = {garment: mine}
    return own


def for_garment(cfg, garment, version=CURRENT):
    """{'options', 'edits', 'link', 'version'} of a garment's selected version (or of the
    named one; version None = the standard design), cleaned."""
    cur, vers = _entry(cfg, garment)
    v = cur if version == CURRENT else version
    d = vers.get(v) or {} if v else {}
    import freeform
    return {"options": clean_options(garment, d.get("options")), "edits": clean_edits(d.get("edits")),
            "link": d.get("link", True) is not False, "version": v if v in vers else None,
            "freeform": freeform.clean(d.get("freeform"))}


def store(cfg, garment, options, edits, link=True, version=CURRENT, freeform=UNSET):
    """Write a design into a person's data (in place) as the given version (default: the
    selected one; a design saved while the standard design is selected becomes OLD_NAME) and
    select it. Defaults are not stored. The unnamed design (OLD_NAME) is dropped when it is
    the standard design again; a version you named is kept even then.

    freeform: the custom pieces and operations (freeform.py). UNSET leaves the version's
    free-form part as it is, so callers that only change options or outline edits cannot
    lose it."""
    cur, vers = _entry(cfg, garment)
    v = cur if version == CURRENT else version
    dflt = defaults(garment)
    opts = {k: v_ for k, v_ in clean_options(garment, options).items() if v_ != dflt.get(k)}
    edits = [e for e in clean_edits(edits) if counts(e)]
    if freeform is UNSET:
        ff = (vers.get(v) or {}).get("freeform") if v else None
    else:
        import freeform as freeform_mod
        ff = freeform_mod.clean(freeform)
    has_ff = bool(ff and (ff.get("pieces") or ff.get("seams") or ff.get("steps") or ff.get("ops")))
    if opts or edits or has_ff or (v and v != OLD_NAME):
        v = v or OLD_NAME
        d = {}
        if opts:
            d["options"] = opts
        if edits:
            import parts
            d["edits"] = [
                parts.stored(e) if is_part(e) else dict(e, d=[round(x, 1) for x in e["d"]]) if is_mark(e) else
                dict({"piece": e["piece"], "at": [round(x, 1) for x in e["at"]],
                      "d": [round(x, 1) for x in e["d"]], "r": round(e["r"], 1)}, **{k: e[k] for k in ("move", "grab") if k in e})
                for e in edits]
            if not link:
                d["link"] = False
        if has_ff:
            d["freeform"] = ff
        vers[v] = d
        cur = v
    elif v:
        vers.pop(v, None)
        if cur == v:
            cur = None
    return _write(cfg, garment, cur, vers)


def select_version(cfg, garment, name):
    """Make a saved version (or None: the standard design) the one that is built."""
    cur, vers = _entry(cfg, garment)
    return _write(cfg, garment, name if name in vers else None, vers)


def new_version(cfg, garment, name, copy_of=CURRENT):
    """Save a new version, a copy of the selected one (or of the named one; None = the
    standard design), and select it. Returns the name actually used (made unique)."""
    cur, vers = _entry(cfg, garment)
    src = cur if copy_of == CURRENT else copy_of
    base, n, k = (str(name).strip() or "new version"), str(name).strip() or "new version", 2
    while n in vers:
        n, k = "%s (%d)" % (base, k), k + 1
    vers[n] = copy.deepcopy(vers.get(src) or {}) if src else {}
    _write(cfg, garment, n, vers)
    return n


def rename_version(cfg, garment, old, new):
    """Rename a saved version (keeping its place and whether it is selected). Returns the
    name used (made unique), or None when there is no such version."""
    cur, vers = _entry(cfg, garment)
    if old not in vers:
        return None
    base, n, k = (str(new).strip() or old), str(new).strip() or old, 2
    while n in vers and n != old:
        n, k = "%s (%d)" % (base, k), k + 1
    vers = {(n if key == old else key): val for key, val in vers.items()}
    _write(cfg, garment, n if cur == old else cur, vers)
    return n


def delete_version(cfg, garment, name):
    """Delete a saved version; when it was selected, the standard design is selected."""
    cur, vers = _entry(cfg, garment)
    vers.pop(name, None)
    return _write(cfg, garment, None if cur == name else cur, vers)


def button_count(n, automatic):
    """How many buttons a shirt's front has: the number asked for (4 at least), 0: as many as its length needs."""
    return max(4, int(n)) if n else automatic


def opts(m, garment):
    """The design options a builder drafts with (defaults unless build_garment put a
    person's design in m['_design'])."""
    return clean_options(garment, ((m.get("_design") or {}).get("options")))


def describe(garment, options):
    """Short text of what differs from the standard design, for logs and the stamp."""
    dflt, out = defaults(garment), []
    for k, label, kind, d, extra in OPTIONS.get(garment, []):
        v = options.get(k, d)
        if not applies(garment, k, options):
            continue
        if v == d:
            continue
        if kind == "bool":
            out.append(("with " if v else "no ") + label.lower())
        elif kind == "int":
            out.append("%d %s" % (v, label.lower().replace(" (0 = automatic)", "")))
        else:
            said = dict(extra)[v]
            out.append("%s: %s" % (label.lower(), said if said[1:2] == "-" else said.lower()))         # (V-neck, A-line)
    return out


# ------------------------------------------------------------------ outline edits

def _drafted(pc):
    """The outline as drafted, point for point beside pc.seam, when the piece has been moved already; else None."""
    s0 = getattr(pc, "seam0", None)
    return s0 if s0 is not None and s0 is not pc.seam and len(s0) == len(pc.seam) else None


def _densify(pc):
    """Resample the seam so no segment is longer than DENSE (SA and edge name kept). A piece that was re-drafted
    already keeps its drafted outline point for point beside it."""
    seam, sa, edges, was, s0 = [], [], [], [], _drafted(pc)
    n = len(pc.seam)
    for i in range(n):
        a, b = pc.seam[i], pc.seam[(i + 1) % n]
        k = max(1, int(math.ceil(math.hypot(*(b - a)) / DENSE)))
        for j in range(k):
            seam.append(a + (b - a) * j / k)
            sa.append(pc.sa[i])
            edges.append(pc.edges[i])
            if s0 is not None:
                was.append(s0[i] + (s0[(i + 1) % n] - s0[i]) * j / k)
    pc.seam, pc.sa, pc.edges = seam, sa, edges
    if s0 is not None:
        pc.seam0 = was


def _insert(pc, at):
    """Make the point of the seam nearest to `at` a vertex, so a handle moves exactly."""
    at = np.asarray(at, float)
    n = len(pc.seam)
    best = None
    for i in range(n):
        a, b = pc.seam[i], pc.seam[(i + 1) % n]
        ab = b - a
        L2 = float(ab @ ab)
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, float((at - a) @ ab) / L2))
        q = a + ab * t
        d = math.hypot(*(q - at))
        if best is None or d < best[0]:
            best = (d, i, t, q)
    d, i, t, q = best
    L = math.hypot(*(pc.seam[(i + 1) % n] - pc.seam[i]))
    if d > STALE or t * L < 0.3 or (1 - t) * L < 0.3:
        return
    s0 = _drafted(pc)
    if s0 is not None:
        s0.insert(i + 1, s0[i] + (s0[(i + 1) % n] - s0[i]) * t)
    pc.seam.insert(i + 1, q)
    pc.sa.insert(i + 1, pc.sa[i])
    pc.edges.insert(i + 1, pc.edges[i])


def _fold_dir(pc, p):
    """Unit direction of the fold edge p lies on, or None."""
    for a, b in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        L = math.hypot(*(b - a))
        if L < 1e-6:
            continue
        u = (b - a) / L
        t = float((p - a) @ u)
        if -0.5 <= t <= L + 0.5 and abs(float((p - a) @ np.array([-u[1], u[0]]))) < 0.5:
            return u
    return None


def displacement(pc, edits):
    """Per-vertex displacement (n x 2) of pc's (already dense) seam under `edits`, and the
    edits that no longer find the outline."""
    seam = np.array(pc.seam)
    n = len(seam)
    seg = np.hypot(*(np.roll(seam, -1, axis=0) - seam).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])           # cum[i] = arc length to vertex i
    total = cum[-1]
    disp = np.zeros((n, 2))
    stale = []
    for e in edits:
        at = np.array(e["at"])
        dist = np.hypot(*(seam - at).T)
        i0 = int(np.argmin(dist))
        if dist[i0] > STALE:
            stale.append(e)
            continue
        arc = np.abs(cum[:n] - cum[i0])
        arc = np.minimum(arc, total - arc) + e.get("tail", 0.0)       # (tail: the pull is that far off, round a corner)
        w = np.where(arc < e["r"], 0.5 * (1 + np.cos(np.pi * arc / e["r"])), 0.0)
        disp += w[:, None] * _carried(e, cum[:n], total)
    for i in range(n):
        if disp[i, 0] or disp[i, 1]:
            u = _fold_dir(pc, seam[i])
            if u is not None:
                disp[i] = u * float(disp[i] @ u)
    return disp, stale


def _carried(e, s, total):
    """The full move of a point e at the places s along the outline (total long): the same everywhere, but for a
    point that follows another piece's ("field", _follow_to) turning with the seam: beyond that stretch as at its end."""
    s = np.asarray(s, float)
    if "field" not in e:
        return np.tile(np.asarray(e["d"], float), (len(s), 1))
    first, along, D = e["field"]
    far = np.mod(s - first, total)
    far = np.where(far <= along[-1], far, np.where(far - along[-1] < total - far, along[-1], 0.0))
    return np.c_[np.interp(far, along, D[:, 0]), np.interp(far, along, D[:, 1])]


# ------------------------------------------------------------------ marks inside a piece

def _off_the_fold(pc, orig, disp):
    """The displacement, held back where it would take the outline over a PLACE ON FOLD line: toward the fold a point
    gives up at most nine tenths of its distance to it, so the outline keeps its order and never crosses."""
    disp = np.array(disp, float)
    for a, b in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        n = np.array([-(b - a)[1], (b - a)[0]]) / max(math.hypot(*(b - a)), 1e-9)
        s = (orig - a) @ n
        n, s = (n, s) if s.sum() >= 0 else (-n, -s)
        d = disp @ n
        short = np.maximum(-0.9 * np.maximum(s, 0.0) - d, 0.0) * (d < 0)
        disp += short[:, None] * n
    return disp


def _bbox(pts, grow=0.0):
    a = np.asarray(pts, float).reshape(-1, 2)
    return a[:, 0].min() - grow, a[:, 1].min() - grow, a[:, 0].max() + grow, a[:, 1].max() + grow


def _bbox_dist(b, p):
    """Distance from point p to the box b (0 inside)."""
    dx = max(b[0] - p[0], 0.0, p[0] - b[2])
    dy = max(b[1] - p[1], 0.0, p[1] - b[3])
    return math.hypot(dx, dy)


def marks(pc):
    """The movable marks of a piece as it is drawn now, in drawing order:
    [{'name', 'kind', 'lines', 'texts', 'buttons', 'holes'}], the last four being indices
    into pc.lines / pc.texts / pc.buttons / pc.holes.
      kind 'place'    lines in MARK_STYLES within 16 mm of each other (the two lines of a welt) are
                      one mark, with the words inside it, and the words within 25 mm whose
                      nearest line is one of its lines; named after its
                      first word ("CHEST POCKET"), else "placement 2" and so on.
      kind 'buttons'  every button and buttonhole of the piece: one row, named "buttons"
                      (when there is a buttonhole or two buttons: a lone circle is a point).
    Rebuilding the same design gives the same marks with the same names."""
    def on_seam(pts):
        # drawn from the outline itself (a slant pocket opening, a slit, zip ends): part of
        # the outline, not a mark
        ends = np.array([pts[0], pts[-1]], float)
        return bool(np.abs(_signed_clear(pc.seam, ends)).min() < 1.0)
    added = list(getattr(pc, "part_marks", ()))                   # parts put on by hand: each is a mark of its own
    theirs = {k: {i for g in added for i in g[k]} for k in ("lines", "texts", "buttons", "holes")}
    seeds = [i for i, (pts, st) in enumerate(pc.lines)
             if st in MARK_STYLES and len(pts) and i not in theirs["lines"] and not on_seam(pts)]
    boxes = {i: _bbox(pc.lines[i][0]) for i in seeds}
    parent = {i: i for i in seeds}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a_ in range(len(seeds)):
        for b_ in range(a_ + 1, len(seeds)):
            i, j = seeds[a_], seeds[b_]
            bi, bj = boxes[i], boxes[j]
            if bi[0] - 16 <= bj[2] and bj[0] - 16 <= bi[2] and bi[1] - 16 <= bj[3] and bj[1] - 16 <= bi[3]:
                parent[root(j)] = root(i)
    groups = {}
    for i in seeds:
        groups.setdefault(root(i), []).append(i)
    out = []
    for r_ in sorted(groups):
        ln = groups[r_]
        out.append({"kind": "place", "lines": ln, "texts": [], "buttons": [], "holes": [],
                    "box": _bbox(np.concatenate([np.asarray(pc.lines[i][0], float) for i in ln]))})
    owner = {i: g for g in out for i in g["lines"]}

    def line_dist(p, pts):
        A = np.asarray(pts, float)
        if len(A) == 1:
            return float(np.hypot(*(A[0] - p)))
        B, A = A[1:], A[:-1]
        AB = B - A
        t = np.clip(((p - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-12), 0.0, 1.0)
        return float(np.hypot(*(A + AB * t[:, None] - p).T).min())
    for t, (p, txt, _, _) in enumerate(pc.texts):
        if t in theirs["texts"]:
            continue
        if str(txt).upper() in BODY_LINES:
            continue
        p = np.asarray(p, float)
        inside = [g for g in out if _bbox_dist(g["box"], p) == 0.0]
        if inside:
            # words inside a placement belong to it (the smallest, if they nest)
            min(inside, key=lambda g: (g["box"][2] - g["box"][0]) * (g["box"][3] - g["box"][1]))["texts"].append(t)
            continue
        # outside: the words label whichever line is nearest them (a hem or dart label
        # beside a pocket is not the pocket's); a pocket's own words are never the waist line's that runs past it
        own = re.search(r"\b(POCKET|WELT|FLAP)\b", str(txt).upper()) is not None
        near = min(((line_dist(p, pts), i) for i, (pts, _) in enumerate(pc.lines) if len(pts) and (i in owner or not own)), default=None)
        if near and near[0] <= 25.0 and near[1] in owner:
            owner[near[1]]["texts"].append(t)
    used, count = set(), {}
    for g in out:
        st = pc.lines[g["lines"][0]][1]
        words = []
        if g["texts"]:
            # no numbers or brackets: a size in the words must not change the mark's name
            words = re.sub(r"\(.*?\)", " ", str(pc.texts[g["texts"][0]][1])).upper().split()
            words = [w for w in words if not any(ch.isdigit() for ch in w)]
        if words:
            base = " ".join(words)
        else:
            count[st] = count.get(st, 0) + 1
            base = "%s %d" % (MARK_STYLES[st], count[st])
        name, k = base, 2
        while name in used:
            name, k = "%s (%d)" % (base, k), k + 1
        used.add(name)
        g["name"] = name
        del g["box"]
    bt, ht = ([i for i in range(len(q)) if i not in theirs[k]] for k, q in (("buttons", pc.buttons), ("holes", pc.holes)))
    if len(bt) > 1 and ht:                   # and a hole away from a row of buttons or snaps (an eyelet)
        B = np.array([pc.buttons[i][0] for i in bt], float)
        u = np.linalg.svd(B - B.mean(0))[2][0]
        ht = [i for i in ht if abs(float(((np.asarray(pc.holes[i][0], float) + np.asarray(pc.holes[i][1], float)) / 2 - B.mean(0))
                                         @ [-u[1], u[0]])) < 25.0] or ([] if len(bt) > 2 else ht)
    if len(ht) > 1 and bt:                   # a circle away from the row of buttonholes is a point too (the bust point)
        H = np.array([(np.asarray(pc.holes[i][0], float) + np.asarray(pc.holes[i][1], float)) / 2 for i in ht])
        c = H.mean(0)
        u = np.linalg.svd(H - c)[2][0]
        bt = [i for i in bt if abs(float((np.asarray(pc.buttons[i][0], float) - c) @ [-u[1], u[0]])) < 25.0]
    if ht or len(bt) >= 2:                   # one circle alone is a point (the bust point)
        out.append({"name": "buttons", "kind": "buttons", "lines": [], "texts": [], "buttons": bt, "holes": ht})
    return out + added


def marks_of(pc):
    """The marks of a piece under the names they were drafted with (build_garment names them), whatever was done to them since."""
    return getattr(pc, "marks", None) or marks(pc)


def hang(pc):
    """{index of a line: which way is down} for the pockets of a piece that were put on by hand or turned."""
    return {i: g["v"] for g in marks_of(pc) if "v" in g for i in g["lines"]}


def mark_points(pc, g, with_texts=True):
    """Every point of mark g as drawn now (n x 2)."""
    pts = [np.asarray(q, float) for i in g["lines"] for q in pc.lines[i][0]]
    if with_texts:
        pts += [np.asarray(pc.texts[i][0], float) for i in g["texts"]]
    pts += [np.asarray(pc.buttons[i][0], float) for i in g["buttons"]]
    pts += [np.asarray(q, float) for i in g["holes"] for q in pc.holes[i]]
    return np.array(pts).reshape(-1, 2)


def _row(pc, g):
    """A button row: (unit axis, [t of each button], [t of each hole]) or None when the
    mark is not a row of two or more places."""
    if g["kind"] != "buttons":
        return None
    bt = [np.asarray(pc.buttons[i][0], float) for i in g["buttons"]]
    ht = [(np.asarray(pc.holes[i][0], float) + np.asarray(pc.holes[i][1], float)) / 2 for i in g["holes"]]
    P_ = np.array(bt + ht)
    if len(P_) < 2:
        return None
    c = P_.mean(axis=0)
    _, s, vt = np.linalg.svd(P_ - c)
    if s[0] < 5.0:
        return None
    u = vt[0] if vt[0][1] >= 0 else -vt[0]          # down the piece
    return u, [float((q - c) @ u) for q in bt], [float((q - c) @ u) for q in ht]


def mark_axis(pc, name):
    """Unit direction a mark may move along (a button row moves along itself), or None."""
    g = next((g for g in marks_of(pc) if g["name"] == name), None)
    r = _row(pc, g) if g else None
    return None if r is None else r[0]


def _shift_mark(pc, g, s):
    s = np.asarray(s, float)
    for i in g["lines"]:
        pts, st = pc.lines[i]
        pc.lines[i] = ([np.asarray(q, float) + s for q in pts], st)
    for i in g["texts"]:
        p, txt, sz, rot = pc.texts[i]
        pc.texts[i] = (np.asarray(p, float) + s, txt, sz, rot)
    for i in g["buttons"]:
        p, r = pc.buttons[i]
        pc.buttons[i] = (np.asarray(p, float) + s, r)
    for i in g["holes"]:
        a, b = pc.holes[i]
        pc.holes[i] = (np.asarray(a, float) + s, np.asarray(b, float) + s)


def _respace(pc, g, d_first, d_last):
    """Move the first / last place of a button row along the row and respace the rest."""
    r = _row(pc, g)
    if r is None:
        return
    u, tb, th = r
    ts = tb + th
    a, b = min(ts), max(ts)
    if b - a < 1e-6:
        return
    a2, b2 = a + float(np.asarray(d_first) @ u), b + float(np.asarray(d_last) @ u)
    if b2 - a2 < 10.0:                       # never turn the row inside out
        return
    new = lambda t: a2 + (t - a) / (b - a) * (b2 - a2)
    for i, t in zip(g["buttons"], tb):
        p, rad = pc.buttons[i]
        pc.buttons[i] = (np.asarray(p, float) + u * (new(t) - t), rad)
    for i, t in zip(g["holes"], th):
        p, q = pc.holes[i]
        s = u * (new(t) - t)
        pc.holes[i] = (np.asarray(p, float) + s, np.asarray(q, float) + s)


def _signed_clear(seam, pts):
    """Distance of each point from the closed polyline `seam`, + inside, - outside."""
    from matplotlib.path import Path as MplPath
    S = np.asarray(seam, float)
    A, B = S, np.roll(S, -1, axis=0)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
    out = []
    inside = MplPath(S).contains_points(pts) if len(pts) else []
    for p, ins in zip(pts, inside):
        t = np.clip(((p - A) * AB).sum(axis=1) / L2, 0.0, 1.0)
        d = float(np.hypot(*(A + AB * t[:, None] - p).T).min())
        out.append(d if ins else -d)
    return np.array(out)


def mark_clearance(pc, g):
    """How far mark g is inside the stitching line at its closest point (mm; < 0 outside)."""
    pts = mark_points(pc, g, with_texts=False)
    return float(_signed_clear(pc.seam, pts).min()) if len(pts) else 0.0


def _required_clear(pc, g):
    if g["kind"] == "buttons":
        return 0.0
    styles = {pc.lines[i][1] for i in g["lines"]}
    return MARK_CLEAR if styles <= {"place", "pocket"} else -2.0      # a slit starts at an edge


def _follow(pc, orig, disp, groups, by_hand):
    """Move what is drawn inside pc with its outline (orig + disp): marks not moved by hand
    rigidly, by the largest falloff-weighted displacement of the stitching line near any of
    their points (a row of buttons is spaced anew between its ends); a slit or a pleat that starts
    on the outline with the place it starts from, and its words; every other line, word and the
    piece name point by point; the grain arrow shifted without turning."""
    orig = np.asarray(orig, float)

    def at(q):
        q = np.asarray(q, float)
        d = np.hypot(*(orig - q).T)
        j = int(np.argmin(d))
        if d[j] >= FOLLOW_R:
            return np.zeros(2)
        return disp[j] * 0.5 * (1 + math.cos(math.pi * d[j] / FOLLOW_R))
    in_mark = {"lines": set(), "texts": set()}
    for g in groups:
        if g.get("seam"):                                     # a zip in a seam lies on the outline: point by point
            continue
        in_mark["lines"].update(g["lines"])
        in_mark["texts"].update(g["texts"])
        if g["name"] in by_hand:
            continue
        if g.get("fixed"):                                        # in the hem, on the fold: with the hem, along the fold
            _shift_mark(pc, g, np.array([0.0, at(pc.lines[g["lines"][0]][0][-1])[1]]))
            continue
        row = _row(pc, g)
        for part in _apart_marks(pc, g):
            if row is not None and part is g:
                u, places = row[0], sorted([(t, tuple(pc.buttons[i][0])) for t, i in zip(row[1], g["buttons"])]
                                           + [(t, tuple((np.asarray(pc.holes[i][0], float) + pc.holes[i][1]) / 2)) for t, i in zip(row[2], g["holes"])])
                ends = [at(p) for p in (places[0][1], places[-1][1])]
                s = max((at(p) for _t, p in places), key=lambda v: math.hypot(*v))
                _respace(pc, g, *ends)
                _shift_mark(pc, g, s - u * float(s @ u))
                continue
            shifts = [at(q) for q in mark_points(pc, part)]
            s = max(shifts, key=lambda v: math.hypot(*v)) if shifts else np.zeros(2)
            if math.hypot(*s) > 1e-9:
                _shift_mark(pc, part, s)
    held = []                                                     # (line as drawn, its shift): what starts on the outline
    for i, (pts, st) in enumerate(pc.lines):
        if i not in in_mark["lines"]:
            q = np.asarray(pts, float)
            on = [k for k in (0, -1) if len(q) > 1 and st in ("slit", "dart") and np.hypot(*(orig - q[k]).T).min() < 12.0
                  and abs(_signed_clear(orig, q[k:k + 1] if k == 0 else q[-1:])[0]) < 1.0]
            if on and (st == "slit" or (len(on) == 1 and np.hypot(*np.diff(q, axis=0).T).sum() <= 60.0)):
                s = max((disp[int(np.argmin(np.hypot(*(orig - q[k]).T)))] for k in on), key=lambda v: math.hypot(*v))
                held.append((q, s))
                pc.lines[i] = ([p + s for p in q], st)
            else:
                pc.lines[i] = ([np.asarray(p, float) + at(p) for p in pts], st)
    for i, (p, txt, sz, rot) in enumerate(pc.texts):
        if i not in in_mark["texts"]:
            p = np.asarray(p, float)
            near = min(((min(math.hypot(*(p - (a + (b - a) * t))) for a, b in zip(q, q[1:]) for t in (0.0, 0.25, 0.5, 0.75, 1.0)), n)
                        for n, (q, _s) in enumerate(held)), default=(1e9, 0))
            pc.texts[i] = (p + (held[near[1]][1] if near[0] <= 25.0 else at(p)), txt, sz, rot)
    mine = {k: {i for g in groups for i in g[k]} for k in ("buttons", "holes")}
    pc.buttons = [(p, r) if i in mine["buttons"] else (np.asarray(p, float) + at(p), r) for i, (p, r) in enumerate(pc.buttons)]
    pc.holes = [(a, b) if i in mine["holes"] else (np.asarray(a, float) + at(a), np.asarray(b, float) + at(a)) for i, (a, b) in enumerate(pc.holes)]
    if pc.label_at is not None:
        pc.label_at = np.asarray(pc.label_at, float) + at(pc.label_at)
    if pc.grain is not None:
        g0, g1 = pc.grain
        s = (at(g0) + at(g1)) / 2
        pc.grain = (np.asarray(g0, float) + s, np.asarray(g1, float) + s)


def _apart_marks(pc, g):
    """A cuff's button and its buttonhole sit at two ends: each goes with its own. Any other mark moves as one."""
    if g["buttons"] and g["holes"] and not g["lines"]:
        b = np.array([pc.buttons[i][0] for i in g["buttons"]], float)
        h = np.array([(np.asarray(pc.holes[i][0], float) + pc.holes[i][1]) / 2 for i in g["holes"]])
        if np.hypot(*(b[:, None] - h[None]).transpose(2, 0, 1)).min() > 60.0:
            return [dict(g, holes=[]), dict(g, buttons=[], texts=[])]
    return [g]


def _drop_outside(pc, groups, was):
    """A reference line that a shortened piece no longer reaches (the elbow of a sleeve that became short) is taken off
    it, with its words. was: (lines, words) as drafted."""
    from drafting import depths
    out = lambda S, pts: bool(len(pts)) and bool((depths(S, pts) < -2.0).all())
    lines = [i for i, (pts, st) in enumerate(pc.lines) if st in ("ref", "balance") and i < len(was[0])
             and out(pc.seam, pts) and not out(pc.seam0, was[0][i][0])]
    words = [i for i, t in enumerate(pc.texts) if i < len(was[1]) and out(pc.seam, [t[0]]) and not out(pc.seam0, [was[1][i][0]])]
    taken = {k: {i for g in groups for i in g[k]} for k in ("lines", "texts")}
    lines, words = [i for i in lines if i not in taken["lines"]], [i for i in words if i not in taken["texts"]]
    if not lines and not words:
        return
    for key, gone in (("lines", lines), ("texts", words)):
        setattr(pc, key, [v for i, v in enumerate(getattr(pc, key)) if i not in gone])
        for g in {id(g): g for g in list(groups) + list(getattr(pc, "part_marks", ()))}.values():
            g[key] = [i - sum(j < i for j in gone) for i in g[key]]


def _move_marks(pc, groups, edits, flaps=None):
    """Apply the hand moves of marks on one piece. flaps: {a pocket's mark: its flap line's}. Returns the edits whose mark is gone."""
    byname = {g["name"]: g for g in groups}
    gone = []
    for e in sorted(edits, key=lambda e: bool(e.get("end"))):      # whole-row moves first
        g = byname.get(e["mark"])
        if g is None:
            gone.append(e)
            continue
        d = np.asarray(e["d"], float)
        row = _row(pc, g)
        if e.get("end") and row is not None:
            _respace(pc, g, d if e["end"] == "first" else np.zeros(2),
                     d if e["end"] == "last" else np.zeros(2))
        elif not e.get("end") and not g.get("fixed"):
            _shift_mark(pc, g, row[0] * float(d @ row[0]) if row is not None else d)
            flap = byname.get((flaps or {}).get(e["mark"])) if e.get("all") else None
            if flap is not None:
                _shift_mark(pc, flap, d)
    return gone


def _same_line(pa, ea, pb, eb):
    """True when edge ea of pa and edge eb of pb are drawn on the very same line."""
    from drafting import plen, point_at
    ra, rb = pa.edge_runs(ea), pb.edge_runs(eb)
    if not ra or not rb:
        return False
    a, b = max(ra, key=plen), max(rb, key=plen)
    La, Lb = plen(a), plen(b)
    if La < 20 or abs(La - Lb) > 2.0:
        return False
    ends = min(math.hypot(*(a[0] - b[0])) + math.hypot(*(a[-1] - b[-1])),
               math.hypot(*(a[0] - b[-1])) + math.hypot(*(a[-1] - b[0])))
    return ends < 3.0 and math.hypot(*(point_at(a, La / 2) - point_at(b, Lb / 2))) < 2.0


def layer_pairs(G):
    """[((piece, edge), (piece, edge))]: the same edge in two layers (see seam_pairs, 2.)."""
    return _kept("layers", G, lambda: _layer_pairs(G))


def _layer_pairs(G):
    sewn = {(pc.name, e) for st in G.steps for grp in st["sew"] for pc, e in grp}
    out = []
    for i, pa in enumerate(G.pieces):
        for pb in G.pieces[i + 1:]:
            for e in pa.edge_names():
                if e in pb.edges and ((pa.name, e) in sewn or (pb.name, e) in sewn) and _same_line(pa, e, pb, e):
                    out.append(((pa.name, e), (pb.name, e)))
    return out


def _neighbours(a, b):
    """True for a front and a back (or a yoke, or their facings): drafted on the same place their shoulders, and a
    shirt's sides, lie on one line, but they are sewn to each other, not on top of each other."""
    back = lambda n: "BACK" in n or "YOKE" in n
    return ("FRONT" in a and "FRONT" not in b and back(b)) or ("FRONT" in b and "FRONT" not in a and back(a))


def _run_idx(pc, edge):
    """Vertex indices of the longest contiguous run of `edge` (in seam order)."""
    n = len(pc.seam)
    start = next((i for i in range(n) if pc.edges[i] != edge), 0)
    runs, cur = [], []
    for k in range(n):
        i = (start + 1 + k) % n
        if pc.edges[i] == edge:
            if not cur:
                cur = [i]
            cur.append((i + 1) % n)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    if not runs:
        return []
    seam = np.array(pc.seam)
    return max(runs, key=lambda r_: float(np.hypot(*(seam[r_[1:]] - seam[r_[:-1]]).T).sum()))


def _sync_layers(G, table, user, layers):
    """Edges drawn on the same line in two layers get exactly the same displacement: the
    piece the user moved (else the one that comes first: shell before facing and lining)
    gives its displacement along that edge to the other. table: name -> [orig, disp]."""
    names = {pc.name: pc for pc in G.pieces}
    for a, b in layers:
        if (a[0] in user) != (b[0] in user):
            src, dst = (a, b) if a[0] in user else (b, a)
        elif a[0] in user:
            continue                      # both moved by hand: leave them as they were put
        else:
            src, dst = a, b
        if src[0] not in table:
            continue
        ia = _run_idx(names[src[0]], src[1])
        oa, da = table[src[0]]
        if len(ia) < 2 or not np.abs(da[ia]).max() > 1e-9:
            continue
        if dst[0] not in table:
            pc = names[dst[0]]
            _densify(pc)
            table[dst[0]] = [np.array(pc.seam), np.zeros((len(pc.seam), 2))]
        ib = _run_idx(names[dst[0]], dst[1])
        ob, db = table[dst[0]]
        if len(ib) < 2:
            continue
        ca = np.concatenate([[0.0], np.cumsum(np.hypot(*(oa[ia[1:]] - oa[ia[:-1]]).T))])
        cb = np.concatenate([[0.0], np.cumsum(np.hypot(*(ob[ib[1:]] - ob[ib[:-1]]).T))])
        if ca[-1] < 1e-6 or cb[-1] < 1e-6:
            continue
        same = (math.hypot(*(oa[ia[0]] - ob[ib[0]])) + math.hypot(*(oa[ia[-1]] - ob[ib[-1]])) <=
                math.hypot(*(oa[ia[0]] - ob[ib[-1]])) + math.hypot(*(oa[ia[-1]] - ob[ib[0]])))
        t = cb / cb[-1] * ca[-1]
        if not same:
            t = ca[-1] - t
        for j, idx in enumerate(ib):
            db[idx] = [np.interp(t[j], ca, da[ia, 0]), np.interp(t[j], ca, da[ia, 1])]


LINING_REACH = 30.0                       # mm: how far a lining seam may sit from the shell's
LINING_ALIAS = {"facing seam": ("inner", "outer edge"),   # the lining is sewn to the facing's inner edge (a dress: outer edge),
                "band seam": ("facing edge",)}            # a shirt's lies under the edge of its folded button band
FOLDED_OVER = {"facing seam", "band seam"}                # these two lie where a facing grown on to the front comes to lie


def lining_twins(G):
    """{lining piece: [the pieces it sits behind]}: a piece cut only from lining and named
    "<X> LINING" sits behind <X> (and <X> FACING, whose inner edge it is sewn to). Both are
    drafted in the same coordinates, which is what lets the lining follow the shell."""
    names = {pc.name for pc in G.pieces}
    out = {}
    for pc in G.pieces:
        if pc.name.endswith(" LINING") and {c[0] for c in pc.cuts} == {"lining"}:
            base = pc.name[:-len(" LINING")]
            tw = [n for n in getattr(pc, "twins", (base, base + " FACING")) if n in names]      # (linings.py says which)
            if tw:
                out[pc.name] = tw
    return out


def turned_over(L, q, move=False):
    """Places on a front (or moves of them) as its grown-on facing folds them in: turned over at the line x = L.over. L: the
    lining whose front edge lies there."""
    return np.asarray(q, float) * [-1.0, 1.0] + ([0.0, 0.0] if move else [2.0 * L.over, 0.0])


def _lining_match(L, lo, twins):
    """For every vertex of lining L (drafted points lo): (twin name, segment j, t) of the
    nearest point of a twin's seam on an edge of the same name (LINING_ALIAS), within
    LINING_REACH (L.reach), or None. twins: [(name, piece, drafted points)]."""
    out = []
    n = len(lo)
    reach = getattr(L, "reach", LINING_REACH)
    for i in range(n):
        want = set()
        for e in (L.edges[i - 1], L.edges[i]):
            if e:
                want |= {e, *LINING_ALIAS.get(e, ())}
        best = None
        for tn, tp, to in twins:
            m_ = len(to)
            js = [j for j in range(m_) if tp.edges[j] in want]
            if not js:
                continue
            A = to[js]
            B = to[[(j + 1) % m_ for j in js]]
            AB = B - A
            t = np.clip(((lo[i] - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-12), 0.0, 1.0)
            d = np.hypot(*(A + AB * t[:, None] - lo[i]).T)
            k = int(np.argmin(d))
            if d[k] <= reach and (best is None or d[k] < best[0]):
                best = (float(d[k]), tn, js[k], float(t[k]))
        out.append(None if best is None else best[1:])
    return out


def facing_twins(G):
    """[(facing, shell)]: "<X> FACING" and "<X> NECK FACING" are drafted on <X>'s outline (a set's on "TOP <X>")."""
    names = {pc.name for pc in G.pieces}
    out = []
    for n in names:
        for suffix in (" NECK FACING", " FACING"):
            shell = next((x for x in (n[:-len(suffix)], "TOP " + n[:-len(suffix)]) if x in names), None)
            if n.endswith(suffix) and shell:
                out.append((n, shell))
                break
    return sorted(out)


POCKET_TWINS = [("POCKET SIDE PIECE", "FRONT"), ("POCKET BAG UNDER", "POCKET SIDE PIECE"), ("POCKET BAG UNDER", "FRONT"),
                ("POCKET BAG FACING", "FRONT")]        # drawn on the front's own side and waist lines


def _sync_facings(G, table, user, more=(), smooth=False):
    """Points of a facing drawn on its shell's outline (within 1 mm, same edge name) move
    exactly as the shell's do there, also where the facing's edge is only part of the
    shell's (a facing's shoulder is the neck end of the front's): the piece moved by hand
    gives its move to the other, else the shell gives. _sync_layers does this only for whole
    edges drawn on the very same line. smooth: where the common line ends, the move runs out along the rest of
    the outline (_run_out); off for a design from before edits had a "move", which stays as it was printed."""
    names = {pc.name: pc for pc in G.pieces}
    for fn, sn in facing_twins(G) + [t for t in more if t[0] in names and t[1] in names]:
        if fn in user and sn not in user:
            src, dst = fn, sn
        elif sn in user and fn in user:
            continue
        else:
            src, dst = sn, fn
        if src not in table or not np.abs(table[src][1]).max() > 1e-9:
            continue
        D_ = names[dst]
        if dst not in table:
            _densify(D_)
            table[dst] = [np.array(D_.seam), np.zeros((len(D_.seam), 2))]
        so, sd_ = table[src]
        do, dd = table[dst]
        own, taken = dd.copy(), np.zeros(len(do), bool)
        S_ = names[src]
        m_ = len(so)
        for i in range(len(do)):
            want = {e for e in (D_.edges[i - 1], D_.edges[i]) if e}
            js = [j for j in range(m_) if S_.edges[j] in want]
            if not js:
                continue
            A, B = so[js], so[[(j + 1) % m_ for j in js]]
            AB = B - A
            t = np.clip(((do[i] - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-12), 0.0, 1.0)
            d = np.hypot(*(A + AB * t[:, None] - do[i]).T)
            k = int(np.argmin(d))
            if d[k] <= 1.0:
                j = js[k]
                move = (1 - t[k]) * sd_[j] + t[k] * sd_[(j + 1) % m_]
                if (fn, sn) not in more or np.abs(move).max() > 1e-9:       # (two pieces share a bag's side)
                    dd[i] = move
                    taken[i] = True
        if smooth:
            _run_out(D_, do, dd, own, taken, set(S_.edges))


RUN_OUT = 80.0        # mm of an outline over which it goes from the other piece's move back to its own


def _run_out(pc, pts, disp, own, taken, theirs):
    """Where pc's outline lies on another piece's line it took that piece's move (taken); beyond, it has its `own`.
    The difference runs out along the rest of that edge, and round the corner along an edge the other piece does
    not have (theirs: the ones it has), so the line has no step in it. disp is changed in place."""
    n = len(pts)
    seg = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)
    add = np.zeros_like(disp)
    for i in np.where(taken)[0]:
        for way in (1, -1):
            edge = pc.edges[i if way > 0 else i - 1]
            j, s, run = (i + way) % n, 0.0, []
            while edge and not taken[j] and len(run) < n:
                k = j if way < 0 else (j - 1) % n             # the segment just walked
                if pc.edges[k] != edge:
                    if not pc.edges[k] or pc.edges[k] in theirs:
                        break
                    edge = pc.edges[k]
                s += seg[k]
                run.append((j, s))
                j = (j + way) % n
            if not run:
                continue
            far = min(RUN_OUT, run[-1][1]) if not taken[j] else run[-1][1] + 1e-9
            for j, s in run:
                if s < far:
                    add[j] += (disp[i] - own[i]) * (0.5 + 0.5 * math.cos(math.pi * s / far))
    for j in np.where(np.abs(add).max(axis=1) > 0)[0]:
        u = _fold_dir(pc, pts[j])
        if u is not None:                                      # (on its fold a point only slides along it)
            add[j] = u * float(add[j] @ u)
    disp += add


def _sync_linings(G, table, user):
    """A lining follows the shell it sits behind, also where its seam is NOT on the shell's
    line: the centre back moved out for the pleat, a neck 10 mm longer for it, a hem that
    covers only part of the shell's, the front lining's seam to the facing. Every lining
    point takes the displacement of the matching point of its twin (_lining_match), so the
    drafted distance between them (pleat, hem difference) is kept exactly. A lining moved by
    hand is left as it was put. table: name -> [drafted points, displacement].
    A lining cut on the fold keeps its fold straight: where the shell moves across it by more
    than 1 mm (a shaped centre back), the lining's pleat takes it up, and a note says so (a
    seam sewn to that lining edge, the collar on the lining's neck, is then that much off).
    Returns the notes; G.design_pleats = {lining: how much its pleat takes up}."""
    names = {pc.name: pc for pc in G.pieces}
    notes = []
    G.design_pleats = {}
    for ln, tws in lining_twins(G).items():
        if ln in user or not any(t in table and np.abs(table[t][1]).max() > 1e-9 for t in tws):
            continue
        L = names[ln]
        if ln not in table:
            _densify(L)
            table[ln] = [np.array(L.seam), np.zeros((len(L.seam), 2))]
        lo, ld = table[ln]
        twins = []
        for t in tws:
            if t not in table:
                _densify(names[t])
                table[t] = [np.array(names[t].seam), np.zeros((len(names[t].seam), 2))]
            twins.append((t, names[t], table[t][0]))
        across = {}
        if getattr(L, "over", None) is not None:                 # its front edge: the edge of the facing that is folded in
            t = tws[0]
            S, so, sd_ = names[t], table[t][0], table[t][1]
            js = [j for j in range(len(so)) if S.edges[j] == "facing edge"]
            to = turned_over(L, so)
            for i in range(len(lo)):
                if js and {L.edges[i - 1], L.edges[i]} & FOLDED_OVER:
                    A, B = to[js], to[[(j + 1) % len(to) for j in js]]
                    AB = B - A
                    u = np.clip(((lo[i] - A) * AB).sum(axis=1) / np.maximum((AB * AB).sum(axis=1), 1e-12), 0.0, 1.0)
                    k = int(np.argmin(np.hypot(*(A + AB * u[:, None] - lo[i]).T)))
                    j = js[k]
                    ld[i] = turned_over(L, (1 - u[k]) * sd_[j] + u[k] * sd_[(j + 1) % len(sd_)], True)
        for i, hit in enumerate(_lining_match(L, lo, twins)):
            if hit is None:
                continue
            tn, j, t = hit
            td = table[tn][1]
            ld[i] = (1 - t) * td[j] + t * td[(j + 1) % len(td)]
            u = _fold_dir(L, lo[i])
            if u is not None:
                off = abs(float(ld[i] @ np.array([-u[1], u[0]])))
                if off > 1.0:
                    e_ = L.edges[i] or L.edges[i - 1]
                    across[e_] = max(across.get(e_, 0.0), off)
                ld[i] = u * float(ld[i] @ u)
        if across:
            G.design_pleats[ln] = max(across.values())
        for e_, off in across.items():
            notes.append("%s is cut on the fold, so it cannot follow the shell's %s there (up to %.0f mm): "
                         "its pleat takes up the difference. To follow it exactly, cut the lining with a "
                         "seam there instead." % (L.ref, e_, off))
    return notes


def seam_pairs(G):
    """{(piece name, edge): [(piece name, edge)]}: edges that must move together.
    1. Edges sewn to each other one to one, from the sewing steps: a group of exactly two
       edges whose drafted lengths agree within 4% (two hems worked in one step are in a
       group together but are not sewn to each other).
    2. The same edge in another layer: two pieces with an edge of the same name drawn on the
       very same line (front and front facing neck, back and back lining armhole, sleeve
       and sleeve lining ...)."""
    return {k: list(v) for k, v in _kept("pairs", G, lambda: _seam_pairs(G)).items()}


def _seam_pairs(G):
    names = {pc.name: pc for pc in G.pieces}
    out = {}
    sewn = {(pc.name, e) for st in G.steps for grp in st["sew"] for pc, e in grp}
    for i, pa in enumerate(G.pieces):
        for pb in G.pieces[i + 1:]:
            for e in pa.edge_names():
                if e in pb.edges and ((pa.name, e) in sewn or (pb.name, e) in sewn) and _same_line(pa, e, pb, e):
                    out.setdefault((pa.name, e), []).append((pb.name, e))
                    out.setdefault((pb.name, e), []).append((pa.name, e))
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            if len(mem) != 2:
                continue
            a, b = mem
            La, Lb = names[a[0]].edge_len(a[1]), names[b[0]].edge_len(b[1])
            if min(La, Lb) < 20 or abs(La - Lb) > 0.04 * max(La, Lb):
                continue
            if b not in out.setdefault(a, []):
                out[a].append(b)
            if a not in out.setdefault(b, []):
                out[b].append(a)
    return out


def _on_run(pc, edge, p):
    """The run of `edge` nearest to p: (run index, run, arc position of p's foot, distance)."""
    best = None
    for k, run in enumerate(pc.edge_runs(edge)):
        acc = 0.0
        for i in range(len(run) - 1):
            a, b = run[i], run[i + 1]
            ab = b - a
            L = math.hypot(*ab)
            t = 0.0 if L < 1e-9 else max(0.0, min(1.0, float((p - a) @ ab) / (L * L)))
            d = math.hypot(*(a + ab * t - p))
            if best is None or d < best[3]:
                best = (k, run, acc + t * L, d)
            acc += L
    return best


def _frame(pc, run, s, L):
    """Unit tangent (along the run) and outward normal of the seam at arc position s."""
    from drafting import point_at, signed_area
    t = point_at(run, min(L, s + 3.0)) - point_at(run, max(0.0, s - 3.0))
    t = t / max(math.hypot(*t), 1e-9)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    return t, sgn * np.array([t[1], -t[0]])


class _Arc:
    """Arc-length positions round a piece's (closed) seam line."""

    def __init__(self, pc):
        self.pts = np.array(pc.seam)
        seg = np.hypot(*(np.roll(self.pts, -1, axis=0) - self.pts).T)
        self.cum = np.concatenate([[0.0], np.cumsum(seg)])
        self.total = float(self.cum[-1])

    def pos(self, p):
        a = self.pts
        ab = np.roll(a, -1, axis=0) - a
        L2 = np.maximum((ab * ab).sum(axis=1), 1e-12)
        t = np.clip(((p - a) * ab).sum(axis=1) / L2, 0.0, 1.0)
        d = np.hypot(*(a + ab * t[:, None] - p).T)
        i = int(np.argmin(d))
        return float(self.cum[i] + t[i] * (self.cum[i + 1] - self.cum[i]))

    def at(self, s):
        s = s % self.total
        i = int(np.searchsorted(self.cum, s, side="right") - 1)
        i = max(0, min(len(self.pts) - 1, i))
        a, b = self.pts[i], self.pts[(i + 1) % len(self.pts)]
        L = self.cum[i + 1] - self.cum[i]
        return a + (b - a) * ((s - self.cum[i]) / L if L > 1e-9 else 0.0)

    def gap(self, s0, s1):
        """Shortest way round from s0 to s1: (distance, +1 forward / -1 backward)."""
        f = (s1 - s0) % self.total
        return (f, 1) if f <= self.total - f else (self.total - f, -1)


def linked_edits(G, edits):
    """The edits that follow from `edits` on the edges they are sewn to (seam_pairs), so both
    sides of a seam move together and still fit: the same place along the partner edge, the
    same reach, the move turned into the partner's own directions (along the seam stays
    along the seam, outward stays outward). Two edges drawn on the very same line (a front
    and its facing, a lining and the facing it joins) get the identical move.
    A point also pulls the edges NEXT to the one it is on, as far as its reach goes round the
    corner; the partners of those edges get a point the same distance beyond their own
    corner, so they bend the same way. Followed on through further seams (front edge ->
    facing -> lining). Call BEFORE the outlines are moved."""
    from drafting import plen, point_at
    names = {pc.name: pc for pc in G.pieces}
    pairs = seam_pairs(G)
    arcs = {}
    arc = lambda pc: arcs.setdefault(pc.name, _Arc(pc))
    out = []
    for src, e0 in enumerate(edits):
        if e0["piece"] not in names:
            continue
        seen = set()
        made = [(e0["piece"], np.array(e0["at"]))]
        queue = [e0]

        def derive(e, pc, edge, opc, oedge, at2, tA, nA, tB, nB, coincide, near):
            # one derived point per place on a piece, whichever route got there first: a
            # second one from another route would move the same stretch of seam twice
            near = max(near, 0.5 * e["r"])
            if any(n_ == opc.name and math.hypot(*(at2 - q)) < near for n_, q in made):
                return
            d = np.array(e["d"])
            d2 = d if coincide else tB * float(d @ tA) + nB * float(d @ nA)
            e2 = {"piece": opc.name, "at": [float(at2[0]), float(at2[1])],
                  "d": [float(d2[0]), float(d2[1])], "r": e["r"], "from": src}
            made.append((opc.name, at2))
            out.append(e2)
            queue.append(e2)

        while queue:
            e = queue.pop(0)
            pc = names[e["piece"]]
            at = np.array(e["at"])
            A = arc(pc)
            sH = A.pos(at)
            on, reach = [], []
            for edge in pc.edge_names():
                if (pc.name, edge) not in pairs:
                    continue
                runs = pc.edge_runs(edge)
                hit = _on_run(pc, edge, at)
                if hit and hit[3] < 1.0:
                    on.append((edge, hit[0], hit[1], hit[2], len(runs)))
                    continue
                for k, run in enumerate(runs):       # reached round a corner?
                    ends = [(A.gap(sH, A.pos(run[0]))[0], 0), (A.gap(sH, A.pos(run[-1]))[0], 1)]
                    a0, end = min(ends)
                    if a0 < 0.9 * e["r"]:
                        reach.append((edge, k, run, a0, end, len(runs)))
            for edge, k, run, s, nruns in on:
                seen.add((pc.name, edge))
                L = plen(run)
                if L < 1e-6:
                    continue
                tA, nA = _frame(pc, run, s, L)
                for oname, oedge in pairs[(pc.name, edge)]:
                    if (oname, oedge) in seen:
                        continue
                    seen.add((oname, oedge))
                    opc = names[oname]
                    oruns = opc.edge_runs(oedge)
                    if not oruns:
                        continue
                    orun = oruns[k] if len(oruns) == nruns else max(oruns, key=plen)
                    Lo = plen(orun)
                    same = (math.hypot(*(run[0] - orun[0])) + math.hypot(*(run[-1] - orun[-1])) <=
                            math.hypot(*(run[0] - orun[-1])) + math.hypot(*(run[-1] - orun[0])))
                    so = (s / L if same else 1 - s / L) * Lo
                    at2 = point_at(orun, so)
                    tB, nB = _frame(opc, orun, so, Lo)
                    derive(e, pc, edge, opc, oedge, at2, tA, nA, tB if same else -tB, nB,
                           math.hypot(*(at2 - at)) < 2.0 and abs(Lo - L) < 2.0, 2.0)
            for edge, k, run, a0, end, nruns in reach:
                L = plen(run)
                if L < 1e-6:
                    continue
                for oname, oedge in pairs[(pc.name, edge)]:
                    if (oname, oedge) in seen:
                        continue
                    seen.add((oname, oedge))
                    opc = names[oname]
                    oruns = opc.edge_runs(oedge)
                    if not oruns:
                        continue
                    orun = oruns[k] if len(oruns) == nruns else max(oruns, key=plen)
                    Lo = plen(orun)
                    same = (math.hypot(*(run[0] - orun[0])) + math.hypot(*(run[-1] - orun[-1])) <=
                            math.hypot(*(run[0] - orun[-1])) + math.hypot(*(run[-1] - orun[0])))
                    oend = end if same else 1 - end
                    C, C2 = run[-1 if end else 0], orun[-1 if oend else 0]
                    # directions at the corner, pointing INTO each edge
                    tA, nA = _frame(pc, run, L if end else 0.0, L)
                    tB, nB = _frame(opc, orun, Lo if oend else 0.0, Lo)
                    tA, tB = (-tA if end else tA), (-tB if oend else tB)
                    B = arc(opc)
                    sC = B.pos(C2)
                    inside = B.pos(point_at(orun, Lo - min(5.0, Lo / 2) if oend else min(5.0, Lo / 2)))
                    away = -B.gap(sC, inside)[1]
                    at2 = B.at(sC + away * a0)
                    derive(e, pc, edge, opc, oedge, at2, tA, nA, tB, nB,
                           math.hypot(*(C - C2)) < 2.0 and abs(Lo - L) < 2.0, max(2.0, 0.5 * e["r"]))
    return out


class Link:
    """One stretch of a seam: arcs `a` of run `ka` of `edge` on `piece`, and the arcs `b` of run `kb` of
    `oedge` on `other` they are sewn to (matched, a rising). same: the two are one line drawn in
    two layers (a front and its facing). cap: a sleeve in its armhole, which follows only when the seam
    moves as a line; let out or taken in, the sleeve is re-drafted to fit instead."""

    def __init__(self, piece, edge, ka, a, other, oedge, kb, b, same=False, shell=True, cap=False):
        o = np.argsort(a)
        self.piece, self.edge, self.ka, self.a = piece, edge, ka, np.asarray(a, float)[o]
        self.other, self.oedge, self.kb, self.b = other, oedge, kb, np.asarray(b, float)[o]
        self.same, self.shell, self.cap = same, shell, cap

    def __repr__(self):
        return "<%s.%s %.0f..%.0f -- %s.%s %.0f..%.0f>" % (self.piece, self.edge, self.a[0], self.a[-1], self.other, self.oedge, self.b[0], self.b[-1])


_KEPT = {}


def _kept(what, G, make):
    """make(), kept for as long as the garment's outlines are the ones it was made for."""
    key = (what, G.key, tuple((pc.name, len(pc.seam), hash(np.asarray(pc.seam, float).tobytes()), hash(tuple(pc.edges))) for pc in G.pieces),
           sum(len(s["sew"]) for s in G.steps))
    if key not in _KEPT:
        while len(_KEPT) > 40:
            del _KEPT[next(iter(_KEPT))]
        _KEPT[key] = make()
    return _KEPT[key]


def seam_links(G):
    """{(piece, edge): [Link]}: everything the edge moves with, from the 3D seam graph (assemble3d):
    every seam between two pieces, stretch by stretch, except where a piece is sewn ON to several
    others and re-drafted to fit (attached_seams); and the same line drawn in another layer.
    Kept for the draft it was made for; a garment with edits keeps the links it was moved by."""
    if getattr(G, "design_links", None) is not None:
        return G.design_links
    return _kept("links", G, lambda: _seam_links(G))


def _seam_links(G):
    import assemble3d
    from drafting import plen
    names = {pc.name: pc for pc in G.pieces}
    out, seen = {}, set()

    def add(L):
        k = (L.piece, L.edge, L.ka, round(L.a[0]), round(L.a[-1]), L.other, L.oedge, L.kb, round(L.b[0]), round(L.b[-1]))
        if k not in seen and L.a[-1] - L.a[0] > 5.0:
            seen.add(k)
            out.setdefault((L.piece, L.edge), []).append(L)
    for (pa, ea), (pb, eb) in layer_pairs(G):
        if _neighbours(pa, pb):
            continue
        ra, rb = (max(names[n].edge_runs(e), key=plen) for n, e in ((pa, ea), (pb, eb)))
        ka, kb = (next(i for i, r in enumerate(names[n].edge_runs(e)) if plen(r) == plen(q)) for n, e, q in ((pa, ea, ra), (pb, eb, rb)))
        La, Lb = plen(ra), plen(rb)
        turned = math.hypot(*(ra[0] - rb[0])) > math.hypot(*(ra[0] - rb[-1]))
        b = [Lb, 0.0] if turned else [0.0, Lb]
        add(Link(pa, ea, ka, [0.0, La], pb, eb, kb, b, same=True))
        add(Link(pb, eb, kb, b, pa, ea, ka, [0.0, La], same=True))
    lens = {(pc.name, e): pc.edge_len(e) for pc in G.pieces for e in pc.edge_names()}
    on = set()
    for att, oth, _, _ in attached_seams(G, lens, True):
        on |= {(att, x) for x in oth} | {(x, att) for x in oth}
    lined = lambda pc: {c[0] for c in pc.cuts} <= {"lining"}
    for sm in assemble3d.seam_graph(G).seams:
        A, B = sm.sides
        pa, pb = A.run.inst.piece, B.run.inst.piece
        ea, eb = (pa.name, A.run.name), (pb.name, B.run.name)
        cap = "cap" in (ea[1], eb[1])
        if ea == eb or ((ea, eb) in on and not cap) or not (BODY_EDGES & set(pa.edges) and BODY_EDGES & set(pb.edges)):
            continue                          # (a collar is re-drafted to its neckline, a band or cuff stays straight;
                                              # a seam of a piece to its own mirror copy needs no link, a sleeve's underarm does)
        u = sorted({0.0, A.length} | {A.length * k / 4 for k in (1, 2, 3)} | {float(p[0]) for p in sm.points})
        v = np.interp(u, [p[0] for p in sm.points], [p[1] for p in sm.points])
        got = []
        for side, pc, ws in ((A, pa, u), (B, pb, v)):
            hits = [_on_run(pc, side.run.name, _where_drafted(side.run.inst, side.at(w))) for w in ws]
            k = max(set(h[0] for h in hits), key=[h[0] for h in hits].count)
            got.append((k, [(h[2] if h[0] == k and h[3] < 2.0 else None) for h in hits]))
        ok = [i for i in range(len(u)) if got[0][1][i] is not None and got[1][1][i] is not None]
        if len(ok) < 2:
            continue
        a, b = [got[0][1][i] for i in ok], [got[1][1][i] for i in ok]
        if max(a) - min(a) < 5 or max(b) - min(b) < 5:
            continue
        shell = not lined(pa) and not lined(pb)
        add(Link(ea[0], ea[1], got[0][0], a, eb[0], eb[1], got[1][0], b, shell=shell, cap=cap))
        add(Link(eb[0], eb[1], got[1][0], b, ea[0], ea[1], got[0][0], a, shell=shell, cap=cap))
    return out


def _where_drafted(inst, p):
    """A point of an instance on the piece as drafted: a mirrored copy turned back, the second half of
    a whole piece folded over."""
    import assemble3d
    if inst.whole:
        a, b = (np.asarray(q, float) for q in inst.piece.fold[0])
        n = np.array([-(b - a)[1], (b - a)[0]])
        own = float((np.mean(np.asarray(inst.piece.seam, float), axis=0) - a) @ n)
        return p if float((np.asarray(p, float) - a) @ n) * own >= 0 else assemble3d._reflect([p], a, b)[0]
    if inst.mirrored:
        x = inst.outline[:, 0]
        return np.array([x.min() + x.max() - p[0], p[1]])
    return np.asarray(p, float)


def followed(G, edits):
    """linked_edits for the edits that say how they move (see move, above): the points that go with each,
    on every edge its edge is sewn to (seam_links), found through the seam's own match points."""
    from drafting import plen, point_at
    names, links, arcs, out = {pc.name: pc for pc in G.pieces}, seam_links(G), {}, []
    arc = lambda pc: arcs.setdefault(pc.name, _Arc(pc))
    for src, e0 in edits:
        if e0["piece"] not in names:
            continue
        line = e0.get("move") == "line"
        made, queue = [(e0["piece"], np.array(e0["at"]), 0.0)], [dict(e0)]
        while queue:
            e = queue.pop(0)
            pc, at = names[e["piece"]], np.array(e["at"], float)
            here, near = [], []
            for (pn, edge), ls in links.items():
                if pn != pc.name:
                    continue
                for L in ls:
                    if L.cap and not (line and L.shell):
                        continue                      # (re-drafted to fit: refit_attached; a lining's sleeve follows its shell)
                    run = pc.edge_runs(edge)[L.ka]
                    hit = _on_run_k(run, at)
                    if hit[1] < 1.0 and L.a[0] - 0.5 <= hit[0] <= L.a[-1] + 0.5:
                        here.append((L, run, hit[0]))
                        continue
                    A = arc(pc)
                    a0, end = min((A.gap(A.pos(at), A.pos(point_at(run, L.a[i])))[0], i) for i in (0, -1))
                    if a0 + e.get("tail", 0.0) < 0.95 * e["r"]:
                        near.append((L, run, a0, end))
            # a yoke seam that a pull at the side or armhole reaches slides along: what is beside it there (the jeans'
            # front, a sleeve) is one line over both pieces and could not follow a yoke and a back that both grow
            corner = any(L.edge != "yoke seam" for L, _, _ in here)
            for L, run, s in here:                   # (s: the arc along this edge)
                orun = names[L.other].edge_runs(L.oedge)[L.kb]
                at2 = point_at(orun, float(np.interp(s, L.a, L.b)))
                _follow_to(e, L, at2, line or (corner and L.edge == "yoke seam"), made, queue, out, src, e.get("tail", 0.0), pc, names[L.other], arc)
            if not any(L.cap for L, _, _ in here):           # (a pull at a side or underarm seam leaves the sleeve's seam as it is)
                near = [q for q in near if not q[0].cap]
            for L, run, a0, end in sorted(near, key=lambda q: q[2]):
                # the seam starts (or ends) a0 round the corner: what the pull still does there, its
                # partner's end does too, and it goes on fading from there on both pieces
                orun = names[L.other].edge_runs(L.oedge)[L.kb]
                _follow_to(e, L, point_at(orun, L.b[end]), line or L.edge == "yoke seam", made, queue, out, src, a0 + e.get("tail", 0.0), pc, names[L.other], arc)
    return out


def _on_run_k(run, p):
    """(arc, distance) of p's foot on one run."""
    q = np.asarray(run, float)
    a, ab = q[:-1], q[1:] - q[:-1]
    L2 = np.maximum((ab * ab).sum(1), 1e-12)
    t = np.clip(((p - a) * ab).sum(1) / L2, 0, 1)
    d = np.hypot(*(a + ab * t[:, None] - p).T)
    i = int(np.argmin(d))
    cum = np.concatenate([[0.0], np.cumsum(np.sqrt(L2))])
    return float(cum[i] + t[i] * (cum[i + 1] - cum[i])), float(d[i])


FIELD_STEP = 8.0      # mm along a seam between the places a move is carried over at


def _frames(pc, run, s):
    """_frame at many arcs s of a run: unit tangents and outward normals."""
    from drafting import signed_area
    q = np.asarray(run, float)
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(q, axis=0).T))])
    at = lambda v: np.c_[np.interp(v, cum, q[:, 0]), np.interp(v, cum, q[:, 1])]
    t = at(np.minimum(cum[-1], s + 3.0)) - at(np.maximum(0.0, s - 3.0))
    t = t / np.maximum(np.hypot(*t.T), 1e-9)[:, None]
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    return t, sgn * np.c_[t[:, 1], -t[:, 0]]


def _follow_to(e, L, at2, line, made, queue, out, src, tail, pc, opc, arc):
    """One point on the other side of a link, unless a point already moves that stretch: one close by, or one
    that moves this very place at least as much (the pull came by another seam first). pc, opc: the pieces, arc(piece):
    its _Arc. The move is carried over place by place, in the seam's own directions there ("field"): a curved seam
    turns, and the partner's turns otherwise."""
    from drafting import point_at
    A, B = arc(pc), arc(opc)
    if any(n == L.other and (math.hypot(*(at2 - q)) < 0.5 * e["r"] or B.gap(B.pos(q), B.pos(at2))[0] + t <= tail + 0.1 * e["r"])
           for n, q, t in made):
        return
    run, orun = pc.edge_runs(L.edge)[L.ka], opc.edge_runs(L.oedge)[L.kb]
    s = np.linspace(L.a[0], L.a[-1], max(2, int((L.a[-1] - L.a[0]) / FIELD_STEP) + 1))
    so = np.interp(s, L.a, L.b)
    way = 1.0 if L.b[-1] >= L.b[0] else -1.0
    # (where these stretches lie on the whole outlines, and which way round they go)
    place = lambda C, r, a: (C.pos(point_at(r, a[0])), 1.0 if C.gap(C.pos(point_at(r, a[0])), C.pos(point_at(r, a[0] + (a[-1] - a[0]) * 0.02)))[1] > 0 else -1.0)
    p, w = place(A, run, s)
    D = _carried(e, np.mod(p + w * (s - s[0]), A.total), A.total)
    if not L.same:                           # along the seam stays along it; outward stays outward when the
        turn = -1.0 if line and L.shell else 1.0      # garment is let out, and turns inward when the line moves
        # (a sleeve crosses the shoulder seam: along its cap is toward the back on one side of it and toward the
        # front on the other, so the armhole takes only what goes across it)
        (tA, nA), (tB, nB) = _frames(pc, run, s), _frames(opc, orun, so)
        D = way * tB * ((D * tA).sum(1) * (0.0 if L.cap and L.edge == "cap" else 1.0))[:, None] + turn * nB * (D * nA).sum(1)[:, None]
    p, w = place(B, orun, so)
    far = np.abs(so - so[0])
    if w < 0:
        p, far, D = float(np.mod(p - far[-1], B.total)), far[-1] - far[::-1], D[::-1]
    e2 = {"piece": L.other, "at": [float(at2[0]), float(at2[1])], "r": e["r"], "from": src, "tail": float(tail), "field": (p, far, D)}
    e2["d"] = [float(v) for v in _carried(e2, [B.pos(at2)], B.total)[0]]
    made.append((L.other, at2, float(tail)))
    out.append(e2)
    queue.append(e2)


def attached_seams(G, L, wide=False):
    """Seams of three or more edges where ONE piece is sewn on to several others: a sleeve
    cap into the front + back armhole, a collar / neckband / hood onto the neckline, a
    waistband onto the front + back waist. L = {(piece, edge): drafted length}.
    -> [(attached (piece, edge), [the edges it is sewn to], step number, 'add' | 'ratio')]
    'add': the drafted difference is kept: ease (sleeve cap = armhole + 10), a front that goes on past the collar's end, the
    corner of a jeans front that the pocket's side piece fills in;
    'ratio': the drafted proportion is kept, for a band that is stretched on (a T-shirt neckband = 85% of the neckline).
    wide: also a rib band of 80% or less (a sweatshirt's; edits with "move" only, see above)."""
    from drafting import plen
    names = {pc.name: pc for pc in G.pieces}

    def once(k):
        # a folded band has the seam edge twice (both long edges): it is sewn on once
        runs = names[k[0]].edge_runs(k[1])
        ls = [plen(r_) for r_ in runs]
        same = len(ls) > 1 and max(ls) - min(ls) < 0.05 * max(ls)
        return L[k] / (len(ls) if same else 1)
    out, seen = [], set()
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            if len(mem) < 3 or tuple(sorted(mem)) in seen:
                continue
            seen.add(tuple(sorted(mem)))
            best = None
            for k in mem:
                oth = [x for x in mem if x != k]
                tot = sum(L[x] for x in oth)
                r = abs(once(k) - tot) / max(once(k), 1.0)
                if r < (0.35 if wide and "BAND" in k[0] else 0.2) and (best is None or r < best[0]):
                    best = (r, k, oth)
            if best:
                stretched = "BAND" in best[1][0] and "WAISTBAND" not in best[1][0]
                out.append((best[1], best[2], st["n"], "ratio" if best[0] >= 0.08 and stretched else "add"))
    return out


def pocket_corner(G, drafted=False):
    """How much of a trouser waist the pocket's side piece fills in, where the front's corner is cut off for a slant or scoop pocket:
    from the side seam to the front's own waist edge. The waistband is sewn along it too. 0 without such a pocket."""
    from finished import Pieces
    T = Pieces(G, drafted)
    fr, side = T.get("FRONT"), T.get("POCKET SIDE PIECE")
    if fr is None or side is None or "pocket opening" not in fr.edges or not {"waist", "side"} <= set(side.edges):
        return 0.0
    S, Q = T.S(fr), T.S(side)
    corner = [S[i] for i in set(T.points(fr, "waist")) & set(T.points(fr, "pocket opening"))]
    end = [Q[i] for i in set(T.points(side, "waist")) & set(T.points(side, "side"))]
    return float(math.hypot(*(corner[0] - end[0]))) if corner and end else 0.0


BODY_EDGES = {"side", "armhole", "shoulder", "inseam", "hem", "panel seam", "cap", "crotch", "seat seam"}


NARROW = 0.85         # a sleeve whose armhole got too small for it gets at most this much narrower at the top


def _refit(pc, edge, target=None, k=None, band=False, narrow=False):
    """Re-shape a piece so its `edge` is `target` mm long (or by a given factor k).
    A sleeve's cap: the cap is made taller or flatter, the way it is drafted (the sleeve
    keeps its length and width, the underarm point moves). Anything else (collar, stand,
    neckband, hood, waistband): the piece is stretched along that edge, away from its
    fold / centre-back end. Marks, notches and the grain line ride along. band: a hem band is one too, though its ends
    are called sides. narrow: where the flattest cap is still too long the sleeve gets narrower at the top. Returns k
    (with that: (k, how much narrower))."""
    from drafting import plen
    runs = pc.edge_runs(edge)
    if not runs:
        return None
    run = max(runs, key=plen)
    if edge == "cap" and "hem" in pc.edges and len(runs) == 1:
        y0 = min(q[1] for q in run)
        ch = (run[0][1] + run[-1][1]) / 2
        sl = max(q[1] for r_ in pc.edge_runs("hem") for q in r_)
        if ch - y0 < 5 or sl - ch < 5:
            return None

        mid = (run[0][0] + run[-1][0]) / 2

        def fn(k_):
            ky, kx = k_ if isinstance(k_, tuple) else (k_, 1.0)

            def f(q):
                q = np.asarray(q, float)
                if q[1] <= ch:
                    return np.array([q[0] + (kx - 1) * (q[0] - mid), y0 + ky * (q[1] - y0)])
                w = max(0.0, sl - q[1]) / (sl - ch)
                return np.array([q[0] + (kx - 1) * (q[0] - mid) * w, q[1] + (ky - 1) * (ch - y0) * w])
            return f
    else:
        # only pieces that are a band along that seam may be stretched: never a body piece
        if BODY_EDGES & set(pc.edges) and not (band and "BAND" in pc.name):
            return None
        a, b = run[0], run[-1]
        if _fold_dir(pc, b) is not None and _fold_dir(pc, a) is None:
            a, b = b, a
        u = (b - a) / max(math.hypot(*(b - a)), 1e-9)

        def fn(k_):
            return lambda q: np.asarray(q, float) + u * ((k_ - 1) * float((np.asarray(q, float) - a) @ u))
    length = lambda k_: sum(plen([fn(k_)(q) for q in r_]) for r_ in runs)
    if k is None:
        lo, hi, of = 0.5, 2.0, lambda v: v
        if narrow and edge == "cap" and length((lo, NARROW)) <= target < length(lo):
            lo, hi, of = NARROW, 1.0, lambda v, ky=lo: (ky, v)
        elif not (length(lo) <= target <= length(hi)):
            return None
        for _ in range(40):
            k = (lo + hi) / 2
            if length(of(k)) < target:
                lo = k
            else:
                hi = k
        k = of(k)
    if not hasattr(pc, "seam0"):
        pc.seam0 = [np.array(q) for q in pc.seam]      # as drafted, same indices (designer.py)
    pc.transform(fn(k))
    pc.refitted = True
    return k


def fold_axis(pc, S):
    """(a point, the direction) of the line a band is folded on lengthwise, its one half on the other, or None. S: its outline."""
    S = np.asarray(S, float)
    for pts, st in pc.lines:
        if st != "fold" or len(pts) != 2:
            continue
        a, b = (np.asarray(q, float) for q in pts)
        L = math.hypot(*(b - a))
        if L < 20.0:
            continue
        u = (b - a) / L
        M = a + 2 * ((S - a) @ u)[:, None] * u - (S - a)              # (every point on the other side of the line)
        A, AB = S, np.roll(S, -1, axis=0) - S
        t = np.clip(((M[:, None] - A) * AB).sum(2) / np.maximum((AB * AB).sum(1), 1e-12), 0.0, 1.0)
        if np.hypot(*(A + t[..., None] * AB - M[:, None]).transpose(2, 0, 1)).min(1).max() < 0.6:
            return a, u
    return None


BAND_LEAST = 10.0             # mm: a folded band is not pulled narrower than this (folded, between fold and stitching line)


def _both_halves(pc, orig, disp, pulled=True):
    """The moves of a folded band's outline, done on both sides of its fold: pulled wider it is so twice, or its raw edges would not meet
    when it is folded. Pulled narrower it stops at BAND_LEAST. pulled: a band was pulled by hand, so what each long edge was pulled counts
    for both; otherwise moves that already are the same on both sides are left as they are."""
    axis = fold_axis(pc, orig) if np.abs(disp).max() > 1e-9 else None
    if axis is None:
        return disp
    a, u = axis
    v = np.array([-u[1], u[0]])
    M = a + 2 * ((orig - a) @ u)[:, None] * u - (orig - a)
    A, AB = orig, np.roll(orig, -1, axis=0) - orig
    t = np.clip(((M[:, None] - A) * AB).sum(2) / np.maximum((AB * AB).sum(1), 1e-12), 0.0, 1.0)
    k = np.hypot(*(A + t[..., None] * AB - M[:, None]).transpose(2, 0, 1)).argmin(1)
    w = t[np.arange(len(k)), k][:, None]
    other = (1 - w) * disp[k] + w * np.roll(disp, -1, axis=0)[k]
    pick = lambda p, q: np.where(np.abs(p) >= np.abs(q), p, q)
    out, s = disp @ v, (orig - a) @ v
    if pulled or np.abs(out + other @ v).max() > 0.05:
        out = out - other @ v
    rim = np.abs(s) > np.abs(s).max() - 1.0                       # (its long edges, and how far they come in)
    room, comes = max(float(np.abs(s).max()) - BAND_LEAST, 0.0), float((-out * np.sign(s))[rim].max())
    if comes > room:
        out = out * room / comes
    return pick(disp @ u, other @ u)[:, None] * u + out[:, None] * v


def refit_attached(G, before, pairs, layers=(), wide=False, slack=0.5):
    """After the outlines moved: every sewn-on piece (attached_seams) whose seam no longer
    fits is re-shaped to the new length, and what is sewn to IT one to one follows (the
    collar on a re-fitted collar stand; the other waistband half). slack: how much more or less ease (mm)
    a sleeve cap may have before it is re-drafted. -> info lines."""
    names = {pc.name: pc for pc in G.pieces}
    L = lambda k: names[k[0]].edge_len(k[1])
    info, done = [], set()
    two = {}                      # every seam of exactly two edges, whatever their lengths
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            if len(mem) == 2:
                two.setdefault(mem[0], []).append(mem[1])
                two.setdefault(mem[1], []).append(mem[0])

    def follow(pc, lens0, k):
        # the one-to-one partners of the piece's edges, and its LEFT / RIGHT twin
        for e in pc.edge_names():
            dl = pc.edge_len(e) - lens0[e]
            if abs(dl) < 0.5:
                continue
            for oname, oedge in list(dict.fromkeys(pairs.get((pc.name, e), []) + two.get((pc.name, e), []))):
                if oname in done or oname == pc.name:
                    continue
                opc = names[oname]
                l0 = {x: opc.edge_len(x) for x in opc.edge_names()}
                # (a band pulled longer and fitted again was never longer for its partner, unless that was pulled along with it)
                own, pull = l0[oedge] - before[(oname, oedge)], lens0[e] - before[(pc.name, e)]
                if abs(pull) >= 0.5 and abs(own - pull) >= 0.5:
                    dl = pc.edge_len(e) - before[(pc.name, e)]
                    if abs(dl) < 0.5:
                        continue
                # same length: keep the difference (ease), and the lap that the other half of a waistband has more; a collar on
                # PART of its stand's top edge: keep the proportion
                close = abs(l0[oedge] - lens0[e]) <= 0.04 * max(l0[oedge], lens0[e]) or \
                    oname in (pc.name.replace("LEFT", "RIGHT"), pc.name.replace("RIGHT", "LEFT"))
                k2 = _refit(opc, oedge, target=l0[oedge] + dl if close else l0[oedge] * pc.edge_len(e) / lens0[e])
                if k2 is not None:
                    done.add(oname)
                    info.append("%s %s re-drafted to %.0f mm (was %.0f) to fit %s" % (
                        opc.ref, oedge, opc.edge_len(oedge), l0[oedge], pc.ref))
                    follow(opc, l0, k2)
        for a_, b_ in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")):
            twin = names.get(pc.name.replace(a_, b_)) if a_ in pc.name else None
            if twin is not None and twin.name not in done:
                done.add(twin.name)
                e = next((x for x in twin.edge_names() if abs(pc.edge_len(x) - lens0.get(x, 0)) >= 0.5
                          and x in lens0), None)
                # (a half with a lap at its end is as much longer as the other, not in proportion; and as much as it was drafted
                # longer: what the first half was pulled and fitted back by is not the second one's to follow)
                if e is not None:
                    t = before[(twin.name, e)] + pc.edge_len(e) - before[(pc.name, e)]
                    if abs(t - twin.edge_len(e)) >= 0.5 and _refit(twin, e, target=t) is not None:
                        info.append("%s re-drafted the same way" % twin.ref)

    seams = attached_seams(G, before, wide)
    inner = lambda oth: sum(("LINING" in x[0]) or ("FACING" in x[0]) for x in oth)
    for att, oth, n, mode in seams:
        pc = names[att[0]]
        if pc.name in done:
            continue
        if getattr(pc, "flat", None):                                 # a flat collar is laid on the new neckline
            if any(abs(L(x) - before[x]) >= 0.5 for x in oth):
                import flat_collar
                flat_collar.follow(G, pc)
                done.add(pc.name)
                info.append("%s re-drafted along the new neckline, %.0f mm (was %.0f)" % (pc.ref, L(att), before[att]))
            continue
        # a collar sewn to the coat AND to the facing / lining unit is fitted to the coat
        if any(a2 == att and inner(o2) < inner(oth) for a2, o2, _, _ in seams):
            continue
        tot0, tot1 = sum(before[x] for x in oth), sum(L(x) for x in oth)
        if att[0].startswith("WAISTBAND"):
            tot0, tot1 = tot0 + pocket_corner(G, True), tot1 + pocket_corner(G)
        target = before[att] + (tot1 - tot0) if mode == "add" else before[att] * tot1 / max(tot0, 1e-9)
        if abs(target - L(att)) < (slack if att[1] == "cap" else 0.5):
            continue
        l0 = {x: pc.edge_len(x) for x in pc.edge_names()}
        across = lambda: math.hypot(*(np.asarray(pc.edge_runs("cap")[0][-1]) - pc.edge_runs("cap")[0][0])) if att[1] == "cap" else 0.0
        w0 = across()
        k = _refit(pc, att[1], target=target, band=wide, narrow=wide)
        if k is None:
            continue
        done.add(pc.name)
        if isinstance(k, tuple) and w0 - across() >= 3.0:
            G.design_narrow.append("%s is now %.0f mm narrower at the top (%.0f mm across under the arm): its armhole got too small for "
                                   "the width it had. Check that against the arm." % (pc.ref, w0 - across(), across()))
        info.append("%s %s re-drafted to %.0f mm (was %.0f) to fit %s (step %d)" % (
            pc.ref, att[1], L(att), l0[att[1]], " + ".join("%s %s" % (names[x[0]].ref, x[1]) for x in oth), n))
        for a_, b_ in layers:               # its twin in another layer (hood lining, sleeve lining)
            tw = b_ if a_ == att else (a_ if b_ == att else None)
            if tw is not None and tw[0] not in done and _refit(names[tw[0]], tw[1], k=k) is not None:
                done.add(tw[0])
                info.append("%s re-drafted the same way" % names[tw[0]].ref)
        follow(pc, l0, k)
    return info


def _length_now(pc, run0, a0, a1):
    """How long the stretch from arc a0 to a1 of a drafted run is on the piece as it is now (its outline
    points keep their order: seam0 as drafted, seam now)."""
    from drafting import point_at
    if not hasattr(pc, "seam0") or len(pc.seam0) != len(pc.seam):
        return abs(a1 - a0)
    S0, S1 = np.asarray(pc.seam0, float), np.asarray(pc.seam, float)
    A, AB = S0, np.roll(S0, -1, axis=0) - S0
    L2 = np.maximum((AB * AB).sum(1), 1e-12)
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(*(np.roll(S1, -1, axis=0) - S1).T))])

    def pos(p):
        t = np.clip(((p - A) * AB).sum(1) / L2, 0, 1)
        i = int(np.argmin(np.hypot(*(A + AB * t[:, None] - p).T)))
        return cum[i] + t[i] * (cum[i + 1] - cum[i])
    # a hair inside each end, so a corner is not taken for its neighbour's (no more: an edge pulled longer has all of
    # it in the last bit of outline, and that may be short)
    e = min(0.005, abs(a1 - a0) / 10)
    x, y, m = (pos(point_at(run0, a)) for a in (a0 + math.copysign(e, a1 - a0), a1 - math.copysign(e, a1 - a0), (a0 + a1) / 2))
    way = abs(y - x)
    return way if min(x, y) <= m <= max(x, y) else cum[-1] - way


def seam_fit(G, links, runs0):
    """[(Link, how much longer its first side has become against the other)] over every seam of links.
    runs0: {(piece, edge): its runs as drafted}."""
    names, out, seen = {pc.name: pc for pc in G.pieces}, [], set()
    slid = getattr(G, "design_slid", {})
    if slid:
        from edges import link_key
    for ls in links.values():
        for L in ls:
            if L.same or L.cap or (L.other, L.oedge, L.piece, L.edge, round(L.b.min())) in seen:
                continue
            seen.add((L.piece, L.edge, L.other, L.oedge, round(L.a.min())))
            a = _length_now(names[L.piece], runs0[(L.piece, L.edge)][L.ka], L.a[0], L.a[-1]) - (L.a[-1] - L.a[0])
            b = _length_now(names[L.other], runs0[(L.other, L.oedge)][L.kb], L.b[0], L.b[-1]) - abs(L.b[-1] - L.b[0])
            if slid:                                         # (what a yoke seam or a pocket's mouth passed on: edges.py)
                a, b = a - slid.get(link_key(L), 0.0), b - slid.get(link_key(L, True), 0.0)
            out.append((L, a - b))
    return out


def cap_notches(G, links, runs0):
    """The notches of a sleeve's cap that meet one of the armhole (same letter), as drafted:
    [(Link, notch on the cap, its arc, notch on the armhole, its arc, which end of the Link is at the underarm)]."""
    names, out = {pc.name: pc for pc in G.pieces}, []
    for (name, edge), ls in links.items():
        if edge != "cap":
            continue
        order = sorted((L for L in ls if L.cap and L.oedge == "armhole"), key=lambda L: (L.ka, L.a[0]))
        tops = {A.ka: A.a[-1] for A, B in zip(order, order[1:]) if A.ka == B.ka and _neighbours(A.other, B.other)}
        for L in order:
            if L.ka not in tops:                               # (an under sleeve: it has no shoulder point)
                continue
            for i, q in enumerate(names[name].notches):
                s, off = _on_run_k(runs0[(name, edge)][L.ka], q[0])
                if not q[1] or off > 1.0 or not L.a[0] + 1.0 < s < L.a[-1] - 1.0:
                    continue
                for j, q2 in enumerate(names[L.other].notches):
                    s2, off2 = _on_run_k(runs0[(L.other, L.oedge)][L.kb], q2[0])
                    if q2[1] == q[1] and off2 <= 1.0 and L.b.min() - 1.0 <= s2 <= L.b.max() + 1.0:
                        out.append((L, i, s, j, s2, 0 if (L.a[0] + L.a[-1]) / 2 < tops[L.ka] else -1))
    return out


def meet_armhole(G, met, runs0):
    """The cap's notches (cap_notches) put back as far from the underarm as the armhole's are now, plus what they were
    drafted to differ: the ease stays between the notches. -> info lines."""
    from drafting import plen, point_at
    names, moved = {pc.name: pc for pc in G.pieces}, {}
    for L, i, s, j, s2, end in met:
        pc, o = names[L.piece], names[L.other]
        if i >= len(pc.notches) or j >= len(o.notches) or pc.notches[i][1] != o.notches[j][1]:
            continue
        c = _length_now(pc, runs0[(L.piece, L.edge)][L.ka], L.a[end], s) - abs(s - L.a[end])
        h = _length_now(o, runs0[(L.other, L.oedge)][L.kb], L.b[end], s2) - abs(s2 - L.b[end])
        if abs(h - c) < 0.5:
            continue
        run = pc.edge_runs(L.edge)[L.ka]
        at = _on_run_k(run, pc.notches[i][0])[0] + (h - c) * (1 if end == 0 else -1)
        pc.notches[i] = (point_at(run, min(max(at, 1.0), plen(run) - 1.0)),) + tuple(pc.notches[i][1:])
        pc.edited = True
        if abs(h - c) >= 1.5:
            moved.setdefault(pc.ref, []).append(pc.notches[i][1])
    return ["%s: notch %s moved along the cap to meet the armhole's" % (r, " and ".join(sorted(set(v)))) for r, v in moved.items()]


def meet_shoulder(G, links, runs0):
    """The notch on a sleeve's cap that meets the shoulder seam moves along the cap when front and back armhole have
    changed by different amounts (a shoulder seam moved forward): each half keeps the ease it was drafted with.
    -> info lines."""
    from drafting import plen, point_at
    names, info = {pc.name: pc for pc in G.pieces}, []
    for (name, edge), ls in links.items():
        if edge != "cap":
            continue
        pc, order = names[name], sorted((L for L in ls if L.cap and L.oedge == "armhole"), key=lambda L: L.a[0])
        for A, B in zip(order, order[1:]):
            if A.ka != B.ka or not _neighbours(A.other, B.other):
                continue
            run0 = runs0[(name, edge)][A.ka]
            now = _drafted_place(pc, point_at(run0, A.a[-1]))
            near = [(float(np.hypot(*(np.asarray(q[0], float) - now))), k) for k, q in enumerate(pc.notches)]
            if not near or min(near)[0] > 6.0:
                continue
            k = min(near)[1]
            more = []                                          # how much longer each half of the cap became against its armhole
            for L in (A, B):
                c = _length_now(pc, run0, L.a[0], L.a[-1]) - (L.a[-1] - L.a[0])
                h = _length_now(names[L.other], runs0[(L.other, L.oedge)][L.kb], L.b[0], L.b[-1]) - abs(L.b[-1] - L.b[0])
                more.append(c - h)
            by = (more[1] - more[0]) / 2                       # (+: toward B)
            if abs(by) < 0.5:
                continue
            run = pc.edge_runs(edge)[A.ka]
            s = _on_run_k(run, pc.notches[k][0])[0] + by
            pc.notches[k] = (point_at(run, min(max(s, 1.0), plen(run) - 1.0)),) + tuple(pc.notches[k][1:])
            to = (B if by > 0 else A).other
            info.append("%s: the notch %s for the shoulder seam moved %.0f mm toward the %s" % (
                pc.ref, pc.notches[k][1], abs(by), "front" if "FRONT" in to else "back"))
            pc.edited = True
    return info


def _drafted_place(pc, p):
    """Where a place on pc's drafted outline is now."""
    if not hasattr(pc, "seam0") or len(pc.seam0) != len(pc.seam):
        return np.asarray(p, float)
    S0, S1 = np.asarray(pc.seam0, float), np.asarray(pc.seam, float)
    AB = np.roll(S0, -1, axis=0) - S0
    t = np.clip(((p - S0) * AB).sum(1) / np.maximum((AB * AB).sum(1), 1e-12), 0, 1)
    i = int(np.argmin(np.hypot(*(S0 + AB * t[:, None] - p).T)))
    return S1[i] + (S1[(i + 1) % len(S1)] - S1[i]) * t[i]


def refit_two_piece(G, before):
    """A top and an under sleeve whose armhole changed: both caps are made taller or flatter by the same
    factor until together they are as much longer (or shorter) as the armhole. -> info lines."""
    from drafting import plen
    names = {pc.name: pc for pc in G.pieces}
    info = []
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            caps, holes = [k for k in mem if k[1] == "cap"], [k for k in mem if k[1] == "armhole"]
            if len(caps) != 2 or not holes:
                continue
            L = lambda ks: sum(names[n].edge_len(e) for n, e in ks)
            want = sum(before[k] for k in caps) + L(holes) - sum(before[k] for k in holes)
            if abs(want - L(caps)) < 0.5:
                continue
            pcs = [names[n] for n, _ in caps]
            runs = [max(pc.edge_runs("cap"), key=plen) for pc in pcs]
            y0 = min(q[1] for r in runs for q in r)
            ch = max(q[1] for r in runs for q in (r[0], r[-1]))
            sl = max(q[1] for pc in pcs for r in pc.edge_runs("hem") for q in r)

            def fn(k):
                return lambda q: np.array([q[0], y0 + k * (q[1] - y0) if q[1] <= ch else
                                           q[1] + (k - 1) * (ch - y0) * max(0.0, sl - q[1]) / (sl - ch)])
            length = lambda k: sum(plen([fn(k)(np.asarray(q, float)) for q in r]) for r in runs)
            lo, hi = 0.5, 2.0
            if not length(lo) <= want <= length(hi):
                continue
            for _ in range(40):
                k = (lo + hi) / 2
                lo, hi = (k, hi) if length(k) < want else (lo, k)
            for pc in pcs:
                if not hasattr(pc, "seam0"):
                    pc.seam0 = [np.array(q) for q in pc.seam]
                pc.transform(fn(k))
                pc.refitted = True
            info.append("%s caps re-drafted to %.0f mm together (were %.0f) to fit the armhole (step %d)" % (
                " + ".join(pc.ref for pc in pcs), L(caps), sum(before[k_] for k_ in caps), st["n"]))
    return info


def meet_bands(G, before, runs0, wide=False):
    """The notches of a collar, hood or waistband that meet the shoulder or side seam. A band is made longer or shorter all along
    (refit_attached), the body where it was pulled: each such notch is put back as far from its end as the seam is there now. One close to an
    end (the centre front, before a lap) keeps its distance from it. -> info lines."""
    from drafting import plen, point_at
    from finished import Pieces
    names, moved = {pc.name: pc for pc in G.pieces}, {}
    was, now = Pieces(G, True), Pieces(G, False)

    def sewn(T, k):
        pc = names[k[0]]
        w = getattr(pc, "pleat", None)
        return T.long(pc, k[1]) - now.darts(pc, k[1]) - (w[1] if w and k[1] == "waist" else 0.0)       # (the lines are where they are now)

    def shift(pc, i, by_run, s):
        p, letter, double = pc.notches[i]
        q = point_at(by_run, min(max(s, 0.0), plen(by_run)))
        off = q - np.asarray(p, float)
        if math.hypot(*off) < 0.3:
            return 0.0
        pc.notches[i] = (q, letter, double)
        pc.texts = [((np.asarray(t[0], float) + off,) + tuple(t[1:])) if t[1] in ("SIDE", "CF", "CB") and math.hypot(*(np.asarray(t[0], float) - p)) < 35.0 else t
                    for t in pc.texts]
        pc.edited = True
        if math.hypot(*off) >= 1.5:
            moved.setdefault(pc.ref, []).append(letter)
        return float(math.hypot(*off))

    def ends(run, s):
        return s, plen(run) - s

    def quarters(oth):
        """The mark on a neckline that meets the middle of its stretched band (Q): half of the neckline from the centre front."""
        half = sum(sewn(now, x) for x in oth) / 2
        for name, edge in oth:
            pc = names[name]
            run = max(pc.edge_runs(edge), key=plen)
            i = next((i for i, q in enumerate(pc.notches) if q[1] == "Q" and _on_run_k(run, q[0])[1] < 1.0), None)
            caps = [np.asarray(q, float) for r in pc.edge_runs("shoulder") for q in (r[0], r[-1])]
            if i is None or not caps:
                continue
            gap = [min(math.hypot(*(np.asarray(run[e], float) - q)) for q in caps) for e in (0, -1)]
            rest = half if "FRONT" in name else sum(sewn(now, x) for x in oth) - half
            shift(pc, i, run, min(rest, plen(run) - 3.0) if gap[0] > gap[1] else max(plen(run) - rest, 3.0))
    for att, oth, n, mode in attached_seams(G, before, wide):
        if att[1] == "cap" or getattr(names[att[0]], "flat", None) or any("LINING" in x[0] or "FACING" in x[0] for x in oth) and "LINING" not in att[0]:
            continue
        parts = [(sewn(was, x), sewn(now, x)) for x in oth]
        if mode == "ratio":
            if any(abs(a - b) > 0.5 for a, b in parts):
                quarters(oth)
        if att[0].startswith("WAISTBAND"):                      # (the front goes on over the pocket's side piece)
            more = pocket_corner(G, True), pocket_corner(G)
            parts = [tuple(v + w * (x[0] == "FRONT") for v, w in zip(p, more)) for p, x in zip(parts, oth)]
        twin = next((att[0].replace(a, b) for a, b in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")) if a in att[0]), None)
        for name in [att[0]] + ([twin] if twin in names else []):
            pc = names[name]
            r0, r1 = runs0.get((name, att[1]), []), pc.edge_runs(att[1])
            if not r0 or len(r0) != len(r1):
                continue
            rate = plen(max(r0, key=plen)) / max(sum(a for a, _ in parts), 1.0) if mode == "ratio" else 1.0
            for i, (p, letter, double) in enumerate(list(pc.notches)):
                k = min(range(len(r1)), key=lambda j: _on_run_k(r1[j], p)[1])
                s1, off = _on_run_k(r1[k], p)
                if off > 1.0 or not letter:
                    continue
                s0 = s1 * plen(r0[k]) / max(plen(r1[k]), 1e-9)               # (stretched evenly: its drafted place)
                if abs(s0 - plen(r0[k]) / 2) < 0.5:
                    continue
                best = None
                for e, d in enumerate(ends(r0[k], s0)):
                    for pick in range(1, 2 ** len(parts) - 1):
                        a, b = (rate * sum(x[j] for m, x in enumerate(parts) if pick >> m & 1) for j in (0, 1))
                        if abs(a - d) < 1.5 and (best is None or abs(a - d) < best[0]):
                            best = (abs(a - d), e, d + b - a)
                    if best is None and d < 45.0:
                        best = (9.0, e, d)
                if best is None:
                    continue
                by = best[2] - ends(r1[k], s1)[best[1]]
                if abs(by) >= 0.3:
                    shift(pc, i, r1[k], s1 + (by if best[1] == 0 else -by))
                    for st in G.steps:                                       # the collar on a stand has the same notch
                        for grp in st["sew"]:
                            mem = list(dict.fromkeys((q.name, e) for q, e in grp))
                            if len(mem) != 2 or not any(x[0] == name for x in mem) or mem[0][0] == mem[1][0]:
                                continue
                            other = next(x for x in mem if x[0] != name)
                            o = names[other[0]]
                            if o.name in (att[0], twin) or "BODY" in o.name or other[1] in BODY_EDGES or o.name in {x[0] for x in oth}:
                                continue
                            for j, q in enumerate(list(o.notches)):
                                runs = o.edge_runs(other[1])
                                run = min(runs, key=lambda r: _on_run_k(r, q[0])[1]) if runs else None
                                if run is None or q[1] != letter or _on_run_k(run, q[0])[1] > 1.0:
                                    continue
                                f = plen(run) / plen(r1[k])
                                s, want = _on_run_k(run, q[0])[0], ends(r1[k], s1)[best[1]] * f
                                e = min((0, 1), key=lambda z: abs(ends(run, s)[z] - want))
                                shift(o, j, run, s + (by * f if e == 0 else -by * f))
    return ["%s: notch %s moved to where the seam it meets is now" % (r, " and ".join(sorted(set(v)))) for r, v in moved.items()]


def refit_strips(G, before):
    """A strip sewn along one body edge (a storm flap on the centre front) keeps its difference to it."""
    names, info = {pc.name: pc for pc in G.pieces}, []
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            if len(mem) != 2:
                continue
            for a, b in (mem, mem[::-1]):
                pc, d = names[a[0]], names[b[0]].edge_len(b[1]) - before[b]
                if "STORM FLAP" not in a[0] or abs(d) < 1.0 or getattr(pc, "refitted", False):
                    continue
                l0 = pc.edge_len(a[1])
                if _refit(pc, a[1], target=l0 + d) is not None:
                    info.append("%s re-drafted to %.0f mm (was %.0f) to fit %s" % (pc.ref, pc.edge_len(a[1]), l0, names[b[0]].ref))
    return info


def _apart(Q):
    """An outline without two neighbouring points on one spot (an edge pulled until nothing of it was left): a cutting
    line needs a direction everywhere."""
    n, i = len(Q), 0
    far = lambda k: math.hypot(*(Q[(i + k) % n] - Q[i]))
    while i < n:
        m = 0
        while m < n - 1 and far(m + 1) < 1e-3:
            m += 1
        if m and m < n - 1:
            to = (Q[(i + m + 1) % n] - Q[i]) / far(m + 1) * min(0.01, far(m + 1) / (m + 1))
            for k in range(1, m + 1):
                Q[(i + k) % n] = Q[i] + to * k
        i += m + 1
    return Q


def apply_edits(G, edits, link=True):
    """Move the outlines of G's pieces as the edits say. With link (the default) everything
    that has to follow does:
      * the edge a moved edge is sewn to one to one, and the same edge in another layer
        (facing, lining) get the same move (linked_edits; kept in G.design_linked);
      * a piece that is sewn ON to changed edges (sleeve into the armhole, collar /
        neckband / hood onto the neckline, waistband onto the waist) is re-drafted to the
        new seam length (refit_attached).
    Returns the warnings (text): seams that still do not fit, and edits that could not be
    applied. Also sets G.design_notes (the same warnings) and G.design_info (what was
    re-drafted, and every edge whose length changed, old and new)."""
    edits = clean_edits(edits)
    mark_edits = [e for e in edits if is_mark(e) and not is_part(e)]      # (parts are drafted where they were put)
    edits = [e for e in edits if not is_mark(e)]
    pairs = seam_pairs(G) if link else {}
    layers = layer_pairs(G) if link else []
    whole = [(i, e) for i, e in enumerate(edits) if is_whole(e)]
    new = [(i, e) for i, e in enumerate(edits) if "move" in e]
    if new:                                                      # (without: as it was printed before edits had a "move")
        layers = [(a, b) for a, b in layers if not _neighbours(a[0], b[0])]
    G.design_linked = []
    if link:
        old = [dict(e, r=0.0) if "move" in e else e for e in edits]          # (kept in the list: "from" is a place in it)
        G.design_linked = [e for e in linked_edits(G, old) if "move" not in edits[e["from"]]]
        G.design_linked += followed(G, [q for q in new if not is_whole(q[1])]) if len(new) > len(whole) else []
        if new:                                                  # the notes below know these seams too
            pairs = {k: list(v) for k, v in pairs.items()}
            for k, ls in seam_links(G).items():
                pairs.setdefault(k, []).extend((L.other, L.oedge) for L in ls if not L.cap and (L.other, L.oedge) not in pairs.get(k, []))
    edits = edits + G.design_linked
    notes, info = [], []
    # what is drawn inside each piece, as drafted: the marks keep these names and indices
    import pockets
    if getattr(G, "own", None) is None:
        pockets.name(G)
    groups = {pc.name: pc.marks for pc in G.pieces}
    flaps = {p: {o.name: o.flap["name"] for o in G.own.values() if o.pc.name == p and o.flap} for p in groups}
    hand = {}
    for e in mark_edits:
        hand.setdefault(e["piece"], []).append(e)
    clear0, where0 = {}, {}
    for pc in G.pieces:
        for g in groups[pc.name]:
            clear0[(pc.name, g["name"])] = mark_clearance(pc, g)
            where0[(pc.name, g["name"])] = mark_points(pc, g, with_texts=False)
    G.marks0 = where0
    shaped = pockets.apply(G, mark_edits)                        # pockets and buttons of another size, or turned
    by_piece, drawn = {}, {}
    for e in edits:
        by_piece.setdefault(e["piece"], []).append(e)
    names = {pc.name: pc for pc in G.pieces}
    for name in by_piece:
        if name not in names:
            notes.append("An outline edit for %s was skipped: this design has no such piece." % name)
    for name in hand:
        if name not in names:
            notes.append("A moved mark on %s was skipped: this design has no such piece." % name)
    before = {(pc.name, e): pc.edge_len(e) for pc in G.pieces for e in pc.edge_names()}
    for pc in G.pieces:
        if not hasattr(pc, "darts0"):                            # (where the darts were drafted: finished.py)
            pc.darts0 = [([np.array(q, float) for q in pts], st) for pts, st in pc.lines if st == "dart"]
    runs0 = {k: [np.array(r) for r in names[k[0]].edge_runs(k[1])] for k in seam_links(G)} if new and link else {}
    bands0 = {(pc.name, e): [np.array(r) for r in pc.edge_runs(e)] for pc in G.pieces if pc.notches for e in pc.edge_names()} if link else {}
    known = seam_links(G) if new and link else {}
    met = cap_notches(G, known, runs0)
    G.design_links = seam_links(G) if link else {}
    table = {}
    for name, es in by_piece.items():
        pc = names.get(name)
        if pc is None:
            continue
        _densify(pc)
        for e in es:
            _insert(pc, e["at"])
        orig = np.array(pc.seam)
        disp, stale = displacement(pc, [e for e in es if not is_whole(e)])
        if stale:
            notes.append("%d outline edit(s) on %s were skipped: the outline there has changed "
                         "(measurements or design options)." % (len(stale), pc.ref))
        table[name] = [orig, disp]
    for name in table:                                           # (what follows a piece follows what it really does)
        if names[name].fold:
            table[name][1] = _off_the_fold(names[name], *table[name])
    if link:
        user = {e["piece"] for e in edits if "from" not in e and not is_whole(e)}
        _sync_layers(G, table, user, layers)
        _sync_facings(G, table, user, POCKET_TWINS if new else (), smooth=bool(new))
        notes += _sync_linings(G, table, user)
    G.design_whole = []
    if whole:                                                    # whole edges, on what the points left
        import edges
        stale, G.design_whole, more = edges.pull(G, table, whole, known)
        notes += [n for n in more if n not in notes]
        for name in sorted({e["piece"] for e in stale if e["piece"] in names}):
            notes.append("%d pulled edge(s) on %s were skipped: the outline there has changed (measurements or design options)." % (
                sum(e["piece"] == name for e in stale), names[name].ref))
    bands = any(n in names and fold_axis(names[n], names[n].seam) for n in by_piece)
    for name, (orig, disp) in table.items():
        pc = names[name]
        if not np.abs(disp).max() > 1e-9 and name not in by_piece:
            continue
        middle = fold_axis(pc, orig)
        disp = _both_halves(pc, orig, disp, bands)
        if pc.fold:
            disp = _off_the_fold(pc, orig, disp)
        pc.seam0 = [orig[i] for i in range(len(orig))]      # as drafted, same indices (designer.py)
        pc.seam = _apart([orig[i] + disp[i] for i in range(len(orig))])
        moved = []
        for p, letter, double in pc.notches:
            i = int(np.argmin(np.hypot(*(orig - p).T)))
            moved.append((p + disp[i], letter, double))
        pc.notches = moved
        fold = []
        for a, b in pc.fold:
            ia = int(np.argmin(np.hypot(*(orig - a).T)))
            ib = int(np.argmin(np.hypot(*(orig - b).T)))
            fold.append((np.asarray(a, float) + disp[ia], np.asarray(b, float) + disp[ib]))
        pc.fold = fold
        drawn[name] = [(list(pts), st) for pts, st in pc.lines], list(pc.texts)
        moved = [e for e in hand.get(name, []) if e.get("end") or math.hypot(*e["d"]) >= 0.05]
        _follow(pc, orig, disp, groups[name], {e["mark"] for e in moved} | {flaps[name].get(e["mark"]) for e in moved if e.get("all")})
        if middle is not None:                                   # (the line a band is folded on stays in its middle)
            a, u = middle
            for i, (pts, st) in enumerate(drawn[name][0]):
                if st == "fold" and len(pts) == 2 and all(abs(float((np.asarray(q, float) - a) @ np.array([-u[1], u[0]]))) < 0.01 for q in pts):
                    pc.lines[i] = ([a + u * float(u @ (np.asarray(q, float) - a)) for q in pc.lines[i][0]], st)
        pc.refresh()
        pc.edited = True
    for name, es in hand.items():
        pc = names.get(name)
        if pc is None:
            continue
        for e in _move_marks(pc, groups[name], es, flaps[name]):
            notes.append("The moved mark %s on %s was skipped: this design does not have it." % (
                e["mark"], pc.ref))
        for e in es:
            if any(g["name"] == e["mark"] for g in groups[name]) and math.hypot(*e["d"]) >= 0.05:
                info.append("moved by hand: %s on %s (%+.0f, %+.0f mm%s)" % (
                    e["mark"], pc.ref, e["d"][0], e["d"][1],
                    {"first": ", first one", "last": ", last one"}.get(e.get("end"), "")))
    info += shaped
    notes += getattr(G, "design_said", [])
    pockets.follow_pieces(G)
    notes += pockets.follow_opening(G)
    slack = 3.5 if any(e["move"] == "line" for _, e in new) else 0.5         # (a cap that took over what the armhole gave)
    G.design_narrow = []
    refit = refit_attached(G, before, pairs, layers, wide=bool(new), slack=slack) if link else []
    if link and any(pc.name == "SKIRT FRONT" for pc in G.pieces):
        import waist_seam
        refit += waist_seam.follow(G)
    if link:
        refit += meet_bands(G, before, bands0, wide=bool(new))
    if link and new:
        two = refit_two_piece(G, before)
        if whole:
            import edges
            edges.true_up(G, known, {pc.name for pc in G.pieces if "SLEEVE" in pc.name and "LINING" not in pc.name})
            edges.true_up(G, known, {pc.name for pc in G.pieces if "SLEEVE" in pc.name and "LINING" in pc.name})
        notes += G.design_narrow
        refit += two + refit_strips(G, before) + meet_shoulder(G, known, runs0) + meet_armhole(G, met, runs0)
    for pc in G.pieces:
        for g in groups.get(pc.name, []):
            if g.get("seam") or g.get("fixed"):
                continue
            k = (pc.name, g["name"])
            now = mark_points(pc, g, with_texts=False)
            if not len(now) or (len(now) == len(where0[k]) and np.abs(now - where0[k]).max() < 0.05 and not getattr(pc, "edited", False)):
                continue
            c1 = mark_clearance(pc, g)
            if c1 >= min(_required_clear(pc, g), clear0[k] - 0.5):
                continue
            what = "Buttons" if g["kind"] == "buttons" else "The %s mark" % g["name"]
            if g["kind"] == "buttons" or c1 < 0:
                notes.append("%s on %s now %s the stitching line by %.0f mm: move %s back onto the "
                             "piece." % (what, pc.ref, "cross" if g["kind"] == "buttons" else "crosses",
                                         max(abs(c1), 1.0), "them" if g["kind"] == "buttons" else "it"))
            else:
                notes.append("%s on %s is now %.0f mm from the stitching line: keep it at least %.0f mm "
                             "inside." % (what, pc.ref, c1, MARK_CLEAR))
    notes += pockets.bags_out(G)
    import linings
    notes += linings.hanging_out(G)
    for name, was in drawn.items():
        _drop_outside(names[name], groups.get(name, []), was)
    after = {(pc.name, e): pc.edge_len(e) for pc in G.pieces for e in pc.edge_names()}
    changed = {k for k in before if abs(after[k] - before[k]) >= 1.5}
    for pc in G.pieces:
        for e in pc.edge_names():
            if (pc.name, e) in changed:
                info.append("%s %s: %.0f mm (drafted %.0f)" % (pc.ref, e, after[(pc.name, e)],
                                                               before[(pc.name, e)]))
    ref = lambda k: "%s %s" % (names[k[0]].ref, k[1])
    tol = lambda *ks: max(2.0, slack + 0.5 if any(k[1] == "cap" for k in ks) and slack > 1 else 0.0,
                          0.006 * max(after[k] for k in ks))    # more than eases in unnoticed
    # seams: two edges sewn together must still differ by what they were drafted to differ (ease)
    seen = set()
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            key = tuple(sorted(mem))
            if len(mem) != 2 or key in seen or not any(k in changed for k in mem):
                continue
            seen.add(key)
            a, b = mem
            if abs(before[a] - before[b]) > 0.04 * max(before[a], before[b]):
                continue        # worked in the same step but not sewn to each other (hems)
            if new and a[1] == b[1] and a[1] in ("hem", "waist") and not any((L.other, L.oedge) == b for L in known.get(a, [])):
                continue        # (nor are these: the casing of a front and a back)
            off = (after[a] - after[b]) - (before[a] - before[b])
            if abs(off) >= tol(a, b):
                lo, hi = (b, a) if off > 0 else (a, b)
                notes.append("%s (%.0f mm) is now %.0f mm longer against %s (%.0f mm) than it was "
                             "drafted; they are sewn together in step %d. Move one of them to "
                             "match, or ease the difference in." % (
                                 ref(hi), after[hi], abs(off), ref(lo), after[lo], st["n"]))
    # a piece sewn on to several edges: does it still fit them?
    for att, oth, n, mode in attached_seams(G, before, bool(new)):
        if att not in changed and not any(k in changed for k in oth):
            continue
        tot0, tot1 = sum(before[x] for x in oth), sum(after[x] for x in oth)
        if att[0].startswith("WAISTBAND"):
            tot0, tot1 = tot0 + pocket_corner(G, True), tot1 + pocket_corner(G)
        want = before[att] + (tot1 - tot0) if mode == "add" else before[att] * tot1 / max(tot0, 1e-9)
        off = after[att] - want
        if att[1] == "hem" and all(x[1] == "hem" for x in oth):
            continue                                             # hems worked in one step are not sewn to each other
        pleat = sum(getattr(G, "design_pleats", {}).get(x[0], 0.0) for x in oth) if new else 0.0      # (said already)
        if abs(off) >= tol(att) + pleat:
            notes.append("%s (%.0f mm) is %.0f mm too %s for %s (step %d): it could not be re-drafted "
                         "automatically%s." % (
                             ref(att), after[att], abs(off), "long" if off > 0 else "short",
                             " + ".join(ref(x) for x in oth), n,
                             "" if link else " because 'move the matching seams too' is off"))
    # other seams of three or more edges (two-piece sleeve caps ...): say so unless every
    # changed edge has a partner that changed with it
    fitted = {tuple(sorted([a] + o)) for a, o, _, _ in attached_seams(G, before, bool(new))}
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            key = tuple(sorted(mem))
            if len(mem) < 3 or key in seen or key in fitted:
                continue
            seen.add(key)
            caps = [k for k in mem if k[1] == "cap"]
            if new and link and len(caps) == 2:                  # a two-piece sleeve in its armhole
                holes = [k for k in mem if k not in caps]
                off = sum(after[k] - before[k] for k in caps) - sum(after[k] - before[k] for k in holes)
                if abs(off) >= tol(*caps):
                    notes.append("%s are together %.0f mm too %s for the armhole (step %d): they could not be re-drafted "
                                 "automatically." % (" + ".join(ref(k) for k in caps), abs(off), "long" if off > 0 else "short", st["n"]))
                continue
            if known and all(k in known for k in mem if k in changed):
                continue                                         # judged stretch by stretch below
            ch = [k for k in mem if k in changed and not any(
                abs((after[k] - before[k]) - (after[q] - before[q])) < 2.0 for q in pairs.get(k, []))]
            if ch:
                notes.append("%s changed length (%s); in step %d it is sewn with %s: check that they "
                             "still fit." % (
                                 " and ".join(ref(k) for k in ch),
                                 ", ".join("%+.0f mm" % (after[k] - before[k]) for k in ch), st["n"],
                                 ", ".join(ref(k) for k in mem if k not in ch) or "itself"))
    pairs_said = {frozenset(k) for k in seen if len(k) == 2}
    fits = list(seam_fit(G, known, runs0))
    skirts = {}                                                  # (a skirt was fitted to its bodice's waist as a whole: one side of a dart may have given
    for L, off in fits:                                          # the other what it lost)
        if (L.edge, L.oedge) == ("waist", "waist") and "SKIRT" in L.piece + L.other:
            k = frozenset((L.piece, L.other))
            skirts[k] = skirts.get(k, 0.0) + (off if "SKIRT" in L.piece else -off)
    for L, off in fits:
        a, b = (L.piece, L.edge), (L.other, L.oedge)
        if a[1] == b[1] == "waist" and abs(skirts.get(frozenset((a[0], b[0])), 99.0)) < 2.0:
            continue
        if abs(off) >= tol(a, b) and frozenset((a, b)) not in pairs_said:
            hi, lo = (a, b) if off > 0 else (b, a)
            notes.append("%s is now %.0f mm longer against %s than it was drafted, where they are sewn together. Move one "
                         "of them to match, or ease the difference in." % (ref(hi), abs(off), ref(lo)))
    mine = {e["piece"] for e in edits if "from" not in e}
    moved = [n for n in dict.fromkeys([e["piece"] for e in G.design_linked] + [q[1] for q in G.design_whole]) if n in names and
             (n not in mine or any(e["piece"] == n for e in G.design_linked))]
    if moved:
        info.insert(0, "moved along with your %s, so the seams still fit: %s" % (
            "points" if G.design_linked or not whole else "edges", ", ".join(names[n].ref for n in moved)))
    notes = _say_folded(G) + notes
    G.design_notes, G.design_info = notes, refit + info
    return notes


def folded_over(pts, least=2.0, area=0.0):
    """[(place, how far the loop reaches)]: where the closed line pts crosses itself; loops under `least` mm or under
    `area` square mm (a spur lying on the line) are left out."""
    S = np.asarray(pts, float)
    S = S[np.hypot(*(np.roll(S, -1, axis=0) - S).T) > 1e-6]
    n, D = len(S), np.roll(S, -1, axis=0) - S
    lo, hi = np.minimum(S, S + D), np.maximum(S, S + D)
    near = ((lo[:, None] <= hi[None]) & (lo[None] <= hi[:, None])).all(axis=2)
    i, j = np.where(np.triu(near, 2))
    ok = (j - i) < n - 1
    i, j = i[ok], j[ok]
    cross = lambda u, v: u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    den = cross(D[i], D[j])
    ok = np.abs(den) > 1e-9
    i, j, den = i[ok], j[ok], den[ok]
    t, u = cross(S[j] - S[i], D[j]) / den, cross(S[j] - S[i], D[i]) / den
    out = []
    for a, b, w in zip(*(q[(t > 0) & (t < 1) & (u > 0) & (u < 1)] for q in (i, j, t))):
        at = S[a] + D[a] * w
        far, L = min(((float(np.hypot(*(L - at).T).max()), L) for L in (S[a + 1:b + 1], np.vstack([S[b + 1:], S[:a + 1]]))), key=lambda q: q[0])
        x, y = (np.vstack([at, L]) - at).T
        if far >= least and abs(float(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2 >= area:
            out.append((at, far))
    return out


CUT_LOOP = (10.0, 15.0)     # mm and square mm: less is a spur of the cut line at an inner corner, lying on the line (the standard patterns have some)


def _say_folded(G):
    """A note for every moved outline that folds over itself; a stitching line that does is a failed check too: it
    cannot be cut."""
    notes = []
    for pc in G.pieces:
        if not getattr(pc, "edited", False):
            continue
        seam = folded_over(pc.seam)
        got = seam or folded_over(pc.cutline, *CUT_LOOP)
        if not got:
            continue
        at, size = max(got, key=lambda q: q[1])
        S = np.asarray(pc.seam, float)
        ab = np.roll(S, -1, axis=0) - S
        t = np.clip(((at - S) * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-12), 0, 1)
        edge = pc.edges[int(np.argmin(np.hypot(*(S + ab * t[:, None] - at).T)))]
        notes.append("%s: the %s folds over itself near the %s. That pull is too steep: take it back a little, or give the point a "
                     "longer reach." % (pc.ref, "outline" if seam else "cutting line", edge or "corner"))
        if seam:
            G.checks.append(("%s outline, not %s near its %s" % (pc.ref, FOLDED, edge or "corner"), -size, 0.0, None))
    return notes


FOLDED = "folded over itself"


def seam_points(pc):
    """Corners of a piece's seam line: where the edge name changes or the line turns more
    than 25 degrees. Natural places to grab the outline."""
    out = []
    n = len(pc.seam)
    for i in range(n):
        a, p, b = pc.seam[i - 1], pc.seam[i], pc.seam[(i + 1) % n]
        u, v = p - a, b - p
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-6 or lv < 1e-6:
            continue
        ang = math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v) / (lu * lv)))))
        if pc.edges[i - 1] != pc.edges[i] or ang > 25:
            out.append(np.asarray(p, float))
    return out


def _selftest_folds(raw, m, check):
    """No pull takes a piece over the line it is placed on the fold by."""
    import copy
    import wardrobe as W
    from garments import BUILDERS
    over, tried = [], 0
    for g in BUILDERS:
        G0 = W.build_garment(g, raw, m)
        for pc in G0.pieces:
            if not pc.fold or not (BODY_EDGES & set(pc.edges)):
                continue
            a, b = (np.asarray(q, float) for q in pc.fold[0])
            n = np.array([-(b - a)[1], (b - a)[0]]) / np.hypot(*(b - a))
            S = np.asarray(pc.seam, float)
            n = n if ((S - a) @ n).sum() >= 0 else -n
            far = (S - a) @ n
            for k in np.where((far > 8) & (far < 60))[0][::3]:
                r = copy.deepcopy(raw)
                store(r, g, {}, [{"piece": pc.name, "at": S[k].tolist(), "d": (-n * 45.0).tolist(), "r": 120.0, "move": "fit"}])
                P2 = next(p for p in W.build_garment(g, r, m).pieces if p.name == pc.name)
                tried += 1
                low = float(((np.asarray(P2.seam, float) - a) @ n).min())
                if low < -0.05:
                    over.append("%s %s %.0f mm" % (g, pc.name, low))
    check(tried > 40 and not over, "%d pulls of 45 mm toward the fold: no outline crosses its fold line %s" % (tried, over[:5]))


def _selftest_moves(raw, m, check):
    """Item 31: a seam moved as a line, links from the seam graph, corners, sleeves and bands."""
    import wardrobe as W
    from drafting import plen, point_at
    from garments import BUILDERS

    def build(g, edits):
        r = copy.deepcopy(raw)
        store(r, g, {}, edits)
        return W.build_garment(g, r, m)

    def pull(G, name, edge, mm, move, r=150.0, at=0.5):
        pc = next(p for p in G.pieces if p.name == name)
        run = max(pc.edge_runs(edge), key=plen)
        s = at * plen(run)
        q, n = point_at(run, s), _frame(pc, run, s, plen(run))[1]
        return {"piece": name, "at": [float(v) for v in q], "d": [float(v) for v in n * mm], "r": r, "move": move}, q

    def half(G, name, y):
        S = np.array(next(p for p in G.pieces if p.name == name).seam)
        S = np.vstack([S, S[:1]])
        xs = [a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) for a, b in zip(S, S[1:]) if (a[1] - y) * (b[1] - y) < 0]
        return max(xs) - min(xs)
    G0 = W.build_garment("tee", raw, m)
    e, q = pull(G0, "FRONT", "side", -20.0, "line")
    G = build("tee", [e])
    y = q[1] + 0.3
    f, b = half(G, "FRONT", y) - half(G0, "FRONT", y), half(G, "BACK", y) - half(G0, "BACK", y)
    girth = [2 * (half(X, "FRONT", y + d) + half(X, "BACK", y + d)) for d in (-90, 0, 90) for X in (G0, G)]
    check(abs(f + 20) < 0.5 and abs(b - 20) < 0.5 and all(abs(girth[k] - girth[k + 1]) < 1.5 for k in (0, 2, 4)) and not G.design_notes,
          "a side seam moved 20 mm forward: the front gives %.1f mm, the back takes %.1f, the girth stays within %.1f of %.0f mm" % (
              -f, b, max(abs(girth[k] - girth[k + 1]) for k in (0, 2, 4)), girth[3]))
    e["move"] = "fit"
    G = build("tee", [e])
    f, b = half(G, "FRONT", y) - half(G0, "FRONT", y), half(G, "BACK", y) - half(G0, "BACK", y)
    check(abs(f + 20) < 0.5 and abs(b + 20) < 0.5, "the same pull taken in instead: %.1f and %.1f mm" % (f, b))
    # trousers: one side seam over front, pocket side piece and back
    G0 = W.build_garment("pants", raw, m)
    e, q = pull(G0, "FRONT", "side", 15.0, "fit")
    G = build("pants", [e])
    old = build("pants", [{k: v for k, v in e.items() if k != "move"}])
    w = lambda X, n: half(X, n, q[1] + 0.3)
    check(abs(w(G, "BACK") - w(G0, "BACK") - 15) < 0.6 and abs(w(old, "BACK") - w(G0, "BACK")) < 1e-6 and not G.design_notes,
          "the trousers' side seam let out on the front moves the back too (%.1f mm); an edit saved before is linked as it was" % (
              w(G, "BACK") - w(G0, "BACK")))
    e, q = pull(G0, "POCKET SIDE PIECE", "side", 10.0, "fit", r=90.0)
    G = build("pants", [e])
    moved = {n for n in ("FRONT", "BACK", "POCKET SIDE PIECE", "POCKET BAG UNDER") if any(p.name == n and getattr(p, "edited", False) for p in G.pieces)}
    check({"BACK", "POCKET SIDE PIECE", "POCKET BAG UNDER"} <= moved, "let out beside the pocket, the side piece, the bag behind it and the back move (%s)" % sorted(moved))
    # an armhole moved into the front: the sleeve's cap takes what the front gives, still fitting
    G0 = W.build_garment("shirt", raw, m)
    G = build("shirt", [pull(G0, "FRONT", "armhole", -20.0, "line", r=90.0)[0]])

    went = {e["piece"]: float(np.hypot(*e["d"])) for e in G.design_linked}
    sl = next(p for p in G.pieces if p.name == "SLEEVE")
    at = next(np.array(e["at"]) for e in G.design_linked if e["piece"] == "SLEEVE")
    i = int(np.argmin(np.hypot(*(np.array(sl.seam0) - at).T)))
    took = float(np.hypot(*(np.asarray(sl.seam[i]) - np.asarray(sl.seam0[i]))))
    L = lambda X, n, ed: next(p for p in X.pieces if p.name == n).edge_len(ed)
    ease = [L(X, "SLEEVE", "cap") - sum(L(X, n, "armhole") for n in ("FRONT", "BACK", "YOKE")) for X in (G0, G)]
    check(abs(went.get("SLEEVE", 0) - 20) < 0.1 and abs(took - 20) < 6 and abs(ease[0] - ease[1]) < 3.6 and not G.design_notes,
          "an armhole moved 20 mm into the front: the sleeve's cap comes out %.0f mm there, its ease goes from %.0f to %.0f mm" % (
              took, ease[0], ease[1]))
    # every seam of every garment: between two shapes there is a link, or the piece is re-drafted to fit
    import assemble3d
    loose = []
    for g in BUILDERS:
        X = W.build_garment(g, raw, m)
        L = seam_links(X)
        lens = {(p.name, ed): p.edge_len(ed) for p in X.pieces for ed in p.edge_names()}
        fitted = {k for a, o, _, _ in attached_seams(X, lens, True) for k in [a] + o}
        for s in assemble3d.seam_graph(X).seams:
            a, b = ((sd.run.inst.piece, sd.run.name) for sd in s.sides)
            if a[0] is b[0] or not (BODY_EDGES & set(a[0].edges) and BODY_EDGES & set(b[0].edges)) or min(s.lengths()) < 25:
                continue
            ka, kb = (a[0].name, a[1]), (b[0].name, b[1])
            if not (ka in fitted and kb in fitted and "cap" not in (a[1], b[1])) and not any((l.other, l.oedge) == kb for l in L.get(ka, [])):
                loose.append("%s %s.%s -- %s.%s" % ((g,) + ka + kb))
    check(not loose, "every seam between two shapes of the 23 garments moves together %s" % sorted(set(loose))[:4])
    # a pull down along the jeans' side, just above the yoke seam: the back gives what the yoke takes
    G0 = W.build_garment("jeans", raw, m)
    pcs_ = lambda X, n: next(p for p in X.pieces if p.name == n)
    run = max((r for p in G0.pieces if p.name == "BACK YOKE" for r in p.edge_runs("side")), key=plen)
    q = point_at(run, plen(run) * (0.75 if run[0][1] < run[-1][1] else 0.25))
    top = min((p for r in pcs_(G0, "FRONT").edge_runs("side") for p in r), key=lambda p: p[1])
    beside = build("jeans", [{"piece": "FRONT", "at": [float(v) for v in top], "d": [8.0, -10.0], "r": 120.0, "move": "fit"}])
    G = build("jeans", [{"piece": "BACK YOKE", "at": [float(v) for v in q], "d": [-6.0, 12.0], "r": 120.0, "move": "fit"}])
    L = lambda X, n: next(p for p in X.pieces if p.name == n).edge_len("side")
    grew = {n: L(G, n) - L(G0, n) for n in ("BACK YOKE", "BACK", "FRONT", "POCKET SIDE PIECE")}
    check(grew["BACK YOKE"] > 3 and grew["BACK"] < -3 and grew["FRONT"] < -3 and not G.design_notes and not beside.design_notes,
          "the jeans' yoke pulled down along the side: the back gives it and the front beside them still fits (%s)" % ", ".join("%s %+.1f" % (n.lower(), v) for n, v in grew.items()))
    # the two edges of a sleeve's underarm seam are on one piece
    off = []
    for g in ("tee", "shirt", "winter_coat"):
        G0 = W.build_garment(g, raw, m)
        for move in ("fit", "line"):
            e, q = pull(G0, "SLEEVE", "underarm back", 12.0, move, r=200.0, at=0.3)
            G = build(g, [e])
            sl, s0 = (next(p for p in X.pieces if p.name == "SLEEVE") for X in (G, G0))
            wide = lambda p, y: float(np.ptp([a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) for a, b in zip(p.seam, list(p.seam[1:]) + [p.seam[0]])
                                              if (a[1] - y) * (b[1] - y) < 0]))
            d = [sl.edge_len(x) - s0.edge_len(x) for x in ("underarm front", "underarm back")]
            more = wide(sl, q[1] + 0.3) - wide(s0, q[1] + 0.3)
            if abs(d[0] - d[1]) > 2.0 or G.design_notes or not (abs(more) < 2 if move == "line" else more > 18):
                off.append("%s %s: %+.1f and %+.1f mm long, %+.1f wide %s" % (g, move, *d, more, G.design_notes[:1]))
    check(not off, "a sleeve's underarm seam moves both its edges: 24 mm wider when let out by 12, as wide as before when moved %s" % off)
    # a two-piece sleeve and a rib neckband are re-drafted to what they are sewn to
    G0 = W.build_garment("sport_coat", raw, m)
    G = build("sport_coat", [pull(G0, "BACK", "armhole", -12.0, "fit", r=70.0)[0]])
    L = lambda X, n, ed: next(p for p in X.pieces if p.name == n).edge_len(ed)
    cap = lambda X: L(X, "TOP SLEEVE", "cap") + L(X, "UNDER SLEEVE", "cap")
    hole = lambda X: L(X, "BACK", "armhole") + L(X, "FRONT", "armhole") + L(X, "SIDE PANEL", "armhole")
    check(abs(hole(G) - hole(G0)) > 1 and abs((cap(G) - cap(G0)) - (hole(G) - hole(G0))) < 1.0 and not G.design_notes,
          "a deeper armhole on the sport coat (%+.1f mm) re-drafts both sleeve pieces' caps (%+.1f)" % (hole(G) - hole(G0), cap(G) - cap(G0)))
    G0 = W.build_garment("sweatshirt", raw, m)
    G = build("sweatshirt", [pull(G0, "FRONT", "neck", -15.0, "fit", r=80.0)[0]])
    r0, r1 = (L(X, "NECKBAND", "long edge") / 2 / (L(X, "FRONT", "neck") + L(X, "BACK", "neck")) for X in (G0, G))
    check(abs(r0 - r1) < 0.005 and L(G, "FRONT", "neck") > L(G0, "FRONT", "neck") + 3 and not G.design_notes,
          "a wider neckline on the sweatshirt re-drafts its rib band (%.0f%% of it, as before)" % (100 * r1))
    # a front and a back drafted on the same place are sewn to each other, not one on top of the other: what the
    # one gives the other takes, with their facings, linings and sleeves
    off = []
    for g, name, other, edge in (("tee", "FRONT", "BACK", "shoulder"), ("shirt", "FRONT", "YOKE", "shoulder"), ("shirt", "FRONT", "BACK", "side"),
                                 ("winter_coat", "FRONT", "BACK", "shoulder"), ("winter_coat", "FRONT FACING", "BACK NECK FACING", "shoulder"),
                                 ("dress", "FRONT", "BACK", "shoulder")):
        G0 = W.build_garment(g, raw, m)
        host = name.replace(" FACING", "")
        e, q = pull(G0, host, edge, -10.0, "line", r=250.0)
        G = build(g, [e])
        n = np.array(e["d"]) / -10.0
        went = []
        for x in (name, other):
            pc = next(p for p in G.pieces if p.name == x)
            S0 = np.array(pc.seam0)
            near = q if x in (host, other) else S0[int(np.argmin(np.hypot(*(S0 - q).T)))]
            i = int(np.argmin(np.hypot(*(S0 - near).T)))
            went.append(float((np.array(pc.seam[i]) - S0[i]) @ n))
        hole = [sum(p.edge_len("armhole") for p in X.pieces if "armhole" in p.edges and "LINING" not in p.name) for X in (G0, G)]
        if abs(went[0] + went[1]) > 0.8 or went[0] > -5 or abs(hole[0] - hole[1]) > 1.0 or G.design_notes:
            off.append("%s %s: %+.1f and %+.1f mm, armhole %+.1f %s" % (g, name, went[0], went[1], hole[1] - hole[0], G.design_notes[:1]))
    check(not off, "shoulder and side seams moved 10 mm toward the front: the front gives it, the back, yoke and facings take it %s" % off)
    # no step where the pocket side piece leaves the front's line, nor at the shoulder point under a sleeve
    G0 = W.build_garment("pants", raw, m)
    pcs = lambda X: {p.name: p for p in X.pieces}
    e = [{"piece": "BACK", "at": [float(v) for v in point_at(max(pcs(G0)["BACK"].edge_runs("side"), key=plen), 0.0)], "d": [16.0, 14.0], "r": 250.0, "move": "fit"}]
    if e[0]["at"][1] > 100:                                       # (from the waist end)
        e[0]["at"] = [float(v) for v in max(pcs(G0)["BACK"].edge_runs("side"), key=plen)[-1]]
    G = build("pants", e)
    turn = lambda pc: max(abs((math.degrees(math.atan2(*(c - b)[::-1]) - math.atan2(*(b - a)[::-1])) + 180) % 360 - 180)
                          for a, b, c in zip(pc.edge_runs("side")[0], pc.edge_runs("side")[0][1:], pc.edge_runs("side")[0][2:]))
    side = lambda X: pcs(X)["BACK"].edge_len("side") - pcs(X)["FRONT"].edge_len("side") - pcs(X)["POCKET SIDE PIECE"].edge_len("side")
    check(turn(pcs(G)["POCKET SIDE PIECE"]) < 20 and abs(side(G) - side(G0)) < 0.007 * pcs(G0)["BACK"].edge_len("side") and G.design_notes == G.wear_notes,
          "the back's hip taken in at the waist: the pocket side piece follows without a step (turns %.0f degrees at most), its seam within %.1f mm" % (
              turn(pcs(G)["POCKET SIDE PIECE"]), abs(side(G) - side(G0))))
    G0 = W.build_garment("work_coat_hood", raw, m)
    run = max(pcs(G0)["SLEEVE"].edge_runs("cap"), key=plen)
    top = min(run, key=lambda p: p[1])
    G = build("work_coat_hood", [{"piece": "SLEEVE", "at": [float(top[0]) - 6.0, float(top[1])], "d": [7.0, -8.0], "r": 120.0, "move": "line"}])
    X = pcs(G)
    tip = [float(np.hypot(*(np.array(X[n].edge_runs("shoulder")[0]) - np.array(X[n].edge_runs("armhole")[0])[:, None]).reshape(-1, 2).T).min()) for n in ("FRONT", "BACK")]
    lens = [X[n].edge_len("shoulder") for n in ("FRONT", "BACK")]
    corner = []
    for n in ("FRONT", "BACK"):
        S = np.array(X[n].seam)
        i = next(k for k in range(len(S)) if {X[n].edges[k - 1], X[n].edges[k]} == {"shoulder", "armhole"})
        a, b = S[i - 1] - S[i], S[(i + 1) % len(S)] - S[i]
        corner.append(math.degrees(math.acos(float(a @ b) / (np.hypot(*a) * np.hypot(*b)))))
    check(max(tip) < 0.01 and min(corner) > 60 and abs(lens[0] - lens[1]) < 2 and not G.design_notes,
          "a pull at the top of the sleeve keeps the shoulder point a corner (%.0f and %.0f degrees) and the shoulders alike (%.0f, %.0f mm)" % (*corner, *lens))
    # the notches of a sleeve go on meeting the armhole's, and its shoulder notch the shoulder seam
    far, tops = [], []
    for g, front, slv in (("muslin_top", "FRONT", "SLEEVE"), ("hoodie", "FRONT", "SLEEVE"), ("sport_coat", "FRONT", "TOP SLEEVE")):
        G0 = W.build_garment(g, raw, m)
        L0 = seam_links(G0)
        R0 = {k: [np.array(r) for r in pcs(G0)[k[0]].edge_runs(k[1])] for k in L0}
        met = cap_notches(G0, L0, R0)
        hole, sh = (max(pcs(G0)[front].edge_runs(e), key=plen) for e in ("armhole", "shoulder"))
        for run, u, d, mv in ((hole, 0.6, [14.0, -13.0], "line"), (hole, 0.4, [-10.0, 6.0], "fit"), (sh, 0.5, [3.0, 12.0], "line")):
            G = build(g, [{"piece": front, "at": [float(v) for v in point_at(run, u * plen(run))], "d": d, "r": 180.0, "move": mv}])
            for L, i, s, j, s2, end in met:
                gap = []                                       # from the underarm end of cap and armhole: moved, drafted
                for X in (G, G0):
                    a, b = pcs(X)[L.piece], pcs(X)[L.other]
                    ra, rb = a.edge_runs("cap")[L.ka], b.edge_runs("armhole")[L.kb]
                    x, y = _on_run_k(ra, a.notches[i][0])[0], _on_run_k(rb, b.notches[j][0])[0]
                    gap.append((x if end == 0 else plen(ra) - x) -
                               (y if L.b[end] < plen(R0[(L.other, "armhole")][L.kb]) / 2 else plen(rb) - y))
                far.append((abs(gap[0] - gap[1]), g, a.notches[i][1], mv))
        now, was = pcs(G)[front].edge_len("armhole"), pcs(G0)[front].edge_len("armhole")
        k = next(i for i, q in enumerate(pcs(G0)[slv].notches) if q[1] == "D")
        x, x0 = (_on_run_k(max(pcs(X)[slv].edge_runs("cap"), key=plen), pcs(X)[slv].notches[k][0])[0] for X in (G, G0))
        tops.append((round(x - x0, 1), round(now - was, 1)))
    check(len(far) >= 12 and max(far)[0] < 1.5 and all(abs(x - y) < 1.5 and abs(y) > 5 for x, y in tops),
          "after a moved armhole or shoulder seam the sleeve's notches still meet the armhole's (%d pairs, %.1f mm at most) and its top notch "
          "the shoulder seam (moved, front armhole: %s)" % (len(far), max(far)[0], tops))
    # what the lining's pleat takes up is said once, and not again at the collar; hems are not sewn to each other
    said = []
    for e, u, d, r in (("neck", 0.5, [-5.0, 14.0], 180.0), ("neck", 0.9, [-5.0, 4.0], 180.0), ("hem", 0.5, [-7.0, 12.0], 180.0)):
        run = max(pcs(W.build_garment("sport_coat", raw, m))["BACK"].edge_runs(e), key=plen)
        G = build("sport_coat", [{"piece": "BACK", "at": [float(v) for v in point_at(run, u * plen(run))], "d": d, "r": r, "move": "fit"}])
        said.append([x[:60] for x in G.design_notes])
    check(all(len(s) == 1 and "cut on the fold" in s[0] for s in said),
          "a sport coat's centre back pulled at the neck or hem: one word about the lining's pleat, none about its collar or hems %s" % (
              "" if all(len(s) == 1 for s in said) else said))
    # a facing that follows its shell stays on its own fold
    import assemble3d
    off = []
    for g in ("blouse", "dress", "winter_coat"):
        G0 = W.build_garment(g, raw, m)
        run = max(pcs(G0)["SLEEVE"].edge_runs("cap"), key=plen)
        for u, d, r in ((0.2, [-10.0, 22.0], 120.0), (0.6, [9.0, 7.0], 250.0), (0.45, [6.0, -12.0], 250.0)):
            G = build(g, [{"piece": "SLEEVE", "at": [float(v) for v in point_at(run, u * plen(run))], "d": d, "r": r, "move": "line"}])
            for pc in G.pieces:
                if pc.fold:
                    try:
                        assemble3d.unfold(pc)
                    except ValueError as ex:
                        off.append("%s %s" % (g, ex))
    check(not off, "after pulls at the sleeve every facing and lining cut on the fold still lies on it %s" % off[:3])
    # an outline pulled over itself is said and not printed; a cut line's own spurs are not
    import output_safety
    G0 = W.build_garment("shorts", raw, m)
    hem = max(pcs(G0)["FRONT"].edge_runs("hem"), key=plen)
    a, b = (hem[0], hem[-1]) if hem[0][0] < hem[-1][0] else (hem[-1], hem[0])
    q = a + (b - a) * 15.0 / float(np.hypot(*(b - a)))
    G = build("shorts", [{"piece": "FRONT", "at": [float(v) for v in q], "d": [-25.0, -22.0], "r": 40.0, "move": "line"}])
    said = [n for n in G.design_notes if FOLDED in n.replace("folds", "folded")]
    failed = [c[0] for c in output_safety.failed_checks(G)]
    box = [[0, 0], [100, 0], [100, 100], [40, 100], [40, 130], [60, 130], [60, 80], [0, 80]]        # (with a loop of 20 x 30)
    clean = [p.name for g in ("muslin_bodice", "pants", "sport_coat") for p in W.build_garment(g, raw, m).pieces if folded_over(p.seam) or folded_over(p.cutline, *CUT_LOOP)]
    check(said and any(FOLDED in f for f in failed) and len(folded_over(box)) == 1 and not folded_over(box, 2.0, 700.0) and not folded_over(box[:3] + [[0, 100]]) and not clean,
          "an outline that folds over itself is named (%s) and held back from printing; the standard ones do not %s" % (said[0][:60] if said else "-", clean))


def _body(name="measurements"):
    import wardrobe as W
    return W.load_measurements(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", name + ".json"))


def _by_itself(name):
    """One _selftest_ function in a process of its own -> [(does it hold, what)]."""
    out = []
    globals()[name](*_body(), lambda cond, what: out.append((bool(cond), what)))
    return out


def _combinations(g):
    """Every combination of a garment's options: (how many, those that do not draft or fail a seam check)."""
    import wardrobe as W
    raw, m = _body()
    keys, tried, bad = [o[0] for o in OPTIONS[g]], [0], []

    def walk(i, cur):
        if i == len(keys):
            r = copy.deepcopy(raw)
            store(r, g, cur, [])
            G = W.build_garment(g, r, m)
            tried[0] += 1
            if not all((a >= b) if tol is None else abs(a - b) <= tol for _, a, b, tol in G.checks) or not G.steps or not G.pieces:
                bad.append("%s %s" % (g, cur))
            return
        k, _, kind, d, extra = OPTIONS[g][i]
        vals = [True, False] if kind == "bool" else ([extra[0], extra[1]] if kind == "int"
                                                     else [c for c, _ in extra])
        if WHEN.get(g, {}).get(k, ("",))[0] in cur and not applies(g, k, cur):
            vals = [d]                                        # (it does nothing there)
        for v in vals:
            walk(i + 1, dict(cur, **{k: v}))
    walk(0, {})
    return tried[0], bad


def _seams_pulled(g):
    """A 12 mm outward pull in the middle of every two-edge seam of a garment: (how many, the seams that do not match then)."""
    import wardrobe as W
    from drafting import plen as _pl, point_at as _pa
    rw, mw = _body("womens_sample")
    bad, n = [], 0
    G0 = W.build_garment(g, rw, mw)
    for (pn, en), others in seam_pairs(G0).items():
        pc0 = next(pc for pc in G0.pieces if pc.name == pn)
        run = max(pc0.edge_runs(en), key=lambda r_: len(r_))
        at = _pa(run, 0.5 * _pl(run))
        t, nrm = _frame(pc0, run, 0.5 * _pl(run), _pl(run))
        rr = copy.deepcopy(rw)
        store(rr, g, {}, [{"piece": pn, "at": list(at), "d": list(nrm * 12), "r": 120}])
        Gx = W.build_garment(g, rr, mw)
        n += 1
        # (a pull that reaches round a corner into a three-edge seam, e.g. the neckline
        # under a collar, still gets its "check that they fit" note: that is not a mismatch)
        mis = [x for x in Gx.design_notes if ("longer against" in x or "skipped" in x) and "LINING" not in x]
        if mis or not Gx.design_linked:
            bad.append("%s %s %s: %s" % (g, pn, en, (mis or ["nothing linked"])[0][:110]))
    return n, bad


def _pulled(g, piece, edge, d, cfg, mw, frac=0.5):
    """A garment before and after a pull on an edge: ({name: piece}, {name: piece}, the garment after it)."""
    import wardrobe as W
    from drafting import plen as _pl, point_at as _pa
    G0 = W.build_garment(g, cfg, mw)
    pc0 = next(pc for pc in G0.pieces if pc.name == piece)
    run = max(pc0.edge_runs(edge), key=_pl)
    t_, nrm = _frame(pc0, run, frac * _pl(run), _pl(run))
    rr = copy.deepcopy(cfg)
    opts_ = ((cfg.get("design") or {}).get(g) or {}).get("options") or {}
    store(rr, g, opts_, [{"piece": piece, "at": list(_pa(run, frac * _pl(run))), "d": list(nrm * d), "r": 90}])
    Gx = W.build_garment(g, rr, mw)
    return ({pc.name: pc for pc in G0.pieces}, {pc.name: pc for pc in Gx.pieces}, Gx)


def _sewn_on_pulled(g):
    """A 10 mm pull on every edge that a sleeve, collar, hood or waistband is sewn to: (how many, how many leave a note about
    a lining, those after which it does not fit)."""
    import wardrobe as W
    rw, mw = _body("womens_sample")
    bad, n, lin = [], 0, 0
    G0 = W.build_garment(g, rw, mw)
    L0 = {(pc.name, e): pc.edge_len(e) for pc in G0.pieces for e in pc.edge_names()}
    for att, oth, n_, mode in attached_seams(G0, L0):
        for pn, en in oth:
            _, _, Gx = _pulled(g, pn, en, 10.0, rw, mw)
            n += 1
            mis = [x for x in Gx.design_notes if ("too long" in x or "too short" in x or "longer against" in x)
                   and "LINING" not in x]
            lin += (not pn.endswith("LINING") and not any("cut on the fold" in x for x in Gx.design_notes)
                    and any("LINING" in x for x in Gx.design_notes))
            if mis:
                bad.append("%s %s %s: %s" % (g, pn, en, mis[0][:120]))
    return n, lin, bad


def _lined_edges(g):
    """[(piece, edge)] of a lined coat's shell, edges of 40 mm and more."""
    import wardrobe as W
    from drafting import plen as _pl
    G0 = W.build_garment(g, *_body("womens_sample"))
    P_ = {pc.name: pc for pc in G0.pieces}
    return [(pn, en) for pn in sorted({t for tws in lining_twins(G0).values() for t in tws}) for en in P_[pn].edge_names()
            if max(_pl(r_) for r_ in P_[pn].edge_runs(en)) >= 40]


def _lining_offsets(Gx):
    """How far a lining point is from where it was drafted relative to the shell point it sits behind (the worst, mm)."""
    P_ = {pc.name: pc for pc in Gx.pieces}
    worst = 0.0
    for ln, tws in lining_twins(Gx).items():
        L = P_[ln]
        lo = np.array(getattr(L, "seam0", L.seam), float)
        twins = [(t, P_[t], np.array(getattr(P_[t], "seam0", P_[t].seam), float)) for t in tws]
        for i, hit in enumerate(_lining_match(L, lo, twins)):
            if hit is None or _fold_dir(L, lo[i]) is not None:     # a fold stays straight
                continue
            tn, j, t = hit
            T0 = np.array(getattr(P_[tn], "seam0", P_[tn].seam), float)
            T1 = np.array(P_[tn].seam, float)
            k = (j + 1) % len(T0)
            was = lo[i] - ((1 - t) * T0[j] + t * T0[k])
            now = np.asarray(L.seam[i], float) - ((1 - t) * T1[j] + t * T1[k])
            if len(L.seam) == len(lo) and len(T1) == len(T0):
                worst = max(worst, float(np.hypot(*(now - was))))
    return worst


def _lined_shell(g, pn, en):
    """A 10 mm pull on one shell edge of a lined coat: (the worst lining point, mm; 1; 1 if a note is left; notes about a fold)."""
    rw, mw = _body("womens_sample")
    _, _, Gx = _pulled(g, pn, en, 10.0, rw, mw)
    fold = [x for x in Gx.design_notes if "cut on the fold" in x]
    odd = [] if fold else [x for x in Gx.design_notes if "LINING" in x]
    for x in odd[:1]:
        print("        %s %s %s: %s" % (g, pn, en, x[:150]))
    return _lining_offsets(Gx), 1, int(bool(odd)), fold


def _selftest_versions(raw, m, check):
    """Named versions of a design (IMPROVEMENTS.md, 8)."""
    import wardrobe as W
    import contextlib
    import io
    import json
    import shutil
    import tempfile
    old = copy.deepcopy(raw)
    store(old, "vest", {"collar": "none"}, [])
    flat = json.dumps(old, sort_keys=True)
    check("versions" not in old["design"]["vest"] and versions(old, "vest") == [OLD_NAME]
          and for_garment(old, "vest")["options"]["collar"] == "none" and folder(old, "vest") == "vest/" + OLD_NAME,
          "a design saved before versions reads as one version, '%s', built to its own folder" % OLD_NAME)
    rv = copy.deepcopy(old)
    a = new_version(rv, "vest", "no pockets")
    store(rv, "vest", {"collar": "none", "lower_pockets": False, "chest_pocket": False}, [])
    b_ = new_version(rv, "vest", "buttons: all pockets", copy_of=None)
    store(rv, "vest", {"closure": "buttons", "buttons": 6}, [])
    builds = {}
    tmp = tempfile.mkdtemp()
    try:
        for v in (a, b_):
            select_version(rv, "vest", v)
            Gv = W.build_garment("vest", rv, m)
            pth = os.path.join(tmp, "person.json")
            with open(pth, "w") as f:
                json.dump(rv, f)
            with contextlib.redirect_stdout(io.StringIO()):
                W.main(["--only", "vest", "--measurements", pth, "--out", tmp, "--no-steps"])
            d_ = os.path.join(tmp, *Gv.folder.split("/"))
            builds[v] = (Gv, d_, sorted(os.listdir(os.path.join(d_, "pieces"))) if os.path.isdir(
                os.path.join(d_, "pieces")) else [])
        (Ga, da, pa), (Gb, db, pb) = builds[a], builds[b_]
        code = lambda G_: G_.stamp.split("#")[1].split(" ")[0]
        check(da != db and pa and pb and len(Ga.pieces) != len(Gb.pieces) and code(Ga) != code(Gb)
              and Ga.stamp.endswith(a) and Gb.stamp.endswith(b_) and len(pa) != len(pb),
              "two versions of the vest built one after the other: two folders (%s, %s), %d and %d pieces, "
              "stamp codes %s and %s, each stamp naming its version" % (
                  Ga.folder, Gb.folder, len(Ga.pieces), len(Gb.pieces), code(Ga), code(Gb)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    check(versions(rv, "vest") == [OLD_NAME, a, b_] and current_version(rv, "vest") == b_,
          "the person's file keeps all three versions and which one is selected")
    n_ = rename_version(rv, "vest", a, b_)
    check(n_ == b_ + " (2)" and versions(rv, "vest") == [OLD_NAME, n_, b_],
          "renaming to a name in use makes it unique ('%s') and keeps the order" % n_)
    delete_version(rv, "vest", b_)
    check(current_version(rv, "vest") is None and for_garment(rv, "vest")["options"] == defaults("vest")
          and folder(rv, "vest") == "vest",
          "deleting the selected version selects the standard design, built to the plain folder")
    delete_version(rv, "vest", n_)
    select_version(rv, "vest", OLD_NAME)
    check(json.dumps(rv, sort_keys=True) == flat,
          "back to the one old design: the person's file is written exactly as before versions")


def selftest():
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wardrobe as W
    here = os.path.dirname(os.path.abspath(__file__))
    raw, m = W.load_measurements(os.path.join(here, "..", "models", "measurements.json"))
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def checks_pass(G):
        return all((a >= b) if tol is None else abs(a - b) <= tol for _, a, b, tol in G.checks)

    # the long parts, side by side: they share nothing
    from concurrent.futures import ProcessPoolExecutor
    from garments import BUILDERS
    ex = ProcessPoolExecutor(max(2, min(8, (os.cpu_count() or 4) - 4)))
    apart = [ex.submit(_by_itself, f_) for f_ in ("_selftest_versions", "_selftest_folds", "_selftest_moves")]
    lined = [ex.submit(_lined_shell, g, pn, en) for g in ("winter_coat", "sport_coat") for pn, en in _lined_edges(g)]
    combos = [ex.submit(_combinations, g) for g in sorted(OPTIONS, key=lambda g: -len(OPTIONS[g]))]
    seams, sewn_on = [ex.submit(_seams_pulled, g) for g in BUILDERS], [ex.submit(_sewn_on_pulled, g) for g in BUILDERS]
    base = W.build_garment("vest", raw, m)
    n0 = len(base.pieces)
    # every combination of options drafts, passes its seam checks and refers only to real edges
    got = [f.result() for f in combos]
    odd = [b_ for _, bad_ in got for b_ in bad_]
    check(not odd, "%d option combinations of %d garments draft with every seam check passing %s" % (sum(n_ for n_, _ in got), len(OPTIONS), odd[:5]))
    # shared parts (IMPROVEMENTS.md, 24): the tops take the sleeve kinds TAKES lists, each
    # drafted once (garments.sleeve_with_end): a cuffed blouse has the shirt's cuff, and the
    # finished sleeve is as long hemmed, cuffed or banded
    sleeved = [g for g in TAKES if "sleeve" in TAKES[g]]
    offered = {g: [v for v, _ in dict((o[0], o[4]) for o in OPTIONS[g])["sleeves"]] for g in sleeved}
    shirt_cuff = next(pc for pc in W.build_garment("shirt", raw, m).pieces if pc.name == "CUFF")
    lens, same_cuff = {}, True
    for g in sleeved:
        for k in offered[g]:
            if not k.startswith("long"):
                continue
            r = copy.deepcopy(raw)
            store(r, g, {"sleeves": k}, [])
            G = W.build_garment(g, r, m)
            fin = dict(G.finished)
            lens.setdefault(g, set()).add(round(fin.get("sleeve length", fin.get("sleeve length from shoulder", 0)), 1))
            cuff = next((pc for pc in G.pieces if pc.name == "CUFF"), None)
            if k == "long_cuff":
                same_cuff &= cuff is not None and abs(cuff.edge_len("sleeve edge") - shirt_cuff.edge_len("sleeve edge")) < 0.01
    check(offered == {g: TAKES[g]["sleeve"] for g in sleeved} and same_cuff and
          all(len(v) == 1 for g, v in lens.items() if g != "pajamas"),
          "the tops offer the sleeves they take (%s); a cuffed sleeve has the shirt's cuff; long, cuffed and "
          "banded sleeves finish the same length" % ", ".join("%s %d" % (g, len(v)) for g, v in offered.items()))
    # collars the same way (2026-11-28): each garment offers the collars it takes, drafted by the
    # shared functions; the summer jacket's stand-up collar is the vest's, fitted to its neckline
    col_off = {g: [v for v, _ in dict((o[0], o[4]) for o in OPTIONS[g])["collar"]] for g in TAKES
               if "collar" in TAKES[g]}
    r = copy.deepcopy(raw)
    from output_safety import failed_checks
    told = []
    for key in ("winter_coat", "work_coat", "work_coat_hood"):
        store(r, key, {"closure": "buttons", "buttons": 6}, [])
        Gs = W.build_garment(key, r, m)
        fr_ = next(p for p in Gs.pieces if p.name == "FRONT")
        words = " ".join([Gs.blurb] + Gs.notions + fr_.info + [t for s in Gs.steps for t in [s["title"]] + list(s["body"])]).lower()
        if (failed_checks(Gs) or len(fr_.buttons) != 6 or "front edge" not in fr_.edge_names() or any("STORM" in p.name for p in Gs.pieces)
                or " zip" in words or "storm flap" in words or "6 snaps" not in words):
            told.append(key)
        store(r, key, {}, [])
    check(not told, "the winter and work coats with a front of 6 snaps: every seam check passes, no storm flap, no word of a zip %s" % told)
    store(r, "summer_jacket", {"collar": "stand"}, [])
    Gs = W.build_garment("summer_jacket", r, m)
    sc = next((pc for pc in Gs.pieces if pc.name == "STAND COLLAR"), None)
    neck = sum(pc.edge_len("neck") for pc in Gs.pieces if pc.name in ("FRONT", "BACK"))
    zips = [n_ for n_ in Gs.notions if "zip" in n_]
    r2 = copy.deepcopy(raw)
    store(r2, "jacket", {"flaps": True}, [])
    Gj = W.build_garment("jacket", r2, m)
    fl = next((pc for pc in Gj.pieces if pc.name == "POCKET FLAP"), None)
    lp_ = next((pc for pc in Gj.pieces if pc.name == "LOWER POCKET"), None)
    check(col_off == {g: TAKES[g]["collar"] for g in col_off} and sc is not None
          and abs(sc.edge_len("neck") - neck) < 2 and fl is not None and lp_ is not None
          and any(st == "pocket" for _, st in next(pc for pc in Gj.pieces if pc.name == "FRONT").lines)
          and any("Pocket flaps" in str(s) for s in Gj.steps),
          "collars are offered as each garment takes them (%s); the summer jacket's stand-up collar fits its "
          "neckline (%.1f / %.1f mm, %s); the chore jacket's flaps: a FLAP LINE, the shared flap and its step"
          % (", ".join("%s %d" % (g, len(v)) for g, v in col_off.items()),
             sc.edge_len("neck") if sc else 0, neck, zips[0] if zips else "no zip"))
    r = copy.deepcopy(raw)
    store(r, "vest", {"collar": "none", "lower_pockets": False, "chest_pocket": False}, [])
    G = W.build_garment("vest", r, m)
    names = [pc.name for pc in G.pieces]
    check(len(G.pieces) == n0 - 4 and "STAND COLLAR" not in names and "LOWER POCKET" not in names,
          "vest without collar and pockets: %d pieces instead of %d" % (len(G.pieces), n0))
    check(G.stamp != base.stamp, "the stamp code changes with the design (%s vs %s)" % (
        G.stamp.split("#")[-1], base.stamp.split("#")[-1]))
    r = copy.deepcopy(raw)
    store(r, "vest", {"closure": "buttons", "buttons": 7}, [])
    G = W.build_garment("vest", r, m)
    fr = next(pc for pc in G.pieces if pc.name == "FRONT")
    check(len(fr.buttons) == 7 and len(fr.holes) == 7 and not any("zip" in n for n in G.notions),
          "vest with 7 buttons: 7 buttons + 7 buttonholes marked, no zip in the notions")
    # an outline edit: the handle point moves by d, far points stay, the fold stays straight
    fr0 = next(pc for pc in base.pieces if pc.name == "FRONT")
    bk0 = next(pc for pc in base.pieces if pc.name == "BACK")
    run = fr0.edge_runs("side")[0]
    mid = (run[0] + run[-1]) / 2
    hemc = max(bk0.seam, key=lambda p: p[1] - 10 * abs(p[0]))        # back hem at the CB fold
    r = copy.deepcopy(raw)
    store(r, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [20, 0], "r": 150},
                          {"piece": "BACK", "at": list(hemc), "d": [30, 40], "r": 100}], link=False)
    G = W.build_garment("vest", r, m)
    fr = next(pc for pc in G.pieces if pc.name == "FRONT")
    bk = next(pc for pc in G.pieces if pc.name == "BACK")
    near = min(np.hypot(*(np.array(fr.seam) - (mid + [20, 0])).T))
    same = min(np.hypot(*(np.array(fr.seam) - fr0.seam[0]).T))
    check(near < 0.5 and same < 1e-6, "dragging the middle of the front side seam 20 mm: the point "
          "is there (%.2f mm off), the far corner did not move" % near)
    cb = [p for p in bk.seam if abs(p[0]) < 1e-6]
    check(max(p[1] for p in cb) > hemc[1] + 39 and all(abs(a[0]) < 1e-6 and abs(b[0]) < 1e-6
                                                         for a, b in bk.fold),
          "a handle on the CB fold only slides along it: the back is 40 mm longer, the fold still straight")
    check(any("FRONT side" in n and "BACK side" in n for n in G.design_notes),
          "the changed side seam is reported with the edge it is sewn to")
    for n in G.design_notes:
        print("        " + n)
    # the same move on both pieces of a seam: they still match, so no warning
    runb = bk0.edge_runs("side")[0]
    r3 = copy.deepcopy(raw)
    store(r3, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [-15, 0], "r": 180},
                           {"piece": "BACK", "at": list((runb[0] + runb[-1]) / 2), "d": [-15, 0], "r": 180}],
          link=False)
    G3 = W.build_garment("vest", r3, m)
    check(not G3.design_notes and len(G3.design_info) == 2,
          "both side seams moved the same way: no warning, the new lengths are listed (%s)" %
          "; ".join(G3.design_info))
    # linked seams (the default): ONE point on the front side seam moves the back's too, and
    # one on the front's CF edge moves the facing's identically
    cfrun = fr0.edge_runs("cf")[0]
    cfm = (cfrun[0] + cfrun[-1]) / 2
    r4 = copy.deepcopy(raw)
    store(r4, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [-18, 6], "r": 160},
                           {"piece": "FRONT", "at": list(cfm), "d": [-12, 0], "r": 200}])
    G4 = W.build_garment("vest", r4, m)
    p4 = {pc.name: pc for pc in G4.pieces}
    linked = sorted(e["piece"] for e in G4.design_linked)
    check(linked == ["BACK", "FRONT FACING"] and not G4.design_notes and
          abs(p4["FRONT"].edge_len("side") - p4["BACK"].edge_len("side")) < 3 and
          abs(p4["FRONT"].edge_len("cf") - p4["FRONT FACING"].edge_len("cf")) < 0.5 and
          abs(p4["BACK"].edge_len("side") - bk0.edge_len("side")) > 0.5,
          "linked seams: a point on the front side seam and one on its CF edge also move %s; no "
          "mismatch warnings (side %.0f / %.0f mm, CF %.0f / %.0f mm)" % (
              " and ".join(linked), p4["FRONT"].edge_len("side"), p4["BACK"].edge_len("side"),
              p4["FRONT"].edge_len("cf"), p4["FRONT FACING"].edge_len("cf")))
    xs = lambda pc: min(p[0] for p in pc.seam)
    check(abs(xs(p4["FRONT"]) - xs(p4["FRONT FACING"])) < 0.5 and xs(p4["FRONT"]) < -11,
          "the facing's CF edge is the front's CF edge, moved the same 12 mm")
    # every garment: a point on each two-edge seam leaves no mismatch behind
    rw, mw = W.load_measurements(os.path.join(here, "..", "models", "womens_sample.json"))
    got = [f.result() for f in seams]
    n, bad = sum(n_ for n_, _ in got), [b_ for _, bad_ in got for b_ in bad_]
    for b_ in bad[:8]:
        print("        " + b_)
    check(not bad, "all garments: a 12 mm outward pull on each of %d seam edges moves its partner "
          "too and leaves no two-edge seam mismatched" % n)
    # sewn-on pieces follow: sleeve cap, collar on its stand, hood, waistband
    def pulled(g, piece, edge, d=14.0, cfg=None, frac=0.5):
        return _pulled(g, piece, edge, d, cfg or rw, mw, frac)
    a0, a1, Gx = pulled("shirt", "FRONT", "armhole", -14.0)
    ah = lambda P_: sum(P_[n_].edge_len("armhole") for n_ in ("FRONT", "YOKE", "BACK"))
    check(abs((a1["SLEEVE"].edge_len("cap") - ah(a1)) - (a0["SLEEVE"].edge_len("cap") - ah(a0))) < 0.3
          and abs(ah(a1) - ah(a0)) > 3 and not Gx.design_notes and
          abs(a1["SLEEVE"].edge_len("underarm front") - a1["SLEEVE"].edge_len("underarm back")) < 0.5,
          "shirt armhole scooped 14 mm deeper (+%.0f mm): the sleeve cap is re-drafted to it (%.0f -> %.0f mm, "
          "same ease), underarm seams still equal, no warning" % (
              ah(a1) - ah(a0), a0["SLEEVE"].edge_len("cap"), a1["SLEEVE"].edge_len("cap")))
    a0, a1, Gx = pulled("shirt", "FRONT", "neck", -10.0, frac=0.4)
    nk = lambda P_: P_["FRONT"].edge_len("neck") + P_["YOKE"].edge_len("neck")
    check(abs(a1["COLLAR STAND"].edge_len("neck") - a0["COLLAR STAND"].edge_len("neck") - (nk(a1) - nk(a0))) < 0.3
          and abs(nk(a1) - nk(a0)) > 2 and not Gx.design_notes and
          abs(a1["COLLAR"].edge_len("neck") / a1["COLLAR STAND"].edge_len("top") -
              a0["COLLAR"].edge_len("neck") / a0["COLLAR STAND"].edge_len("top")) < 0.002,
          "shirt neckline lowered 10 mm (+%.0f mm): the collar stand follows, and the collar follows the "
          "stand (%.0f -> %.0f mm)" % (nk(a1) - nk(a0), a0["COLLAR"].edge_len("neck"), a1["COLLAR"].edge_len("neck")))
    a0, a1, Gx = pulled("tee", "FRONT", "neck", -12.0)
    nk = lambda P_: P_["FRONT"].edge_len("neck") + P_["BACK"].edge_len("neck")
    check(abs(a1["NECKBAND"].edge_len("long edge") / 2 / nk(a1) - 0.85) < 0.004 and nk(a1) - nk(a0) > 2
          and not Gx.design_notes,
          "T-shirt neckline lowered: the neckband is still 85%% of it (%.0f mm of %.0f)" % (
              a1["NECKBAND"].edge_len("long edge") / 2, nk(a1)))
    a0, a1, Gx = pulled("pants", "BACK", "waist", 12.0)
    wst = lambda P_: P_["FRONT"].edge_len("waist") + P_["BACK"].edge_len("waist")
    dw = wst(a1) - wst(a0)
    check(abs(a1["WAISTBAND LEFT"].edge_len("waist seam") - a0["WAISTBAND LEFT"].edge_len("waist seam") - dw) < 0.3
          and abs(a1["WAISTBAND RIGHT"].edge_len("waist seam") - a0["WAISTBAND RIGHT"].edge_len("waist seam") - dw) < 1.0
          and abs(dw) > 1 and not any("WAISTBAND" in x for x in Gx.design_notes),
          "trouser back waist raised (%+.0f mm): both waistband halves follow" % dw)
    a0, a1, Gx = pulled("winter_coat", "BACK", "armhole", -12.0)
    check(abs(a1["BACK LINING"].edge_len("armhole") - a1["BACK"].edge_len("armhole")) < 0.5 and
          abs(a1["SLEEVE LINING"].edge_len("cap") - a1["SLEEVE"].edge_len("cap")) < 0.5 and
          abs(a1["SLEEVE"].edge_len("cap") - a0["SLEEVE"].edge_len("cap")) > 2 and not Gx.design_notes,
          "winter coat back armhole deepened: the back lining follows the shell, and sleeve and sleeve "
          "lining are both re-drafted (cap %.0f -> %.0f mm)" % (
              a0["SLEEVE"].edge_len("cap"), a1["SLEEVE"].edge_len("cap")))
    got = [f.result() for f in sewn_on]
    n, lin, bad = sum(r_[0] for r_ in got), sum(r_[1] for r_ in got), [b_ for r_ in got for b_ in r_[2]]
    for b_ in bad[:8]:
        print("        " + b_)
    check(not bad, "all garments: after a 10 mm pull on each of %d edges that a sleeve, collar, hood or "
          "waistband is sewn to, that piece still fits the shell (%d of the pulls leave a note about a "
          "lining seam on the lined coats)" % (n, lin))
    check(lin == 0, "none of those pulls on a shell piece leaves a lining seam that does not fit "
                    "(IMPROVEMENTS.md, 7)")

    # linings follow the shell everywhere: after a pull on every edge of every lined shell piece,
    # each lining point is where it was drafted relative to the shell point it sits behind
    got = [f.result() for f in lined]
    worst, n7, lin7 = max(r_[0] for r_ in got), sum(r_[1] for r_ in got), sum(r_[2] for r_ in got)
    fold7 = next((r_[3] for r_ in got if r_[3]), [])
    check(worst <= 2.0 and lin7 == 0,
          "winter coat and sport coat: after a 10 mm pull on each of %d shell edges, every lining seam is "
          "still where it was drafted behind the shell (worst %.2f mm off), and every lining note left is "
          "explained by a lining cut on the fold" % (n7, worst))
    check(fold7 and "BACK LINING" in fold7[0],
          "a lining cut on the fold says why it cannot follow a shaped centre back: %s" % (fold7 or ["none"])[0][:100])
    area = lambda pts: abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                               for i in range(len(pts)))) / 2
    check(area(fr.cutline) > area(fr.seam) > area(fr0.seam), "the cut line follows the edited seam line")
    r2 = copy.deepcopy(r)
    r2["design"]["vest"]["edits"].append({"piece": "SLEEVE", "at": [0, 0], "d": [5, 5], "r": 50})
    G = W.build_garment("vest", r2, m)
    check(any("no such piece" in n for n in G.design_notes), "an edit for a piece the design no longer has is skipped and reported")

    # ---- marks inside a piece (IMPROVEMENTS.md, 6)
    import labels
    import preview

    def front_mark(G, name):
        fr_ = next(p for p in G.pieces if p.name == "FRONT")
        g_ = next(g for g in marks(fr_) if g["name"] == name)
        return fr_, mark_points(fr_, g_, with_texts=False), g_
    fr0, cp0, _ = front_mark(base, "CHEST POCKET")
    r3 = copy.deepcopy(raw)
    store(r3, "vest", {}, [{"piece": "FRONT", "mark": "CHEST POCKET", "d": [20, 0]}])
    G = W.build_garment("vest", r3, m)
    fr3, cp3, g3 = front_mark(G, "CHEST POCKET")
    lab0 = [t for t in fr0.texts if t[1] == "CHEST POCKET"][0][0]
    lab3 = [t for t in fr3.texts if t[1] == "CHEST POCKET"][0][0]
    check(np.allclose(cp3 - cp0, [20, 0]) and np.allclose(np.asarray(lab3) - lab0, [20, 0]) and not G.design_notes
          and mark_clearance(fr3, g3) >= MARK_CLEAR and np.allclose(fr3.seam, fr0.seam),
          "the vest's chest pocket dragged 20 mm: its placement and its words moved 20 mm, it is still "
          "%.0f mm inside the front, and the outline did not change" % mark_clearance(fr3, g3))
    sketch = lambda G_: [(k_, np.round(np.asarray(q_, float), 1).tolist(), st_) for k_, q_, st_ in preview.views(G_)["front"]]
    check(sketch(G) != sketch(base) and len(sketch(G)) == len(sketch(base)),
          "the garment sketch shows the chest pocket in its new place")
    lay = labels.Layout()
    lay.add_piece(fr3, 0.0, 0.0)
    lay.solve()
    boxes, clash = [], False
    for d_ in lay.placed:
        clash |= any(labels._sat(d_["corners"], q_) for q_ in boxes)
        boxes.append(d_["corners"])
    check(lay.placed and not clash, "the front's print labels are still placed without overlap (%d labels)" % len(lay.placed))
    D3 = for_garment(r3, "vest")
    check(D3["edits"] == [{"piece": "FRONT", "mark": "CHEST POCKET", "d": [20.0, 0.0]}],
          "a moved mark is saved in the person's file and read back as it was")

    # marks follow the outline: the front side seam pulled in by 25 mm beside the lower pocket
    _, lp0, _ = front_mark(base, "POCKET")
    run = fr0.edge_runs("side")[0]
    ys = lp0[:, 1]
    at = min(run, key=lambda q: abs(q[1] - (ys.min() + ys.max()) / 2))
    r4 = copy.deepcopy(raw)
    store(r4, "vest", {}, [{"piece": "FRONT", "at": [float(at[0]), float(at[1])], "d": [-25, 0], "r": 150}], link=False)
    G = W.build_garment("vest", r4, m)
    fr4, lp4, g4 = front_mark(G, "POCKET")
    _, cp4, _ = front_mark(G, "CHEST POCKET")
    dx = float(np.mean(lp4[:, 0] - lp0[:, 0]))
    gap = lambda fr_, q_: min(float(np.hypot(*(np.asarray(r_) - p_))) for r_ in fr_.edge_runs("side")[0] for p_ in q_)
    g0, g4 = gap(fr0, lp0), gap(fr4, lp4)
    gr0, gr4 = np.subtract(*fr0.grain[::-1]), np.subtract(*fr4.grain[::-1])
    check(-25 < dx < -1 and g0 - 25 < g4 < g0 and g4 >= MARK_CLEAR and np.allclose(lp4 - lp0, lp4[0] - lp0[0])
          and np.abs(cp4 - cp0).max() < 1 and abs(math.atan2(gr0[1], gr0[0]) - math.atan2(gr4[1], gr4[0])) < 1e-6,
          "the side seam pulled 25 mm in beside the lower pocket (%.0f mm away): the pocket moves %.0f mm with "
          "it, unchanged in shape, and is still %.0f mm clear; the chest pocket, further away, stays; the grain "
          "arrow keeps its direction" % (g0, dx, g4))
    # a mark pushed over the edge gets a note
    r5 = copy.deepcopy(raw)
    store(r5, "vest", {}, [{"piece": "FRONT", "mark": "CHEST POCKET", "d": [200, 0]}])
    G = W.build_garment("vest", r5, m)
    check(any("CHEST POCKET" in n_ for n_ in G.design_notes),
          "the chest pocket pushed over the armhole gets a note: %s" % (G.design_notes[:1] or ["none"])[0][:90])
    # button rows: the top button dragged down 40 mm respaces the row; a sideways drag does nothing
    rb = copy.deepcopy(raw)
    store(rb, "vest", {"closure": "buttons", "buttons": 6}, [])
    Gb0 = W.build_garment("vest", rb, m)
    store(rb, "vest", {"closure": "buttons", "buttons": 6},
          [{"piece": "FRONT", "mark": "buttons", "d": [0, 40], "end": "first"},
           {"piece": "FRONT", "mark": "buttons", "d": [30, 0]}])
    Gb = W.build_garment("vest", rb, m)
    yb0 = sorted(p_[1] for p_, _ in next(p for p in Gb0.pieces if p.name == "FRONT").buttons)
    frb = next(p for p in Gb.pieces if p.name == "FRONT")
    yb = sorted(p_[1] for p_, _ in frb.buttons)
    xb = [p_[0] for p_, _ in frb.buttons]
    gaps = np.diff(yb)
    check(abs(yb[0] - yb0[0] - 40) < 0.01 and abs(yb[-1] - yb0[-1]) < 0.01 and gaps.max() - gaps.min() < 0.01
          and max(abs(x_) for x_ in xb) < 0.01 and len(frb.holes) == 6,
          "the top button dragged 40 mm down: the row is respaced evenly to the bottom one (%.0f -> %.0f mm "
          "apart), and dragging the row sideways leaves it on the centre front" % (np.diff(yb0)[0], gaps[0]))
    r6 = copy.deepcopy(raw)
    store(r6, "vest", {"chest_pocket": False}, [{"piece": "FRONT", "mark": "CHEST POCKET", "d": [10, 0]}])
    G = W.build_garment("vest", r6, m)
    check(any("does not have it" in n_ for n_ in G.design_notes),
          "a moved mark the design no longer has (chest pocket switched off) is skipped and reported")

    for f in apart:
        for cond, what in f.result():
            check(cond, what)
    ex.shutdown()
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(selftest())
