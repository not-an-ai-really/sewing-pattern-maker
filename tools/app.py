#!/usr/bin/env python3
"""
app.py — "Sewing Pattern Maker": a windowed front end for the whole toolkit, for people who
never want to see a command line. Packaged into one SewingPatternMaker.exe by build_exe.bat.

    python tools\\app.py                      # the window
    python tools\\app.py --tool wardrobe ...  # run a command-line tool (the .exe does the same:
    python tools\\app.py --tool paper ...     #  SewingPatternMaker.exe --tool keystone show ...)
    python tools\\app.py --tool keystone ...

Everything the app makes goes to  Documents\\Sewing Patterns\\ :
    people\\<name>.json            measurements (edit them in the app)
    <name>\\<garment>\\...          booklet (instructions), pieces, print PDF, projector frames
    projector\\gauge.png           the yardstick gauge
"""
import contextlib
import datetime
import glob
import io
import json
import os
import queue
import shutil
import sys
import threading
import time
import traceback
import types

# pictures are drawn off-screen (and on worker threads): never a GUI backend, which on a Mac
# must not be touched outside the main thread
os.environ.setdefault("MPLBACKEND", "Agg")
FROZEN = getattr(sys, "frozen", False)
if FROZEN and sys.platform == "darwin":
    # PyInstaller gives matplotlib a new empty folder at every start, so it would list every
    # font on the Mac again before the window shows (10 to 40 s). The Mac app's files don't
    # move between starts (the .exe unpacks to a new folder each time), so keep the list.
    try:
        _mpl = os.path.join(os.path.expanduser("~"), "Library", "Caches", "Sewing Pattern Maker", "matplotlib")
        os.makedirs(_mpl, exist_ok=True)
        os.environ["MPLCONFIGDIR"] = _mpl
    except OSError:
        pass
HERE = sys._MEIPASS if FROZEN else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
BUNDLED_MODELS = os.path.join(HERE, "models") if FROZEN else os.path.join(HERE, "..", "models")
ASSETS = os.path.join(HERE, "assets") if FROZEN else os.path.join(HERE, "..", "assets")

import lengths
import people
from output_safety import replace_dir as _replace_dir_impl
from version import APP_VERSION

APP_NAME = "Sewing Pattern Maker"
MM_PER_IN = 25.4


TOOL_MODULES = {
    "wardrobe": "wardrobe", "paper": "paper", "keystone": "keystone",
    "export": "export", "compare": "compare", "pdfpattern": "pdfpattern", "provenance": "provenance",
    "drape": "drape", "pattern_io": "pattern_io", "pdfjoin": "pdfjoin", "seamly": "seamly", "measures": "measures",
    "cutter": "cutter", "sizes": "sizes", "mesh": "mesh", "library": "library", "share": "share",
}


def run_tool(argv):
    """--tool <wardrobe|paper|keystone|export|compare|pdfpattern|pdfjoin|pattern_io|seamly|measures|cutter|sizes|mesh|library|share|provenance|drape> args... : a
    command-line tool, in-process (pdfpattern --selftest checks the PDF libraries made it into
    the .exe, provenance --bundled the licence texts)."""
    if not argv or argv[0] not in TOOL_MODULES:
        raise SystemExit("use --tool <%s> ..." % "|".join(TOOL_MODULES))
    name, rest = argv[0], argv[1:]
    import matplotlib
    matplotlib.use("Agg")
    mod = __import__(TOOL_MODULES[name])
    return mod.main(rest) or 0


def start_tool(args):
    """A command-line tool in a process of its own (a long job that must not freeze or take down
    the window): this program again, with --tool."""
    import subprocess
    cmd = [sys.executable] + ([] if FROZEN else [os.path.join(HERE, "app.py")]) + ["--tool"] + list(args)
    env = dict(os.environ)
    if FROZEN:
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"     # a full start, not a helper of this one
    return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


MAC = sys.platform == "darwin"


def open_path(p):
    """Open a file or folder the way a double-click would (Explorer / Finder / the default app)."""
    if sys.platform == "win32":
        os.startfile(p)
    else:
        import subprocess
        subprocess.Popen(["open" if MAC else "xdg-open", p])


def data_dir():
    import folders
    d = folders.base()
    os.makedirs(os.path.join(d, "people"), exist_ok=True)
    return d


DATA_WARNINGS = []          # unreadable files found at startup, shown once the window exists


def log_exception(context, exc=None):
    """Append a diagnostic to Documents/Sewing Patterns/app.log (never a person's pattern)."""
    try:
        path = os.path.join(data_dir(), "app.log")
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n[%s] %s %s\n" % (datetime.datetime.now().isoformat(timespec="seconds"),
                                        APP_VERSION, context))
            if exc is not None:
                traceback.print_exception(type(exc), exc, exc.__traceback__, file=f)
            else:
                traceback.print_exc(file=f)
    except OSError:
        pass


def _quarantine(path):
    """Move an unreadable file aside so the next save cannot overwrite it. -> new path or None."""
    if not os.path.exists(path):
        return None
    base, ext = os.path.splitext(path)
    dest = base + ".bad" + ext
    n = 2
    while os.path.exists(dest):
        dest = "%s.bad%d%s" % (base, n, ext)
        n += 1
    try:
        os.replace(path, dest)
        return dest
    except OSError:
        return None


# ------------------------------------------------------------------ garments + measurements

GARMENTS = [  # (key, title, one-line description, group)
    ("skirt", "A-line skirt", "Elastic waist, pockets. The easiest one.", "Women's"),
    ("blouse", "Shell blouse", "Bust darts, short sleeves, pulls on.", "Women's"),
    ("womens_shirt", "Button-up shirt", "Bust darts, collar on a stand, cuffs.", "Women's"),
    ("dress", "Shift dress", "Back zip; straight, A-line or cut at the waist.", "Women's"),
    ("womens_pants", "Pull-on pants", "Elastic waist, straight leg.", "Women's"),
    ("tee", "T-shirt", "Knit, crew neck, short sleeves.", "Men's & unisex"),
    ("sweatshirt", "Sweatshirt", "Knit fleece, crew neck, rib bands.", "Men's & unisex"),
    ("hoodie", "Hoodie", "Knit pullover, lined hood, kangaroo pocket.", "Men's & unisex"),
    ("pajamas", "Pajama set", "Camp-collar top and pull-on pants.", "Men's & unisex"),
    ("shirt", "Button-up shirt", "Collar on a stand, cuffs, yoke.", "Men's & unisex"),
    ("pants", "Trousers", "Flat front, zip fly, pockets.", "Men's & unisex"),
    ("jeans", "Jeans", "Five-pocket: yoke, coin pocket, patch back pockets.", "Men's & unisex"),
    ("shorts", "Shorts", "The trousers at a 9 in inseam.", "Men's & unisex"),
    ("vest", "Zip vest", "Stand collar, flap pockets.", "Men's & unisex"),
    ("summer_jacket", "Summer jacket", "Unlined coach jacket.", "Men's & unisex"),
    ("jacket", "Chore jacket", "Unlined, buttons, patch pockets.", "Men's & unisex"),
    ("work_coat", "Work coat", "Duck canvas, zip and storm flap.", "Men's & unisex"),
    ("work_coat_hood", "Work coat, hooded", "The work coat with a hood.", "Men's & unisex"),
    ("winter_coat", "Winter coat", "Hip length, hood, fully lined.", "Men's & unisex"),
    ("sport_coat", "Sport coat", "Tailored and lined. Advanced.", "Men's & unisex"),
]
MUSLINS = [
    ("muslin_top", "Fitting muslin: top", "A quick calico shirt block: back, fronts, long sleeves.", "Fitting muslins"),
    ("muslin_bodice", "Fitting muslin: bodice", "Women's darted bodice to the hip, with long sleeves.", "Fitting muslins"),
    ("muslin_pants", "Fitting muslin: trousers", "Trouser legs with balance lines; no fly or waistband.", "Fitting muslins"),
]
ALL_GARMENTS = GARMENTS + MUSLINS
_TITLES = [t for _, t, _, _ in ALL_GARMENTS]
# key -> its name in every list and message: two are called "Button-up shirt" on their cards
GLABEL = {k: t + (" (women's)" if g == "Women's" and _TITLES.count(t) > 1 else "") for k, t, _, g in ALL_GARMENTS}


def garment_of(name):
    """The key of a garment by its name in a list (GLABEL), or None."""
    return next((k for k, t in GLABEL.items() if t == name), None)

PAPERS = [
    ("letter", "US Letter"), ("a4", "A4"), ("a0", "A0 (tiled pages)"),
    ("roll36", "36 in roll"), ("roll24", "24 in roll"),
]
PAPER_LABEL = dict(PAPERS)
PAPER_BY_LABEL = {label: key for key, label in PAPERS}
FIT_TARGETS = ["All garments"] + list(GLABEL.values())
FIT_TARGET_KEY = {"All garments": "all", **{title: key for key, title in GLABEL.items()}}


def _shrink_argv(shrink):
    return ["--shrink", str(shrink).strip()] if str(shrink or "").strip() else []


def wardrobe_argv(keys, measurements, out, nap=False, width="", repeat="", uneven=False, shrink="", unit=None):
    argv = ["--only"] + list(keys) + ["--measurements", measurements, "--out", out]
    if unit:
        argv += ["--unit", unit]
    if nap:
        argv.append("--nap")
    if str(width).strip():
        argv += ["--width", str(width).strip()]
    if str(repeat).strip():
        argv += ["--repeat", str(repeat).strip()]
        if uneven:
            argv.append("--uneven")
    return argv + _shrink_argv(shrink)


# saved fabrics (IMPROVEMENTS.md 26): the Make page's fabric fields under a name, kept in the
# app's settings (the fabric shelf belongs to whoever sews on this computer, not to one body)
FABRIC_FIELDS = ("width", "nap", "repeat", "uneven", "shrink", "weight", "along", "across", "overhang")      # (the last four: cloth.py)


def fabric_names(settings):
    return sorted((settings.get("fabrics") or {}), key=str.lower)


def fabric_save(settings, name, fields):
    """Keep the fabric fields under `name` (replacing one of that name)."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("Give the fabric a name.")
    fab = dict(settings.get("fabrics") or {})
    fab[name] = {k: fields.get(k, False if k in ("nap", "uneven") else "") for k in FABRIC_FIELDS}
    settings["fabrics"] = fab
    return fab[name]


def fabric_get(settings, name):
    """The saved fields of a fabric (all of FABRIC_FIELDS), or None."""
    f = (settings.get("fabrics") or {}).get(name)
    if f is None:
        return None
    return {k: f.get(k, False if k in ("nap", "uneven") else "") for k in FABRIC_FIELDS}


def fabric_delete(settings, name):
    fab = dict(settings.get("fabrics") or {})
    fab.pop(name, None)
    settings["fabrics"] = fab


def paper_argv(keys, measurements, out, paper, trim=False, margin=None, blanks=True, cols=None,
               pieces=None, shrink=""):
    argv = ["--only"] + list(keys) + ["--measurements", measurements, "--out", out,
                                      "--paper", paper] + _shrink_argv(shrink)
    if trim:
        argv.append("--trim")
    if margin not in (None, ""):
        argv += ["--margin", str(margin)]
    if not blanks:
        argv.append("--no-blanks")
    if cols not in (None, ""):
        argv += ["--cols", str(cols)]
    if pieces:
        argv += ["--pieces"] + list(pieces)
    return argv


def export_argv(keys, measurements, out, formats=("svg", "dxf"), shrink=""):
    return (["--only"] + list(keys) + ["--measurements", measurements, "--out", out,
                                       "--format"] + list(formats) + _shrink_argv(shrink))


def parse_float_opt(text, what):
    t = str(text).strip().replace(",", ".")
    if not t:
        return None
    try:
        value = float(t)
    except ValueError:
        raise ValueError("%s must be a number, or blank for the default." % what)
    import math
    if not math.isfinite(value):
        raise ValueError("%s must be a finite number." % what)
    return value


def parse_int_opt(text, what):
    t = str(text).strip()
    if not t:
        return None
    try:
        n = int(t)
    except ValueError:
        raise ValueError("%s must be a whole number, or blank for the default." % what)
    if n < 1:
        raise ValueError("%s must be at least 1." % what)
    return n


# the projector's measurements as the settings keep them, in mm. Before 2026-12-27 they were kept as they were typed, in
# inches ("span_in", "sides", "corners", "check_in"): those are read once more
UI_PARTS = ("form", "design", "outfit", "projector", "3d")          # of the window's own test (SPM_UITEST)
PROJECTOR = {"span_mm": [1219.2], "sides_mm": [1219.2] * 4 + [1727.2], "corners_mm": [0.0, 0.0, 1219.2, 0.0, 1219.2, 685.8, 0.0, 685.8],
             "check_mm": [None, None]}
PROJECTOR_WAS = {"span_mm": "span_in", "sides_mm": "sides", "corners_mm": "corners", "check_mm": "check_in"}


def projector_mm(settings, key):
    """The stored lengths of one kind (mm; None = left empty), from the settings of any age."""
    want = PROJECTOR[key]
    try:
        have = settings.get(key)
        if have is not None:
            have = [None if v is None else float(v) for v in have]
        elif settings.get(PROJECTOR_WAS[key]) is not None:
            have = [parse_length(t, "in") for t in str(settings[PROJECTOR_WAS[key]]).replace(",", " ").split()]
    except (TypeError, ValueError):
        have = None
    return list(have) if have is not None and len(have) == len(want) else list(want)


def geom_tag(argv):
    import hashlib
    return hashlib.sha1(" ".join(argv).encode("utf-8")).hexdigest()[:8]


def viewer_files(path):
    if os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(path, "*.png")) +
                       glob.glob(os.path.join(path, "*.jpg")) +
                       glob.glob(os.path.join(path, "*.jpeg")))
        return files
    return [path] if os.path.exists(path) else []


def fit_values(raw):
    """{correction key: mm} from a person dict, as numbers."""
    out = {}
    for k, v in ((raw or {}).get("adjust") or {}).items():
        try:
            out[k] = float(v)
        except (TypeError, ValueError):
            pass
    return out


def fit_write(raw, target, style, adjust):
    """A copy of `raw` with the fit style for `target` and every correction in `adjust`.
    Corrections outside their allowed range are clamped; returns (raw, notes)."""
    import fit as fitmod
    out = dict(raw or {})
    fits = dict(out.get("fit") or {})
    if style in fitmod.FIT_STYLES:
        fits[target or "all"] = style
    out["fit"] = fits
    adj, notes = {}, []
    for k, v in (adjust or {}).items():
        if k not in fitmod.ADJ:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        lo, hi = fitmod.ADJ[k][5], fitmod.ADJ[k][6]
        if f < lo or f > hi:
            notes.append("%s %+.0f mm is outside %+d..%+d mm; saved at the limit." %
                         (fitmod.ADJ[k][1], f, lo, hi))
            f = max(lo, min(hi, f))
        n = int(round(f))
        if n:
            adj[k] = n
    if adj:
        out["adjust"] = adj
    else:
        out.pop("adjust", None)
    return out, notes


# what is typed and shown as a length, everywhere in the window (lengths.py: fractions, signs, units)
parse_length, format_length, range_text = lengths.parse, lengths.show, lengths.limits


from fit import has_bust_block  # noqa: E402


def visible_fields(data, keys):
    """The measurement fields the form shows for a person: without the women's ones unless
    the patterns use the darted block."""
    return [k for k in keys if has_bust_block(data) or k not in WOMENS_ONLY]


def update_estimated(old, new):
    """The "_estimated" list after an edit: a value you typed yourself (it differs from the
    estimate by more than 0.3 mm) or measured a second time is no longer an estimate."""
    est = list((old or {}).get("_estimated") or [])
    sec, mine = (new or {}).get("_second") or {}, (new or {}).get("_measured") or []
    keep = [k for k in est
            if k in new and k in old and abs(float(new[k]) - float(old[k])) <= 0.3 and k not in sec and k not in mine]
    return keep


def inline_issues(values, unit="mm"):
    """Validation messages for values already in mm, without the 'is missing' lines: the form
    shows empty fields itself and only comments on what has been typed."""
    import fit as fitmod
    women = any(values.get(k) is not None for k in
                ("high_bust", "apex_depth", "apex_span", "waist_hip"))
    return [i for i in fitmod.check_measurements(values, unit, women=women or None)
            if not i[2].rstrip().endswith("is missing.")]


def format_mm(mm, unit):
    if unit == "in":
        return "%.2f in" % (mm / MM_PER_IN)
    if unit == "cm":
        return "%.1f cm" % (mm / 10.0)
    return "%.0f mm" % mm


def preview_data(keys, measurements, nap=False, width=None, repeat="", uneven=False, shrink=""):
    """Finished measurements + yardage for the selected garments, without writing files."""
    import wardrobe
    raw, m = wardrobe.load_measurements(measurements)
    width_mm = wardrobe.parse_width(width) if str(width or "").strip() else None
    stripes = wardrobe.parse_repeat(repeat)
    shrink_ = wardrobe.parse_shrink(shrink)
    out = []
    for key in keys:
        G = wardrobe.build_garment(key, raw, m)
        if shrink_:
            wardrobe.add_shrinkage(G, *shrink_)          # the yardage of the larger pieces
        layouts = wardrobe.garment_layouts(G, nap=nap, width=width_mm, stripes=stripes, uneven=uneven)
        body = m.get("bust", m.get("chest")) if any(l_ == "bust" for l_, _ in G.finished) else m.get("chest")
        ease = {l_: v - body for l_, v in G.finished if l_ in ("chest", "top chest", "bust") and body}
        out.append(dict(key=key, title=G.title, finished=list(G.finished), ease=ease,
                        yards=wardrobe.yards(layouts[0]["total"]) if layouts else None,
                        notes=list(getattr(G, "layout_notes", []) or [])))
    return out


def pick_start(settings, env_page=None, env_tab=None, valid=("measure",)):
    if env_page in valid:
        return env_page
    tab = {"0": "measure", "1": "make", "2": "project", "3": "help"}.get(env_tab or "")
    if tab in valid:
        return tab
    page = (settings or {}).get("page")
    if page in valid:
        return page
    return "measure"


FIELDS = [  # (key, label, how to measure)
    ("height", "Height", "Standing, no shoes."),
    ("chest", "Bust / chest", "Around the fullest part of the bust or chest, tape level."),
    ("high_bust", "High bust (women)", "Around the chest high under the arms, above the bust."),
    ("waist_body", "Waist", "Natural waist: where you bend sideways."),
    ("seat", "Hips", "Around the fullest part of the hips and seat."),
    ("neck", "Neck", "Around the base of the neck."),
    ("shoulder", "Shoulder width", "Across the back from shoulder point to shoulder point."),
    ("nape_waist", "Back length", "Bone at the back of the neck, down the spine to the waist."),
    ("apex_depth", "Bust depth (women)", "Side of the neck (where a necklace sits) straight down to the bust point."),
    ("apex_span", "Bust point to bust point", "Straight across between the two bust points."),
    ("waist_hip", "Waist to hip", "At the side: waist down to the fullest part of the hips."),
    ("sleeve", "Arm length", "Shoulder point to wrist bone, arm hanging."),
    ("bicep", "Upper arm", "Around the upper arm at its fullest."),
    ("wrist", "Wrist", "Around the wrist bones."),
    ("pant_waist", "Pants waist", "Where you like your pants to sit."),
    ("inseam", "Inside leg", "Crotch to the floor (or to where pants should end)."),
    ("rise", "Seated rise", "Sitting on a hard chair: side of the waist straight down to the seat."),
    ("thigh", "Thigh (if you like)", "Around the fullest part of one thigh, just below the crotch. Empty: an average is used."),
    ("crotch_length", "Crotch length (if you like)", "From the waist in front, between the legs, up to the waist at the back, where your pants "
     "sit; not pulled tight. Empty: an average is used."),
    ("skirt_length", "Skirt length", "Waist down to where the skirt should end."),
    ("dress_length", "Dress length", "Back neck bone down to where the dress should end."),
]
WOMENS_ONLY = {"high_bust", "apex_depth", "apex_span", "waist_hip", "skirt_length", "dress_length"}
MAY_BE_EMPTY = WOMENS_ONLY | {"thigh", "crotch_length"}
SECTIONS = [  # (title, picture (diagrams.DIAGRAMS), field keys in the order of their numbers)
    ("Upper body", "body_upper", ["chest", "high_bust", "neck", "shoulder", "apex_depth", "apex_span",
                                  "bicep", "wrist"]),
    ("Waist, hips and legs", "body_lower", ["waist_body", "seat", "pant_waist", "waist_hip", "rise", "thigh", "crotch_length"]),
    ("Lengths", "body_lengths", ["height", "nape_waist", "sleeve", "inseam", "skirt_length", "dress_length"]),
]


def seed_people():
    """First run: put the two sample people in Documents\\Sewing Patterns\\people."""
    pdir = os.path.join(data_dir(), "people")
    if not any(f.endswith(".json") for f in os.listdir(pdir)):
        for src, name in (("womens_sample.json", "Sample woman"), ("mens_sample.json", "Sample man")):
            p = os.path.join(BUNDLED_MODELS, src)
            if os.path.exists(p):
                shutil.copy(p, os.path.join(pdir, name + ".json"))


def sample_person(women):
    """-> (name, data): the app's Sample woman / Sample man as typed in now, to start a new person
    from; the stock sample when that person was deleted or can't be read. Only the measurements
    and shape: fit corrections, designs and what has been checked belong to the one they were
    made for. For the new person every number is an estimate until it is measured."""
    name = "Sample woman" if women else "Sample man"
    try:
        data = load_person(name)
    except (OSError, ValueError):
        with open(os.path.join(BUNDLED_MODELS, "womens_sample.json" if women else "mens_sample.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
    for k in list(data):
        if k in ("fit", "adjust", "adjust_garment", "design", "outfits", "cloth", "sewn", "_checks", "_person", "_name", "_second", "_measured"):
            data.pop(k)
    data["_size"], data["_estimated"] = "the " + name, [k for k, _, _ in FIELDS if data.get(k) is not None]
    return name, data


def list_people():
    pdir = os.path.join(data_dir(), "people")
    return sorted(os.path.splitext(f)[0] for f in os.listdir(pdir) if f.endswith(".json"))


def person_path(name):
    return os.path.join(data_dir(), "people", name + ".json")


def load_person(name):
    return people.read(person_path(name))


def save_person(name, data):
    """A whole person's file: a new person. What a page or window changes goes through people.update."""
    people.write(person_path(name), data)


def _write_json(path, data):
    """Write JSON through a temp file so a crash cannot leave a half-written person."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _replace_dir(src, dst):
    """Swap a finished build directory into place (shared with wardrobe.py)."""
    return _replace_dir_impl(src, dst)


def load_settings():
    path = None
    try:
        path = os.path.join(data_dir(), "settings.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("settings must be a JSON object")
        return data
    except FileNotFoundError:
        return {}
    except Exception as ex:
        kept = _quarantine(path) if path else None
        DATA_WARNINGS.append("The settings file could not be read%s. %s" % (
            (" and was moved to " + kept) if kept else "", ex))
        log_exception("reading " + (path or "settings.json"), ex)
        return {}


def save_settings(s):
    _write_json(os.path.join(data_dir(), "settings.json"), s)


# ------------------------------------------------------------------ the window

def windows_dark_mode():
    """True when Windows apps are set to dark (Settings > Personalisation > Colours)."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:
        return False


def system_dark_mode():
    """True when the computer's apps are set to dark: Windows (above) or macOS (System
    Settings > Appearance)."""
    if MAC:
        try:
            import subprocess
            r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                               capture_output=True, text=True, timeout=3)
            return r.stdout.strip().lower() == "dark"
        except Exception:
            return False
    return windows_dark_mode()


def wheel_units(delta):
    """Scroll steps for a <MouseWheel> event's delta. Windows (and Tk 9 everywhere) sends 120
    a notch; Tk 8.6 on macOS sends small numbers (1, 2, ... a notch, many small ones from a
    trackpad), which divided by 120 would never scroll."""
    if MAC and abs(delta) < 120:
        return -delta
    return int(-delta / 120)


def ui_fonts(families):
    """(text font, display font, fixed-width font) for the window, from the installed families."""
    if MAC:
        ui = next((f for f in ("SF Pro Text", "SF Pro", "Helvetica Neue") if f in families), "Helvetica")
        return ui, ("SF Pro Display" if "SF Pro Display" in families else ui), "Menlo"
    ui = "Segoe UI Variable Text" if "Segoe UI Variable Text" in families else "Segoe UI"
    return ui, ("Segoe UI Variable Display" if "Segoe UI Variable Display" in families else ui), "Cascadia Mono"


def draw_nav_icon(name, n, colour):
    """A sidebar icon drawn in lines (PIL RGBA, n x n): used where the Windows icon font is
    missing (macOS). name: measure (a ruler), fit (a figure), make (scissors), project (a
    projector), outfit (a shirt), help (a question mark in a circle)."""
    from PIL import Image, ImageDraw, ImageFont
    k = 4                                    # drawn 4x and scaled down: smooth edges
    big = n * k
    u = big / 24.0                           # a 24-unit grid, like icon fonts
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    lw = max(1, int(round(1.7 * u)))
    P = lambda *xy: [(x * u, y * u) for x, y in zip(xy[::2], xy[1::2])]
    ring = lambda cx, cy, r: d.ellipse(((cx - r) * u, (cy - r) * u, (cx + r) * u, (cy + r) * u),
                                       outline=colour, width=lw)
    if name == "measure":
        d.rounded_rectangle((2 * u, 8 * u, 22 * u, 17 * u), radius=1.5 * u, outline=colour, width=lw)
        for i, x in enumerate(range(6, 20, 3)):
            d.line(P(x, 8, x, 11.5 if i % 2 else 13.5), fill=colour, width=lw)
    elif name == "fit":
        ring(12, 5.5, 3)
        d.line(P(5.5, 21.5, 7, 13.5, 9.5, 11, 14.5, 11, 17, 13.5, 18.5, 21.5), fill=colour, width=lw, joint="curve")
    elif name == "outfit":
        d.line(P(9, 3.5, 3, 7, 5, 12, 7.5, 11, 7.5, 21, 16.5, 21, 16.5, 11, 19, 12, 21, 7, 15, 3.5, 12, 6.5, 9, 3.5), fill=colour, width=lw, joint="curve")
    elif name == "make":
        ring(7, 18, 3)
        ring(17, 18, 3)
        d.line(P(8.8, 15.6, 17, 3), fill=colour, width=lw)
        d.line(P(15.2, 15.6, 7, 3), fill=colour, width=lw)
    elif name == "project":
        d.rounded_rectangle((2.5 * u, 7 * u, 21.5 * u, 17 * u), radius=2 * u, outline=colour, width=lw)
        ring(15, 12, 3)
        d.line(P(6, 10.5, 9, 10.5), fill=colour, width=lw)
        d.line(P(6, 19.5, 6, 17.5), fill=colour, width=lw)
        d.line(P(18, 19.5, 18, 17.5), fill=colour, width=lw)
    else:                                    # help
        ring(12, 12, 9.5)
        try:
            f = ImageFont.load_default(size=int(13 * u))
            d.text((12 * u, 12.4 * u), "?", font=f, fill=colour, anchor="mm")
        except Exception:
            d.line(P(12, 14, 12, 15), fill=colour, width=lw)
    return im.resize((n, n), Image.LANCZOS)


PALETTES = {
    # accent = the Sun Valley theme's own accent, so cards, toggles and buttons match
    False: dict(bg="#f3f3f3", side="#ebebeb", card="#ffffff", hover="#e3e3e3", border="#e1e1e1",
                text="#1a1a1a", sub="#5f5f5f", accent="#005fb8", on_accent="#ffffff", accent_soft="#e5f1fb",
                log="#ffffff"),
    True: dict(bg="#202020", side="#1a1a1a", card="#2b2b2b", hover="#2d2d2d", border="#3a3a3a",
               text="#f2f2f2", sub="#a8a8a8", accent="#57c8ff", on_accent="#000000", accent_soft="#1d3a4c",
               log="#1c1c1c"),
}


def gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog, font as tkfont
    from PIL import Image, ImageDraw, ImageFont, ImageTk

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SewingPatternMaker.App")
        except Exception:
            pass
    seed_people()
    settings = load_settings()
    fresh = not settings                                      # the very first start: the first steps open by themselves
    dark = {"light": False, "dark": True}.get(os.environ.get("SPM_THEME", ""), system_dark_mode())
    C = PALETTES[dark]

    root = tk.Tk()
    root.title("%s %s" % (APP_NAME, APP_VERSION))
    root.withdraw()
    try:
        root.iconbitmap(default=os.path.join(ASSETS, "icon.ico"))
    except Exception:
        pass
    if MAC:
        # Tk on a Mac counts 72 points to the inch, so the 12-point text laid out for Windows
        # (96 to the inch) would come out a quarter smaller; 1.15 gives the Mac's own ~14 pt
        # text while the layout's pixel sizes stay as they are (kdpi below stays 1)
        try:
            root.tk.call("tk", "scaling", 1.15)
            root.iconphoto(True, tk.PhotoImage(file=os.path.join(ASSETS, "icon.png")))
        except Exception:
            pass
    kdpi = max(1.0, root.winfo_fpixels("1i") / 96.0)
    S = lambda px: int(px * kdpi)
    try:
        import sv_ttk
        sv_ttk.set_theme("dark" if dark else "light")
    except Exception:
        pass
    UI, UID, MONO = ui_fonts(set(tkfont.families()))
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name).configure(family=UI, size=12)
    F = lambda size, w="normal": (UI, size, w)
    FD = lambda size, w="bold": (UID, size, w)
    st = ttk.Style()
    st.configure("TLabel", font=F(12))
    st.configure("TButton", font=F(12), padding=(14, 7))
    st.configure("Accent.TButton", font=F(12, "bold"), padding=(18, 8))
    st.configure("Big.Accent.TButton", font=FD(14), padding=(24, 11))
    st.configure("TCheckbutton", font=F(12))
    st.configure("TRadiobutton", font=F(12))
    st.configure("Toolbutton", font=F(12), padding=(14, 6))
    st.configure("Nav.Toolbutton", font=F(13), padding=(14, 10), anchor="w")
    root.option_add("*TCombobox*Listbox.font", F(12))
    root.configure(background=C["bg"])

    def dark_titlebar():
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
                val = ctypes.c_int(1 if dark else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), 4)
            except Exception:
                pass

    # ---- images: Windows icon-font glyphs for the sidebar (drawn ones on a Mac), assets for the rest
    imgs = {}
    glyph_font = None
    for fn in ("SegoeIcons.ttf", "segmdl2.ttf"):
        try:
            glyph_font = ImageFont.truetype(fn, S(20))
            break
        except OSError:
            pass

    def glyph(name, code, colour):
        key = ("g", name, colour)
        if key not in imgs:
            n = S(26)
            if glyph_font and code:
                im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
                ImageDraw.Draw(im).text((n / 2, n / 2), chr(code), font=glyph_font, fill=colour, anchor="mm")
            else:
                im = draw_nav_icon(name, n, colour)
            imgs[key] = ImageTk.PhotoImage(im)
        return imgs[key]

    def asset(name, scale=1.0):
        key = ("a", name, scale)
        if key not in imgs:
            p = os.path.join(ASSETS, name)
            if not os.path.exists(p):
                return None
            im = Image.open(p).convert("RGBA")
            im = im.resize((max(1, int(im.width * scale * kdpi * 0.8)), max(1, int(im.height * scale * kdpi * 0.8))),
                           Image.LANCZOS)
            imgs[key] = ImageTk.PhotoImage(im)
        return imgs[key]

    # ---- scrollable area (mouse wheel works while the pointer is over it)
    class Scroll(tk.Frame):
        def __init__(self, master, bg):
            super().__init__(master, bg=bg)
            self.cv = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
            self.sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
            self.inner = tk.Frame(self.cv, bg=bg)
            self.win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
            self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
            self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
            self.cv.configure(yscrollcommand=self.sb.set)
            self.cv.pack(side="left", fill="both", expand=True)
            self.sb.pack(side="right", fill="y")
            wheel = lambda e: self.cv.yview_scroll(wheel_units(e.delta), "units")
            self.bind("<Enter>", lambda e: self.cv.bind_all("<MouseWheel>", wheel))
            self.bind("<Leave>", lambda e: self.cv.unbind_all("<MouseWheel>"))

    def card(master, pad=18):
        f = tk.Frame(master, bg=C["card"], highlightthickness=1, highlightbackground=C["border"],
                     highlightcolor=C["border"], bd=0)
        inner = tk.Frame(f, bg=C["card"])
        inner.pack(fill="both", expand=True, padx=S(pad), pady=S(pad))
        return f, inner

    def lab(master, text, size=12, weight="normal", colour=None, bg=None, display=False, **kw):
        return tk.Label(master, text=text, font=(FD(size, weight) if display else F(size, weight)),
                        fg=colour or C["text"], bg=bg or master.cget("bg"), **kw)

    def keyed(w, do, ring=None):
        """Something to click, for the keyboard too: Tab reaches it, Enter and Space press it, and it is outlined while it has the focus."""
        w.configure(takefocus=1, highlightthickness=max(1, int(w.cget("highlightthickness"))), highlightcolor=ring or C["accent"])
        if not isinstance(w, tk.Frame):
            w.configure(highlightthickness=2, highlightbackground=w.cget("bg"))
        for ev in ("<Return>", "<space>"):
            w.bind(ev, lambda e: (do(), "break")[1])
        return w

    def follow_focus():
        """What Tab has reached is scrolled into view."""
        try:
            w = root.focus_get()
        except KeyError:                                      # (the list of a drop-down box is none of ours)
            return
        s = w
        while s is not None and not isinstance(s, Scroll):
            s = s.master
        if s is None:
            return
        top, high, view, whole = w.winfo_rooty() - s.inner.winfo_rooty(), w.winfo_height(), s.cv.winfo_height(), max(1, s.inner.winfo_height())
        at = s.cv.canvasy(0)
        if top < at or top + min(high, view) > at + view:
            s.cv.yview_moveto(max(0, top - max(0, view - high) // 2) / whole)
    for ev_ in ("<<NextWindow>>", "<<PrevWindow>>"):
        root.bind_all(ev_, lambda e: root.after_idle(follow_focus), add="+")

    # ================================================================ layout
    side = tk.Frame(root, bg=C["side"], width=S(250))
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    main = tk.Frame(root, bg=C["bg"])
    main.pack(side="left", fill="both", expand=True)

    brand = tk.Frame(side, bg=C["side"])
    brand.pack(fill="x", padx=S(16), pady=(S(18), S(10)))
    ic = asset("icon.png", 0.09)
    if ic:
        tk.Label(brand, image=ic, bg=C["side"]).pack(side="left")
    lab(brand, "Sewing\nPattern Maker", 13, "bold", display=True, justify="left").pack(side="left", padx=S(10))

    lab(side, "SEWING FOR", 9, "bold", C["sub"]).pack(anchor="w", padx=S(18), pady=(S(14), S(2)))
    people0 = list_people()
    person = tk.StringVar(value=settings.get("person") if settings.get("person") in people0 else
                          ("Sample woman" if "Sample woman" in people0 else (people0 or [""])[0]))
    prow = tk.Frame(side, bg=C["side"])
    prow.pack(fill="x", padx=S(16))
    who_btn = ttk.Button(prow, text="...", width=3, command=lambda: person_menu().tk_popup(who_btn.winfo_rootx(), who_btn.winfo_rooty() + who_btn.winfo_height()))
    who_btn.pack(side="right", padx=(S(6), 0))
    pick = ttk.Combobox(prow, textvariable=person, values=people0, state="readonly", font=F(12))
    pick.pack(side="left", fill="x", expand=True)
    page = tk.StringVar(value="measure")
    nav = tk.Frame(side, bg=C["side"])
    nav.pack(fill="x", padx=S(10), pady=(S(22), 0))
    NAV = [("measure", 0xECC6, "Measurements"), ("fit", 0xE9D9, "Fit and corrections"), ("outfit", None, "Outfit"),
           ("make", 0xE749, "Make patterns"), ("project", 0xE714, "Projector"),
           ("help", 0xE897, "Help")]
    navrows = {}
    for key, code, text in NAV:
        row = keyed(tk.Frame(nav, bg=C["side"], cursor="hand2", highlightthickness=2, highlightbackground=C["side"]), lambda k=key: show(k))
        row.pack(fill="x", pady=S(2))
        bar_ = tk.Frame(row, bg=C["side"], width=S(4), height=S(22))
        bar_.pack(side="left", padx=(S(4), S(6)))
        l_ = tk.Label(row, text="  " + text, image=glyph(key, code, C["text"]), compound="left", font=F(13),
                      fg=C["text"], bg=C["side"], anchor="w", padx=S(8), pady=S(9))
        l_.pack(side="left", fill="x", expand=True)
        navrows[key] = (row, bar_, l_)
        for w_ in (row, bar_, l_):
            w_.bind("<Button-1>", lambda e, k=key: show(k))
            w_.bind("<Enter>", lambda e, k=key: paint_nav(hover=k))
            w_.bind("<Leave>", lambda e: paint_nav())
    foot = tk.Frame(side, bg=C["side"])
    foot.pack(side="bottom", fill="x", padx=S(16), pady=S(16))
    ttk.Button(foot, text="My sewing...", command=lambda: open_shelf()).pack(fill="x", pady=(0, S(6)))
    ttk.Button(foot, text="Open my files", command=lambda: open_path(data_dir())).pack(fill="x")

    pages = {}

    def make_page(key, title, subtitle):
        f = tk.Frame(main, bg=C["bg"])
        f.place(relx=0, rely=0, relwidth=1, relheight=1)
        hd = tk.Frame(f, bg=C["bg"])
        hd.pack(fill="x", padx=S(32), pady=(S(26), S(12)))
        t = lab(hd, title, 24, "bold", display=True)
        t.pack(anchor="w")
        sub = lab(hd, subtitle, 12, colour=C["sub"], wraplength=S(700), justify="left")
        sub.pack(anchor="w", pady=(S(2), 0))
        hd.bind("<Configure>", lambda e, l_=sub: l_.configure(wraplength=max(S(300), e.width - S(8))))
        pages[key] = (f, t)
        return f

    def paint_nav(hover=None):
        for k, (row, bar_, l_) in navrows.items():
            on = k == page.get()
            bgc = C["hover"] if (on or k == hover) else C["side"]
            row.configure(bg=bgc, highlightbackground=bgc)
            l_.configure(bg=bgc, font=F(13, "bold" if on else "normal"))
            bar_.configure(bg=C["accent"] if on else bgc)

    def segmented(master, var, options):
        """Pill-style toggle: the chosen option is filled with the accent colour."""
        f = tk.Frame(master, bg=C["border"], padx=1, pady=1)
        ls = {}

        def paint(*_):
            for v, l_ in ls.items():
                on = var.get() == v
                l_.configure(bg=C["accent"] if on else C["card"], fg=C["on_accent"] if on else C["text"],
                             highlightbackground=C["accent"] if on else C["card"], font=F(12, "bold" if on else "normal"))
        for v, t in options:
            l_ = tk.Label(f, text=t, padx=S(16), pady=S(6), cursor="hand2")
            l_.pack(side="left", padx=(0, 1))
            l_.bind("<Button-1>", lambda e, v=v: var.set(v))
            keyed(l_, lambda v=v: var.set(v), C["text"])
            ls[v] = l_
        var.trace_add("write", paint)
        paint()
        return f

    def picture_choice(master, var, options):
        """Picture tiles (value, word, image): the chosen one outlined in the accent colour,
        the word under each picture. Without pictures, the pill toggle."""
        if any(img is None for _, _, img in options):
            return segmented(master, var, [(v, t) for v, t, _ in options]), {}
        f = tk.Frame(master, bg=C["card"])
        tiles = {}

        def paint(*_):
            for v, (fr_, ws) in tiles.items():
                on = var.get() == v
                bgc = C["accent_soft"] if on else C["card"]
                fr_.configure(highlightbackground=C["accent"] if on else C["border"],
                              highlightthickness=2 if on else 1, bg=bgc)
                for w_ in ws:
                    w_.configure(bg=bgc)
                ws[1].configure(font=F(11, "bold" if on else "normal"))
        for v, t, img in options:
            fr_ = tk.Frame(f, bg=C["card"], highlightthickness=1, highlightbackground=C["border"], cursor="hand2")
            fr_.pack(side="left", padx=(0, S(8)))
            pic = tk.Label(fr_, image=img, bg=C["card"], cursor="hand2")
            pic.pack(padx=S(10), pady=(S(6), 0))
            txt = tk.Label(fr_, text=t, bg=C["card"], fg=C["text"], font=F(11), cursor="hand2")
            txt.pack(pady=(0, S(6)))
            for w_ in (fr_, pic, txt):
                w_.bind("<Button-1>", lambda e, v=v: var.set(v))
            keyed(fr_, lambda v=v: var.set(v), C["text"])
            tiles[v] = (fr_, [pic, txt])
        var.trace_add("write", paint)
        paint()
        return f, tiles

    outfit = {"page": None}                                   # the Outfit page's own part (outfit_page.py), made when it is first looked at

    def show(key):
        if key == "outfit":
            show_outfit()
        elif outfit["page"] is not None:
            outfit["page"].hide()
        page.set(key)
        pages[key][0].tkraise()
        if settings.get("page") != key:
            settings["page"] = key
            save_settings(settings)
        paint_nav()

    q = queue.Queue()
    busy = {"on": False}

    class QWriter:
        def write(self, s):
            q.put(("log", s))

        def flush(self):
            pass

    def work(fn, done=None):
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return False
        busy["on"] = True
        root.configure(cursor="watch")

        def run():
            ok = True
            try:
                with contextlib.redirect_stdout(QWriter()), contextlib.redirect_stderr(QWriter()):
                    ok = fn()
            except SystemExit as ex:
                ok = False
                q.put(("log", "\nSTOPPED: %s\n" % ex))
            except Exception as ex:
                ok = False
                log_exception("background job", ex)
                q.put(("log", "\nSOMETHING WENT WRONG:\n" + traceback.format_exc()))
            q.put(("done", (ok, done)))

        threading.Thread(target=run, daemon=True).start()
        return True

    def out_dir(who=None):
        return os.path.join(data_dir(), who or person.get())

    def build_pieces(keys, who=None, nap=False, width="", repeat="", uneven=False, shrink=""):
        import wardrobe
        who = who or person.get()
        return wardrobe.main(wardrobe_argv(keys, person_path(who), out_dir(who), nap=nap, width=width,
                                           repeat=repeat, uneven=uneven, shrink=shrink, unit=unit.get())) == 0

    # ================================================================ page: measurements
    pm = make_page("measure", "Measurements", "Measure over light clothing, tape snug but not tight. "
                   "A friend helps with the back ones. Measure twice: type a second reading, taken on "
                   "another day, in the small 2nd box; the pattern uses the average and tells you when "
                   "the two disagree.")
    bar = tk.Frame(pm, bg=C["bg"])
    bar.pack(side="bottom", fill="x", padx=S(32), pady=S(16))
    unit = tk.StringVar(value=settings.get("unit", "in"))
    ttk.Button(bar, text="Save measurements", style="Big.Accent.TButton",
               command=lambda: do_save()).pack(side="right")
    msg_m = lab(bar, "", 12, colour=C["accent"])
    msg_m.pack(side="right", padx=S(16))
    seg = tk.Frame(bar, bg=C["bg"])
    seg.pack(side="left")
    lab(seg, "Units", 12, colour=C["sub"]).pack(side="left", padx=(0, S(10)))
    segmented(seg, unit, (("in", "Inches"), ("cm", "Centimetres"))).pack(side="left")
    block_var = tk.StringVar(value="plain")
    bseg = tk.Frame(bar, bg=C["bg"])
    bseg.pack(side="left", padx=(S(24), 0))
    lab(bseg, "Pattern block", 12, colour=C["sub"]).pack(side="left", padx=(0, S(10)))
    segmented(bseg, block_var, (("plain", "No bust darts"), ("darts", "Bust darts"))).pack(side="left")
    form_btn = ttk.Button(bar, text="See my body", command=lambda: save_typed() and show("outfit"))
    form_btn.pack(side="left", padx=(S(24), 0))
    vbar = tk.Frame(pm, bg=C["bg"])
    vbar.pack(side="bottom", fill="x", padx=S(32), pady=(0, S(4)))
    msg_val = lab(vbar, "", 11, colour=C["sub"], wraplength=S(980), justify="left")
    msg_val.pack(anchor="w")
    sc = Scroll(pm, C["bg"])
    sc.pack(fill="both", expand=True, padx=(S(32), S(12)))
    entries = {}
    entries2 = {}           # second readings (fit.numeric averages them in)
    boxes, boxes2 = {}, {}  # the exact mm beside each of those (lengths.Field): the units only show it differently
    fit_boxes = {}
    field_rows = {}         # section title -> [(key, row frame)] in order
    warn_labels = {}
    fit_entries = {}
    flab = {k: l for k, l, _ in FIELDS}
    fhow = {k: h for k, _, h in FIELDS}
    # only what one garment is drafted from (needs.py)
    ALL_OF_THEM = "everything"
    only_row = tk.Frame(sc.inner, bg=C["bg"])
    only_row.pack(fill="x", pady=(0, S(10)))
    lab(only_row, "Show only what I need for", 12).pack(side="left")
    only_box = ttk.Combobox(only_row, values=[ALL_OF_THEM] + list(GLABEL.values()), state="readonly", width=26, font=F(12))
    only_box.set(ALL_OF_THEM)
    only_box.pack(side="left", padx=S(10))
    only_said = lab(only_row, "", 11, colour=C["sub"], wraplength=S(560), justify="left")
    only_said.pack(side="left", fill="x", expand=True, anchor="w")
    section_cards, pictures, num_labels = {}, {}, {}       # (the pictures get their arrows and the rows their numbers in paint_block)
    for title, diagram, keys in SECTIONS:
        outer, body = card(sc.inner)
        outer.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
        section_cards[title] = outer
        pic_ = tk.Label(body, bg=C["card"])
        pic_.pack(side="left", anchor="n", padx=(0, S(20)))
        pictures[title] = (pic_, diagram)
        col = tk.Frame(body, bg=C["card"])
        col.pack(side="left", fill="both", expand=True)
        lab(col, title, 16, "bold", display=True).pack(anchor="w", pady=(0, S(8)))
        for n, k in enumerate(keys, 1):
            row = tk.Frame(col, bg=C["card"])
            row.pack(fill="x", pady=S(5))
            field_rows.setdefault(title, []).append((k, row))
            num_labels[k] = tk.Label(row, text=str(n), font=F(10, "bold"), fg=C["on_accent"], bg=C["accent"], width=2)
            num_labels[k].pack(side="left", anchor="n", pady=S(4))
            txt = tk.Frame(row, bg=C["card"])
            txt.pack(side="left", fill="x", expand=True, padx=S(12))
            lab(txt, flab[k] + ("" if k not in WOMENS_ONLY or "(women)" in flab[k] else "  (women)"), 12,
                "bold").pack(anchor="w")
            lab(txt, fhow[k], 11, colour=C["sub"], wraplength=S(430), justify="left").pack(anchor="w")
            wl = lab(txt, "", 10, colour="#d93025", wraplength=S(430), justify="left")
            wl.pack(anchor="w")
            wl.bind("<Button-1>", lambda e, k=k: is_mine(k))
            keyed(wl, lambda k=k: is_mine(k)).configure(takefocus=0, highlightthickness=1)      # (reached only while there is something to say yes to)
            warn_labels[k] = wl
            u = lab(row, "in", 12, colour=C["sub"], width=3)
            u.pack(side="right", anchor="n", pady=S(4))
            e2 = ttk.Entry(row, width=6, font=F(11), justify="right")
            e2.pack(side="right", anchor="n", padx=(0, S(6)), pady=(S(2), 0))
            e2.bind("<KeyRelease>", lambda e: schedule_validation())
            entries2[k] = e2
            boxes[k], boxes2[k] = lengths.Field(), lengths.Field()
            lab(row, "2nd", 10, colour=C["sub"]).pack(side="right", anchor="n", padx=(S(8), S(3)), pady=S(6))
            e = ttk.Entry(row, width=7, font=F(13), justify="right")
            e.pack(side="right", anchor="n")
            e.bind("<KeyRelease>", lambda e: schedule_validation())
            entries[k] = (e, u)
    import fit as fitmod_shape
    figure_vars, figure_tiles = {}, {}
    outer, body = card(sc.inner)
    outer.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    shape_card = outer
    col = tk.Frame(body, bg=C["card"])
    col.pack(side="left", fill="both", expand=True)
    lab(col, "Your shape", 16, "bold", display=True).pack(anchor="w")
    lab(col, "Known before any test garment: each choice presets corrections on the Fit page "
        "(what you type there later adds on top). Seen from the front or the side; the blue line "
        "is the part each row is about.", 11, colour=C["sub"], wraplength=S(700),
        justify="left").pack(anchor="w", pady=(S(2), S(8)))
    for fkey, flabel, fopts, fdefault in fitmod_shape.FIGURES:
        row = tk.Frame(col, bg=C["card"])
        row.pack(fill="x", pady=S(4))
        lab(row, flabel, 12, "bold", width=14, anchor="w").pack(side="left")
        figure_vars[fkey] = tk.StringVar(value=fdefault)
        w_, figure_tiles[fkey] = picture_choice(row, figure_vars[fkey], [
            (v, t, asset("figures/%s_%s%s.png" % (fkey, v, "_dark" if dark else ""), 0.9)) for v, t, _ in fopts])
        w_.pack(side="left")
    current = {"data": {}, "unit": unit.get(), "who": None, "form": None, "fit": None, "measured": set()}
    designs = {}                # person -> their design window, while it is open

    def keep(owner, mine, who=None, garment=None):
        """Save what one page or window has to say of a person (people.py: only its own keys go into the
        file) and let the others go on with the data as it is now."""
        who = who or current["who"]
        data = people.update(person_path(who), owner, mine, garment)
        if who == current["who"]:
            current["data"] = data
        win = designs.get(who)
        if win is not None and win.winfo_exists():
            win.window.take_over(data)
        if owner not in ("outfits", "cloth") and outfit["page"] is not None and who == person.get():
            outfit["page"].refresh()
        return data

    def paint_block(*_):
        """Show only the fields this person's block uses (the women's ones with the darts), and with a garment
        chosen above them only those it is drafted from."""
        import needs
        import wardrobe
        shown = set(visible_fields({"_block": block_var.get()}, [k for k, _, _ in FIELDS]))
        g_ = garment_of(only_box.get())
        words = ""
        if g_:
            uses = needs.shown(g_, current["data"])
            shown = set(uses) if wardrobe.has_womens([g_]) else shown & set(uses)
            say_ = [k for k in needs.WORDS.get(g_, ()) if k in shown]
            words = "%d of %d.%s" % (len(shown), len(FIELDS), " %s only for the length of its elastic: may stay empty." % fitmod_shape.LABEL[say_[0]] if say_ else "")
        only_said.configure(text=words)
        for title_, rows_ in field_rows.items():
            for _k, row_ in rows_:
                row_.pack_forget()
            here_ = tuple(k_ for k_, _ in rows_ if k_ in shown)
            for k_, row_ in rows_:
                if k_ in shown:
                    num_labels[k_].configure(text=str(here_.index(k_) + 1))
                    row_.pack(fill="x", pady=S(5))
            pic_, diagram_ = pictures[title_]
            if here_ and ("m", diagram_, here_) not in imgs:
                import diagrams
                size_ = tuple(int(q * 1.2 * kdpi * 0.8) for q in (260, 460))
                imgs[("m", diagram_, here_)] = ImageTk.PhotoImage(diagrams.picture(diagram_, here_, C["accent"], size_))
            if here_:
                pic_.configure(image=imgs[("m", diagram_, here_)])
            section_cards[title_].pack_forget()
            if any(k_ in shown for k_, _ in rows_):
                section_cards[title_].pack(fill="x", pady=(0, S(16)), padx=(0, S(12)), before=shape_card)
        if "reorder_groups" in globals_:
            globals_["reorder_groups"]()
    globals_ = {}
    block_var.trace_add("write", paint_block)
    only_box.bind("<<ComboboxSelected>>", paint_block)

    def fill_form():
        try:
            d = load_person(person.get())
        except FileNotFoundError:
            d = {}
        except Exception as ex:
            path = person_path(person.get())
            kept = _quarantine(path)
            DATA_WARNINGS.append("%s could not be read%s. %s" % (
                person.get(), (" and was moved to " + kept) if kept else "", ex))
            log_exception("reading " + path, ex)
            d = {}
        current["data"], current["who"] = d, person.get()
        current["unit"] = unit.get()
        current["measured"] = set(d.get("_measured") or [])
        block_var.set("darts" if has_bust_block(d) else "plain")
        for k, (e, u) in entries.items():
            put_text(e, boxes[k].put(d.get("bust", d.get("chest")) if k == "chest" else d.get(k), unit.get()))
            u.configure(text=unit.get())
            put_text(entries2[k], boxes2[k].put((d.get("_second") or {}).get(k), unit.get()))
        msg_m.configure(text="")
        for fkey, var in figure_vars.items():
            var.set((d.get("figure") or {}).get(fkey, fitmod_shape.FIG[fkey][3]))
        pages["measure"][1].configure(text="Measurements for %s" % person.get())
        validate_form()
        paint_block()
        current["form"] = form_now()

    def form_now():
        """The form as typed (None: something in it is no length), to see whether it was changed."""
        try:
            d, _ = read_form()
        except ValueError:
            return None
        return {k: d.get(k) for k in people.OWNS["measurements"] if k != "_estimated"}

    def put_text(entry, text):
        entry.delete(0, "end")
        entry.insert(0, text)

    def is_mine(k):
        """A click on the note under a number that is an estimate or still the sample's: it is their own."""
        try:
            d, _ = read_form()
        except ValueError:
            return
        if k in fitmod_shape.unmeasured(d):
            current["measured"].add(k)
            validate_form()

    def read_form():
        d = dict(current["data"])
        missing = []
        old = current["data"] or {}

        def one(box, entry, stored, what):
            """The mm in a box: as stored where it still shows that, else to a tenth (None: empty)."""
            try:
                v = box.read(entry.get(), unit.get())
            except ValueError:
                raise ValueError("'%s' is not a length (%s)" % (entry.get().strip(), what))
            return stored if v is not None and stored is not None and v == float(stored) else None if v is None else round(v, 1)
        for k, (e, u) in entries.items():
            v = one(boxes[k], e, old.get("bust", old.get("chest")) if k == "chest" else old.get(k), flab[k])
            if v is None:
                d.pop(k, None)
                if k not in MAY_BE_EMPTY:
                    missing.append(k)
            else:
                d[k] = v
        second = {k: one(boxes2[k], e2, (old.get("_second") or {}).get(k), flab[k] + ", second reading") for k, e2 in entries2.items()}
        second = {k: v for k, v in second.items() if v is not None}
        if second:
            d["_second"] = second
        else:
            d.pop("_second", None)
        mine = sorted(k for k in current["measured"] if k in d)
        if mine:
            d["_measured"] = mine
        else:
            d.pop("_measured", None)
        d["_block"] = block_var.get()
        fig = {k_: v_.get() for k_, v_ in figure_vars.items() if v_.get() != fitmod_shape.FIG[k_][3]}
        if fig:
            d["figure"] = fig
        else:
            d.pop("figure", None)
        est = update_estimated(current["data"], d)
        if est:
            d["_estimated"] = est
        else:
            d.pop("_estimated", None)
            d.pop("_size", None)
        if "chest" in d:
            d["bust"] = d["chest"]
        else:
            d.pop("bust", None)
        return d, missing

    val_job = {"id": None}
    unit_told = []            # what else shows lengths (the Projector page): called with the old and the new units

    def schedule_validation():
        if val_job["id"]:
            root.after_cancel(val_job["id"])
        val_job["id"] = root.after(450, validate_form)

    def validate_form():
        val_job["id"] = None
        for wl in warn_labels.values():
            wl.configure(text="")
        try:
            d, gaps_ = read_form()
        except ValueError as ex:
            msg_val.configure(text=str(ex), fg="#d93025")
            return
        gaps_ = "" if not gaps_ else "Empty: %s. A garment asks for those it needs." % (
            ", ".join(flab[k].lower() for k in gaps_) if len(gaps_) <= 5 else "%d of the measurements" % len(gaps_))
        issues = inline_issues(d)
        bykey = {}
        for level, key, message in issues:
            bykey.setdefault(key, []).append((level, message))
        unsure = set(fitmod_shape.unmeasured(d))
        for key, wl in warn_labels.items():
            items = bykey.get(key) or []
            wl.configure(text="\n".join([m for _, m in items] + (["Click here if you measured it: it is your own number."] if key in unsure else [])),
                         fg="#d93025" if any(lv == "error" for lv, _ in items) else "#a15c00", cursor="hand2" if key in unsure else "", takefocus=1 if key in unsure else 0)
        errors = sum(1 for level, _, _ in issues if level == "error")
        warnings = sum(1 for level, _, _ in issues if level == "warning")
        if errors:
            msg_val.configure(text="%d check%s needs fixing before Save: see the red notes." %
                              (errors, "" if errors == 1 else "s"), fg="#d93025")
        elif warnings:
            left = "%d not measured yet" % len(unsure) if unsure else ""
            other = len([1 for level, key, _ in issues if level == "warning" and key not in unsure])
            msg_val.configure(text="%s (amber notes); Save is allowed. %s" % ("; ".join(t_ for t_ in (left, (
                "%d worth checking with the tape" % other) if other else "") if t_), gaps_), fg="#a15c00")
        else:
            msg_val.configure(text=gaps_, fg=C["sub"])

    def on_unit(*_):
        """The same lengths in the other units: every box has its exact mm beside it (lengths.Field)."""
        fit_same = not fit_typed()
        for box, e in ([(boxes[k], entries[k][0]) for k in entries] + [(boxes2[k], e2) for k, e2 in entries2.items()] +
                       [(fit_boxes[k], fit_entries[k][0]) for k in fit_entries]):
            try:
                put_text(e, box.turn(e.get(), current["unit"], unit.get()))
            except ValueError:
                pass                                          # (no length: it stays as typed)
        for _k, (_e, u) in entries.items():
            u.configure(text=unit.get())
        for k, (_e, u, rng_) in fit_entries.items():
            rng_.configure(text=range_text(fitmod.ADJ[k][5], fitmod.ADJ[k][6], unit.get()))
            u.configure(text=unit.get())
        if fit_same:
            current["fit"] = fit_now()
        for tell in unit_told:
            tell(current["unit"], unit.get())
        for win in designs.values():
            if win.winfo_exists():
                win.window.set_unit(unit.get())
        current["unit"] = unit.get()
        settings["unit"] = unit.get()
        save_settings(settings)
        validate_form()

    unit.trace_add("write", on_unit)

    def do_save(quiet=False):
        try:
            d, _missing = read_form()                     # (gaps are fine: a garment asks for what it needs, needs.py)
        except ValueError as ex:
            validate_form()
            messagebox.showerror(APP_NAME, str(ex))
            return False
        validate_form()
        import fit
        women = any(d.get(k) is not None for k in ("high_bust", "apex_depth", "apex_span", "waist_hip"))
        issues = fit.check_measurements(d, "mm", women=women or None, needed=())
        errors = [msg for level, _, msg in issues if level == "error"]
        if errors:
            messagebox.showerror(APP_NAME, "These measurements cannot make a pattern:\n\n" +
                                 "\n".join("•  " + msg for msg in errors))
            return False
        d.setdefault("_note", "Measurements in mm, made with %s." % APP_NAME)
        keep("measurements", d)
        current["form"] = form_now()
        if not quiet:
            msg_m.configure(text="Saved")
            root.after(3000, lambda: msg_m.configure(text=""))
        return True

    def do_new():
        """A new person: from a standard size or from the sample man / woman; every value is marked as
        estimated until it is measured."""
        import fit as fitmod
        name = people.clean_name(simpledialog.askstring(APP_NAME, "Name for the new person (for example: Mary):", parent=root))
        if not name:
            return
        why_ = people.name_problem(data_dir(), name)
        if why_:
            messagebox.showerror(APP_NAME, why_)
            return
        dlg = tk.Toplevel(root)
        dlg.title("New person: %s" % name)
        dlg.configure(bg=C["bg"])
        dlg.transient(root)
        body = tk.Frame(dlg, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(24), pady=S(20))
        lab(body, "Start %s from a standard size" % name, 16, "bold", display=True).pack(anchor="w")
        lab(body, "Every number is an estimate until you measure it; the form marks them, and the "
            "patterns say \"from a standard size\" until they are all measured. Measure chest, waist, "
            "back length and shoulder first: they shape a pattern most.", 11, colour=C["sub"],
            wraplength=S(520), justify="left").pack(anchor="w", pady=(S(4), S(12)))
        row = tk.Frame(body, bg=C["bg"])
        row.pack(fill="x")
        kind = tk.StringVar(value="men")
        size = tk.StringVar(value="L")
        hgt = tk.StringVar(value="70" if unit.get() == "in" else "178")
        kbox = ttk.Combobox(row, values=["Men's", "Women's"], state="readonly", width=9, font=F(12))
        kbox.set("Men's")
        kbox.pack(side="left")
        sbox = ttk.Combobox(row, values=[s_ for s_, _ in fitmod.SIZES["men"]], state="readonly", width=7,
                            font=F(12), textvariable=size)
        sbox.pack(side="left", padx=S(8))
        lab(row, "height", 12).pack(side="left", padx=(S(10), S(4)))
        ttk.Entry(row, textvariable=hgt, width=6, font=F(12), justify="right").pack(side="left")
        lab(row, unit.get(), 12, colour=C["sub"]).pack(side="left", padx=S(4))

        def on_kind(*_):
            kind.set("women" if kbox.get().startswith("W") else "men")
            vals = [s_ for s_, _ in fitmod.SIZES[kind.get()]]
            sbox.configure(values=vals)
            size.set("US 10" if kind.get() == "women" else "L")
            hgt.set(("64" if unit.get() == "in" else "163") if kind.get() == "women" else
                    ("70" if unit.get() == "in" else "178"))
        kbox.bind("<<ComboboxSelected>>", on_kind)
        res = {}

        def create(sample=False, empty=False):
            if empty:                                    # only what a garment needs, typed in as it is measured
                save_person(name, {"_block": "darts" if kind.get() == "women" else "plain"})
            elif sample:
                women = kind.get() == "women"
                if person.get() == ("Sample woman" if women else "Sample man") and not do_save(quiet=True):
                    return                           # what is typed in the form counts, saved or not
                save_person(name, sample_person(women)[1])
            else:
                try:
                    h_mm = parse_length(hgt.get(), unit.get())
                except ValueError as ex:
                    messagebox.showerror(APP_NAME, "Height: %s." % ex, parent=dlg)
                    return
                if not 1400 <= h_mm <= 2150:
                    messagebox.showerror(APP_NAME, "Height: %s %s is not a usual adult height." % (
                        hgt.get(), unit.get()), parent=dlg)
                    return
                save_person(name, fitmod.standard_body(kind.get(), size.get(), h_mm))
            res["ok"] = True
            dlg.destroy()
        btns = tk.Frame(body, bg=C["bg"])
        btns.pack(fill="x", pady=(S(18), 0))
        ttk.Button(btns, text="Start from this size", style="Accent.TButton", command=create).pack(side="right")
        ttk.Button(btns, text="Use the sample person instead", command=lambda: create(True)).pack(
            side="right", padx=S(8))
        ttk.Button(btns, text="Start empty", command=lambda: create(empty=True)).pack(side="right")
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(side="left")
        dlg.grab_set()
        root.wait_window(dlg)
        if not res.get("ok"):
            return
        pick["values"] = list_people()
        person.set(name)
        on_person()
        show("measure")

    # ---- the menu beside the person (people.py)
    def switch_to(name):
        pick["values"] = list_people()
        person.set(name)
        on_person(ask=False)

    def design_closed(who):
        """Their windows are closed (the design window asks about what is not saved); False when it stays."""
        for w_ in root.winfo_children():
            if isinstance(w_, tk.Toplevel) and hasattr(w_, "form"):              # "I sewed this"
                w_.destroy()
        win = designs.get(who)
        if win is not None and win.winfo_exists():
            win.window.close()
        return win is None or not win.winfo_exists()

    def do_rename(new=None):
        who = person.get()
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return
        new = people.clean_name(new or simpledialog.askstring(APP_NAME, "Another name for %s:" % who, initialvalue=who, parent=root))
        if not new or new == who or not design_closed(who) or not may_leave():
            return
        try:
            people.rename(data_dir(), who, new)
        except ValueError as ex:
            messagebox.showerror(APP_NAME, str(ex))
        except OSError as ex:
            messagebox.showerror(APP_NAME, "%s keeps the name: one of the files is in use. Close PDFs, pictures and folders of theirs and try again.\n\n%s" % (who, ex))
        else:
            switch_to(new)

    def do_copy(new=None):
        who = person.get()
        new = people.clean_name(new or simpledialog.askstring(APP_NAME, "Name for the copy of %s (same measurements, corrections and designs):" % who,
                                                              initialvalue=people.free_name(data_dir(), who), parent=root))
        if not new or not may_leave():
            return
        try:
            people.copy_person(data_dir(), who, new)
        except (OSError, ValueError) as ex:
            messagebox.showerror(APP_NAME, str(ex))
        else:
            switch_to(new)

    def do_remove():
        who = person.get()
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return
        has = os.path.isdir(os.path.join(data_dir(), who))
        bin_ = "Trash" if MAC else "recycle bin"
        if has:
            ans = messagebox.askyesnocancel(APP_NAME, "Remove %s? Their measurements, corrections and designs go to the %s.\n\nTheir folder with the patterns "
                                            "too?\n\nYes: both.   No: keep the patterns." % (who, bin_), icon="warning", default="cancel")
        else:
            ans = messagebox.askokcancel(APP_NAME, "Remove %s? Their measurements, corrections and designs go to the %s." % (who, bin_), icon="warning",
                                         default="cancel") or None
        if ans is None:
            return
        win = designs.pop(who, None)
        if win is not None and win.winfo_exists():
            win.destroy()                                 # (what is not saved in there goes with them)
        design_closed(who)
        try:
            people.remove(data_dir(), who, patterns=bool(has and ans))
        except OSError as ex:
            messagebox.showerror(APP_NAME, "%s could not be removed: %s." % (who, ex))
        if os.path.exists(person_path(who)):
            return
        if not list_people():
            seed_people()
        left = list_people()
        switch_to("Sample woman" if "Sample woman" in left else left[0])

    def do_export(path=None):
        who = person.get()
        if not may_leave():
            return
        path = path or filedialog.asksaveasfilename(parent=root, title="Save %s to a file" % who, initialfile=who + people.EXPORT_TYPE,
                                                    defaultextension=people.EXPORT_TYPE, filetypes=[("A person", "*" + people.EXPORT_TYPE)])
        if path:
            try:
                people.export_person(data_dir(), who, path)
            except (OSError, ValueError) as ex:
                messagebox.showerror(APP_NAME, "Could not save it: %s" % ex)

    def do_import(path=None):
        path = path or filedialog.askopenfilename(parent=root, title="A person from a file", filetypes=[("A person", "*.json")])
        if not path or not may_leave():
            return
        try:
            name, data = people.import_person(path)
            name = people.free_name(data_dir(), name)
            save_person(name, data)
        except (OSError, ValueError) as ex:
            messagebox.showerror(APP_NAME, "Could not open it: %s" % ex)
        else:
            switch_to(name)
            show("measure")

    def do_measures(path=None):
        """Measurements of another program (Seamly, Valentina, FreeSewing, a table) into the boxes of this person: nothing is saved yet."""
        import measures
        import measure_window
        path = path or filedialog.askopenfilename(parent=root, title="Measurements from a file", filetypes=[
            ("Measurements", " ".join("*" + x for x in measures.EXTENSIONS)), ("Seamly2D, Valentina", "*.smis *.vit *.smms *.vst"), ("Table", "*.csv *.tsv *.txt")])
        if not path:
            return None
        who = person.get()

        def put(values):
            if person.get() != who:
                return
            show("measure")
            for k, mm in values.items():
                if k in entries:
                    put_text(entries[k][0], boxes[k].put(mm, unit.get()))
                    put_text(entries2[k], boxes2[k].put(None, unit.get()))
                    current["measured"].add(k)
            validate_form()
            msg_m.configure(text="%d measurements filled in from %s. Look them over, then save." % (len(values), os.path.basename(path)))
        return measure_window.MeasureWindow(root, path, put, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit=unit.get())

    def do_scan(path=None):
        """A body scan (OBJ, PLY) measured beside the person's own numbers: to look at only."""
        import mesh
        import scan_window
        path = path or filedialog.askopenfilename(parent=root, title="A body scan", filetypes=[("Body scan", " ".join("*" + x for x in mesh.EXTENSIONS))])
        now = person_now() if path else None
        if not now:
            return None
        return scan_window.ScanWindow(root, path, now[0], now[1], dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit=unit.get())

    def do_measures_out(path=None):
        """This person's measurements for another program."""
        import measures
        who = person.get()
        if not may_leave():
            return
        path = path or filedialog.asksaveasfilename(
            parent=root, title="Measurements of %s for another program" % who, initialfile=who + ".smis", defaultextension=".smis",
            filetypes=[("Seamly2D measurements", "*.smis"), ("Valentina measurements", "*.vit"), ("FreeSewing measurements", "*.json"), ("Table", "*.csv")])
        if path:
            try:
                n = measures.write(path, fitmod_shape.numeric(load_person(who)), unit.get())
                msg_m.configure(text="%d measurements written to %s." % (n, os.path.basename(path)))
            except (OSError, ValueError) as ex:
                messagebox.showerror(APP_NAME, "Could not save them: %s" % ex)

    def garment_pdfs(who, key):
        """The PDFs made for a person of a garment's design as it is chosen, without test and replacement pages."""
        import design
        folder = os.path.join(out_dir(who), *design.folder(load_person(who), key).split("/"), "print")
        return [p for p in sorted(glob.glob(os.path.join(folder, "%s_*.pdf" % key))) if not any(q in os.path.basename(p) for q in ("_testpage", "_changed", "_reprint"))]

    def do_share():
        """This person's designs in one file for a friend, without anything about the person (share.py). -> the window"""
        import share_window
        who = person.get()
        if not may_leave():
            return None
        return share_window.ShareWindow(root, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), who, load_person(who), GLABEL, lambda g: garment_pdfs(who, g),
                                        lambda path, said: status.configure(text="Saved %s: %s." % (os.path.basename(path), "; ".join(said))))

    def do_others():
        """This person's designs for other people of the list, and their patterns (others_window.py). -> the window"""
        import others_window
        import share
        who = person.get()
        if not may_leave():
            return None
        data = load_person(who)
        mine = [g for g in (data.get("design") or {}) if g in GLABEL or g == "custom"]
        some = selected()
        offered = [(g, g in some or not some) for g in mine] + [(g, True) for g in some if g not in mine]
        if not offered:
            messagebox.showinfo(APP_NAME, "Click a garment on the Make page first, or design one.")
            return None
        others = {}
        for n in list_people():
            if n != who:
                try:
                    others[n] = load_person(n)
                except Exception as ex:                       # noqa: BLE001 - one damaged file must not hide the others
                    log_exception("reading " + n, ex)

        def take(todo):
            for n, keys in todo.items():
                try:
                    new = share.hand_over(data, load_person(n), keys)
                    for g in keys:
                        people.update(person_path(n), "design", new, g)
                except (OSError, ValueError) as ex:
                    messagebox.showerror(APP_NAME, "Could not take it over for %s: %s" % (n, ex))
                    return False
            status.configure(text="Taken over for %s. Each sews a muslin first: a design that fits one body is untested on another." % ", ".join(todo))
            return True
        return others_window.OthersWindow(root, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), who, data, dict(GLABEL, custom="Your own garment"), offered, others,
                                          take, lambda todo: take(todo) and make_for(todo))

    def make_for(todo):
        """The patterns of several people, one after the other: {name: [garments]}."""
        opts = option_values()
        if opts is None:
            return
        show("make")
        for w_ in results.winfo_children():
            w_.destroy()
        del logbuf[:]
        made = {}

        def job():
            import fit as fit_mod
            import pipeline
            import wardrobe as W
            for n, keys in todo.items():
                print("\n=== %s: %s" % (n, ", ".join(GLABEL.get(k, k) for k in keys)))
                try:
                    raw, m = W.load_measurements(person_path(n))
                    made[n] = bool(pipeline.build_many(keys, raw, m, out_dir(n), dict(
                        name=n, nap=opts["nap"], width=W.parse_width(opts["width"]) if opts["width"] else None, repeat=opts["repeat"], uneven=opts["uneven"], shrink=opts["shrink"],
                        paper_kind=opts["paper"], trim=opts["trim"], margin=opts["margin"], blanks=opts["blanks"], cols=opts["cols"], unit=opts["unit"],
                        export_formats=("svg", "dxf", "cut", "aama", "g3d") if opts["export"] else ()), log=lambda s: print(s)))
                except (fit_mod.MeasurementError, ValueError, OSError) as ex:
                    made[n] = False
                    print("  not made: %s" % ex)
            return all(made.values())

        def done(ok):
            status.configure(text="")
            outer, body = card(results, pad=16)
            outer.pack(fill="x", pady=(S(8), 0))
            top = tk.Frame(body, bg=C["card"])
            top.pack(fill="x")
            lab(top, "\u2713  The patterns are ready" if ok else "Not all of them were made: see Details", 14, "bold", colour=C["accent"] if ok else "#d93025", display=True).pack(side="left")
            ttk.Button(top, text="Details", command=show_log).pack(side="right")
            for n, keys in todo.items():
                r = tk.Frame(body, bg=C["card"])
                r.pack(fill="x", pady=(S(8), 0))
                lab(r, "%s: %s" % (n, ", ".join(GLABEL.get(k, k) for k in keys) if made.get(n) else "not made"), 12, "bold").pack(side="left")
                if made.get(n):
                    ttk.Button(r, text="Open folder", command=lambda n=n: open_path(out_dir(n))).pack(side="right")
        if work(job, done):
            status.configure(text="Making the patterns of %s..." % ", ".join(todo))

    def do_shared(path=None):
        """A project somebody shared: what is in it, and its designs for the person that is open. -> the window"""
        import share
        import share_window
        who = person.get()
        path = path or filedialog.askopenfilename(parent=root, title="A shared project", filetypes=[("Shared project", "*" + share.TYPE)])
        if not path or not may_leave():
            return None

        def take(P, keys):
            try:
                new = P.into(load_person(who), keys)
                for g in keys:
                    people.update(person_path(who), "design", new, g)
            except (OSError, ValueError) as ex:
                messagebox.showerror(APP_NAME, "Could not take it over: %s" % ex)
                return
            switch_to(who)
            status.configure(text="%s: %s for %s. Look at it with 'Design a garment...', then sew a muslin." % (P.title, ", ".join(GLABEL.get(g, g) for g in keys), who))
        return share_window.OpenWindow(root, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), path, who, load_person(who), GLABEL, take)

    def person_menu():
        """The menu, not shown yet (on Windows an open menu holds the program until it is closed)."""
        m_ = tk.Menu(root, tearoff=0, font=F(11))
        some = "normal" if os.path.exists(person_path(person.get())) else "disabled"
        for item in (("Rename...", do_rename, some), ("Make a copy...", do_copy, some), ("Remove...", do_remove, some), None,
                     ("Save to a file...", do_export, some), ("Open from a file...", do_import, "normal"), None,
                     ("Measurements from a file...", do_measures, "normal"), ("Measurements for another program...", do_measures_out, some),
                     ("Compare with a body scan...", do_scan, some), None,
                     ("Make this for other people...", do_others, some), ("Share designs with a friend...", do_share, some), ("Open a shared project...", do_shared, some)):
            if item is None:
                m_.add_separator()
            else:
                m_.add_command(label=item[0], command=item[1], state=item[2])
        return m_

    ttk.Button(side, text="+  New person", command=do_new).pack(fill="x", padx=S(16), pady=(S(8), 0))
    back_lbl = lab(side, "Earlier versions...", 11, colour=C["sub"], cursor="hand2", takefocus=True)
    back_lbl.pack(anchor="w", padx=S(20), pady=(S(6), 0))
    for ev_ in ("<Button-1>", "<Return>", "<space>"):
        back_lbl.bind(ev_, lambda e: open_earlier())

    def open_earlier():
        """The person's file as it was before each of the last saves (people.py), and back to one of them."""
        who = current["who"]
        path = person_path(who)
        win = tk.Toplevel(root)
        win.title("Earlier versions of %s" % who)
        win.configure(bg=C["bg"])
        win.transient(root)
        win.geometry("%dx%d" % (S(760), S(460)))
        lab(win, "Go back to an earlier version", 16, "bold", display=True).pack(anchor="w", padx=S(20), pady=(S(16), S(2)))
        lab(win, "%s as it was before each of the last %d saves: measurements, fit and designs. What there is now is kept "
            "in this list too, so you can come back to it." % (who, people.KEEP), 11, colour=C["sub"], wraplength=S(700),
            justify="left").pack(anchor="w", padx=S(20), pady=(0, S(8)))
        btns = tk.Frame(win, bg=C["bg"])
        btns.pack(side="bottom", fill="x", padx=S(20), pady=S(14))
        box = tk.Listbox(win, font=F(11), bg=C["card"], fg=C["text"], selectbackground=C["accent"], selectforeground=C["on_accent"],
                         highlightthickness=1, highlightbackground=C["border"], relief="flat", activestyle="none")
        box.pack(fill="both", expand=True, padx=S(20))
        rows = []

        def paint():
            rows[:] = people.earlier(path)
            box.delete(0, "end")
            later = people.read(path) if os.path.exists(path) else {}
            for when, file in rows:
                try:
                    data = people.read(file)
                except (OSError, ValueError):
                    data = {}
                what = people.changes(data, later, title=lambda g: GLABEL.get(g, g), length=lambda mm: "%s %s" % (
                    format_length(mm, unit.get()), unit.get()))
                box.insert("end", "%s     before: %s" % (when.strftime("%d %b %Y, %H:%M"), "; ".join(what[:4]) + (
                    " and %d more" % (len(what) - 4) if len(what) > 4 else "") if what else "a small change"))
                later = data
            if not rows:
                box.insert("end", "None yet: one is kept every time something changes.")

        def back():
            k = box.curselection()
            if not k or not rows or not may_leave():
                return
            data = people.go_back(path, rows[k[0]][1])
            if who == current["who"]:
                on_person(ask=False)
            told = designs.get(who)
            if told is not None and told.winfo_exists():
                told.window.take_over(data)
            paint()
            msg_m.configure(text="%s is as it was." % who)
            root.after(4000, lambda: msg_m.configure(text=""))
        ttk.Button(btns, text="Go back to this one", style="Accent.TButton", command=back).pack(side="right")
        ttk.Button(btns, text="Close", command=win.destroy).pack(side="right", padx=S(8))
        paint()
        win.box, win.rows, win.back = box, rows, back
        return win

    # ================================================================ page: make patterns
    pk = make_page("make", "Make patterns", "Pick the garments. You get a print-at-home PDF and "
                   "step-by-step sewing instructions for each.")
    bottom = tk.Frame(pk, bg=C["bg"])
    bottom.pack(side="bottom", fill="x", padx=S(32), pady=S(16))
    results = tk.Frame(pk, bg=C["bg"])
    results.pack(side="bottom", fill="x", padx=S(32))
    paper = tk.StringVar(value=settings.get("paper") if settings.get("paper") in PAPER_LABEL else "letter")
    trim = tk.BooleanVar(value=settings.get("trim", False))
    margin = tk.StringVar(value=str(settings.get("margin", "")))
    blanks = tk.BooleanVar(value=settings.get("blanks", True))
    cols = tk.StringVar(value=str(settings.get("cols", "")))
    width = tk.StringVar(value=str(settings.get("width", "")))
    nap = tk.BooleanVar(value=settings.get("nap", False))
    repeat = tk.StringVar(value=str(settings.get("repeat", "")))
    uneven = tk.BooleanVar(value=settings.get("uneven", False))
    shrink = tk.StringVar(value=str(settings.get("shrink", "")))
    export_vec = tk.BooleanVar(value=settings.get("export", False))
    go = ttk.Button(bottom, text="Make my patterns", style="Big.Accent.TButton")
    go.pack(side="right")
    preview_btn = ttk.Button(bottom, text="Preview fit + fabric")
    preview_btn.pack(side="right", padx=S(8))
    see3d_btn = ttk.Button(bottom, text="See in 3D")
    see3d_btn.pack(side="right")
    design_btn = ttk.Button(bottom, text="Design a garment...")
    design_btn.pack(side="left")
    cancel_btn = ttk.Button(bottom, text="Cancel")
    prog = ttk.Progressbar(bottom, mode="determinate", length=S(180))
    status = lab(bottom, "", 12, colour=C["sub"])
    status.pack(side="right", padx=S(14))

    scg = Scroll(pk, C["bg"])
    scg.pack(fill="both", expand=True, padx=(S(32), S(12)))

    oopt, copt = card(scg.inner)
    oopt.pack(fill="x", pady=(0, S(14)), padx=(0, S(12)))
    lab(copt, "Output", 16, "bold", display=True).pack(anchor="w")
    lab(copt, "Paper, printer margins, fabric width and optional vector files. Tab to a garment "
        "card and press Space to select it.", 11, colour=C["sub"], wraplength=S(840), justify="left").pack(
            anchor="w", pady=(S(2), S(10)))
    r1 = tk.Frame(copt, bg=C["card"])
    r1.pack(fill="x", pady=S(4))
    lab(r1, "Paper", 12, "bold").pack(side="left")
    paper_box = ttk.Combobox(r1, values=[label for _, label in PAPERS], state="readonly", width=17,
                             font=F(12))
    paper_box.set(PAPER_LABEL.get(paper.get(), PAPER_LABEL["letter"]))
    paper_box.pack(side="left", padx=(S(8), S(18)))

    def on_paper(*_):
        paper.set(PAPER_BY_LABEL.get(paper_box.get(), "letter"))
        settings["paper"] = paper.get()
        save_settings(settings)

    paper_box.bind("<<ComboboxSelected>>", on_paper)
    adv = tk.BooleanVar(value=settings.get("advanced", False))
    radv = tk.Frame(copt, bg=C["card"])
    ttk.Checkbutton(radv, text="Trim page margins (old way)", variable=trim).pack(side="left")
    lab(radv, "Printer margin (mm)", 12, "bold").pack(side="left", padx=(S(18), S(6)))
    ttk.Entry(radv, textvariable=margin, width=6, font=F(12), justify="right").pack(side="left")
    r2 = tk.Frame(copt, bg=C["card"])
    r2.pack(fill="x", pady=S(4))
    ttk.Checkbutton(r2, text="Leave out blank pages", variable=blanks).pack(side="left")
    lab(radv, "Pages across", 12, "bold").pack(side="left", padx=(S(18), S(6)))
    ttk.Entry(radv, textvariable=cols, width=4, font=F(12), justify="right").pack(side="left")
    lab(r2, "Main fabric width", 12, "bold").pack(side="left", padx=(S(18), S(6)))
    ttk.Entry(r2, textvariable=width, width=8, font=F(12)).pack(side="left")
    r2a = tk.Frame(copt, bg=C["card"])
    r2a.pack(fill="x", pady=S(4))
    import fit as W_sa
    SA_LABEL = {v: t for v, t in W_sa.SA_CHOICES}
    lab(r2a, "Seam allowance", 12, "bold").pack(side="left", padx=(0, S(6)))
    sa_box = ttk.Combobox(r2a, values=[t for _, t in W_sa.SA_CHOICES], state="readonly", width=24, font=F(12))
    sa_box.set(SA_LABEL[None])
    sa_box.pack(side="left")
    lab(r2a, "(saved with the person: it changes the pieces, so the stamp code changes too)", 10,
        colour=C["sub"]).pack(side="left", padx=(S(8), 0))

    def paint_sa():
        try:
            v = W_sa.sa_choice(load_person(person.get()))
        except Exception:
            v = None
        sa_box.set(SA_LABEL.get(v, SA_LABEL[None]))

    def store_sa(who):
        """Write the chosen seam allowance into the person's file (before a build)."""
        v = next((v_ for v_, t in W_sa.SA_CHOICES if t == sa_box.get()), None)
        pdata = load_person(who)
        old = (pdata.get("pattern") or {}).get("sa")
        if old == v:
            return
        pat = dict(pdata.get("pattern") or {})
        if v is None:
            pat.pop("sa", None)
        else:
            pat["sa"] = v
        if pat:
            pdata["pattern"] = pat
        else:
            pdata.pop("pattern", None)
        keep("make", pdata, who)

    # the machine the steps are written for (IMPROVEMENTS.md 28), saved with the person
    import fit as W_mc
    try:
        _mc0 = W_mc.machine(load_person(person.get()))
    except Exception:
        _mc0 = W_mc.machine({})
    serger = tk.BooleanVar(value=_mc0["serger"])
    coverstitch = tk.BooleanVar(value=_mc0["coverstitch"])
    buttonhole = tk.StringVar(value=_mc0["buttonhole"])

    def store_machine(who):
        """Write the machine choices into the person's file (before a build)."""
        mc = {"serger": bool(serger.get()), "coverstitch": bool(coverstitch.get()),
              "buttonhole": buttonhole.get()}
        pdata = load_person(who)
        if (pdata.get("machine") or {}) == mc:
            return
        pdata["machine"] = mc
        keep("make", pdata, who)

    def paint_machine():
        """Show the chosen person's machine (switching person reloads it)."""
        try:
            mc_ = W_mc.machine(load_person(person.get()))
        except Exception:
            mc_ = W_mc.machine({})
        serger.set(mc_["serger"])
        coverstitch.set(mc_["coverstitch"])
        buttonhole.set(mc_["buttonhole"])

    r2b = tk.Frame(copt, bg=C["card"])
    r2b.pack(fill="x", pady=S(4))
    lab(r2b, "Stripes / plaid repeat", 12, "bold").pack(side="left", padx=(0, S(6)))
    ttk.Entry(r2b, textvariable=repeat, width=12, font=F(12)).pack(side="left")
    ttk.Checkbutton(r2b, text="Uneven (one-way)", variable=uneven).pack(side="left", padx=(S(10), 0))
    lab(r2b, "(2in, or 2in x 3in for a plaid; blank = plain fabric: the layout matches them at the "
        "side seams and armholes)", 10, colour=C["sub"]).pack(side="left", padx=(S(8), 0))
    # fabric that shrinks, and saved fabrics (IMPROVEMENTS.md 26)
    r2c = tk.Frame(copt, bg=C["card"])
    r2c.pack(fill="x", pady=S(4))
    lab(r2c, "Shrinkage (%)", 12, "bold").pack(side="left", padx=(0, S(6)))
    ttk.Entry(r2c, textvariable=shrink, width=8, font=F(12)).pack(side="left")

    def square_test():
        """Wash a square of the fabric: its size before and after -> the shrinkage."""
        dw = tk.Toplevel(root)
        dw.title("Shrinkage test square")
        dw.configure(bg=C["bg"])
        dw.transient(root)
        lab(dw, "Cut a square of the fabric, wash and dry it as you will the garment, and measure it "
                "again. Sizes in mm.", 11, wraplength=S(420), justify="left").pack(anchor="w", padx=S(16),
                                                                                   pady=(S(14), S(8)))
        vals = {}
        for key_, text_, default_ in (("before", "Before washing (each way)", "250"),
                                      ("along", "After: along the selvage", ""),
                                      ("across", "After: across", "")):
            fr_ = tk.Frame(dw, bg=C["bg"])
            fr_.pack(fill="x", padx=S(16), pady=S(2))
            lab(fr_, text_, 11).pack(side="left")
            vals[key_] = tk.StringVar(value=default_)
            ttk.Entry(fr_, textvariable=vals[key_], width=8, font=F(11), justify="right").pack(side="right")

        def ok():
            import wardrobe
            try:
                b_ = float(vals["before"].get().replace(",", "."))
                a_ = float(vals["along"].get().replace(",", "."))
                c_ = float(vals["across"].get().replace(",", ".")) if vals["across"].get().strip() else None
                pa, pc = wardrobe.shrink_from_square(b_, a_, c_)
                wardrobe.parse_shrink("%gx%g" % (pa, pc))
            except ValueError as ex:
                messagebox.showerror(APP_NAME, "Those numbers do not make a shrinkage: %s" % ex, parent=dw)
                return
            shrink.set(("%gx%g" % (pa, pc)) if pc else ("%g" % pa if pa else ""))
            dw.destroy()
        br_ = tk.Frame(dw, bg=C["bg"])
        br_.pack(fill="x", padx=S(16), pady=S(12))
        ttk.Button(br_, text="Use it", style="Accent.TButton", command=ok).pack(side="right")
        ttk.Button(br_, text="Cancel", command=dw.destroy).pack(side="right", padx=S(8))
        dw.vals, dw.ok = vals, ok
        return dw
    ttk.Button(r2c, text="Test square...", command=square_test).pack(side="left", padx=(S(8), 0))
    tested = {k_: "" for k_ in ("weight", "along", "across", "overhang")}      # of the fabric in the fields

    def cloth_test():
        """Three tests at the kitchen table (cloth.py): how the 3D view has this fabric hang."""
        import cloth
        dw = tk.Toplevel(root)
        dw.title("How the fabric hangs")
        dw.configure(bg=C["bg"])
        dw.transient(root)
        lab(dw, "How the fabric hangs", 16, "bold", display=True).pack(anchor="w", padx=S(16), pady=(S(14), S(2)))
        lab(dw, "For the 3D view. Leave empty what you did not test. Save the fabric afterwards, then choose it for a garment on the Outfit page.", 11, colour=C["sub"],
            wraplength=S(520), justify="left").pack(anchor="w", padx=S(16), pady=(0, S(6)))
        dw.vals = {}
        for head_, rows_ in (("Weight: a square of 10 x 10 cm on the kitchen scale", (("weight", "It weighs (g)"),)),
                             ("Stretch: a strip 5 cm wide, two marks 10 cm apart. Hang it up with 500 g on it", (
                                 ("along", "Cut along the grain: the marks are now apart (mm)"), ("across", "Cut across the grain (mm)"))),
                             ("Stiffness: push a strip 2.5 cm wide over the edge of a table until its tip is 7 down for every 8 out", (
                                 ("overhang", "It sticks out (mm)"),))):
            lab(dw, head_, 11, "bold", wraplength=S(520), justify="left").pack(anchor="w", padx=S(16), pady=(S(8), S(2)))
            for key_, text_ in rows_:
                fr_ = tk.Frame(dw, bg=C["bg"])
                fr_.pack(fill="x", padx=S(16), pady=S(2))
                lab(fr_, text_, 11).pack(side="left")
                dw.vals[key_] = tk.StringVar(value=tested[key_])
                ttk.Entry(fr_, textvariable=dw.vals[key_], width=8, font=F(11), justify="right").pack(side="right")

        def ok():
            new = {k_: v_.get().strip() for k_, v_ in dw.vals.items()}
            try:
                cloth.numbers(new)
            except ValueError as ex:
                messagebox.showerror(APP_NAME, str(ex), parent=dw)
                return
            tested.update(new)
            dw.destroy()
            if fabric_get(settings, fab_box.get()):
                save_fabric_as(fab_box.get())
        br_ = tk.Frame(dw, bg=C["bg"])
        br_.pack(fill="x", padx=S(16), pady=S(12))
        ttk.Button(br_, text="Use it", style="Accent.TButton", command=ok).pack(side="right")
        ttk.Button(br_, text="Cancel", command=dw.destroy).pack(side="right", padx=S(8))
        dw.ok = ok
        return dw
    ttk.Button(r2c, text="How it hangs...", command=cloth_test).pack(side="left", padx=(S(6), 0))
    lab(r2c, "(4, or 4x1 along x across; blank = washed before cutting, which is best: the pieces are cut "
        "this much larger)", 10, colour=C["sub"]).pack(side="left", padx=(S(8), 0))
    r2d = tk.Frame(copt, bg=C["card"])
    r2d.pack(fill="x", pady=S(4))
    lab(r2d, "Saved fabric", 12, "bold").pack(side="left", padx=(0, S(6)))
    NONE_FAB = "(type it in)"
    fab_box = ttk.Combobox(r2d, values=[NONE_FAB] + fabric_names(settings), state="readonly", width=22, font=F(12))
    fab_box.set(settings.get("fabric") if settings.get("fabric") in fabric_names(settings) else NONE_FAB)
    fab_box.pack(side="left")

    def fabric_fields():
        return dict(tested, width=width.get().strip(), nap=nap.get(), repeat=repeat.get().strip(),
                    uneven=uneven.get(), shrink=shrink.get().strip())

    def pick_fabric(name=None):
        """A saved fabric fills the fabric fields."""
        name = name or fab_box.get()
        f_ = fabric_get(settings, name)
        settings["fabric"] = name if f_ else None
        save_settings(settings)
        if not f_:
            return
        fab_box.set(name)
        width.set(f_["width"])
        nap.set(bool(f_["nap"]))
        repeat.set(f_["repeat"])
        uneven.set(bool(f_["uneven"]))
        shrink.set(f_["shrink"])
        tested.update({k_: f_[k_] for k_ in tested})

    def save_fabric_as(name=None):
        name = name or simpledialog.askstring(APP_NAME, "A name for this fabric (its width, nap, stripes, "
                                                        "shrinkage and how it hangs are kept):", parent=root)
        if not name:
            return
        try:
            fabric_save(settings, name, fabric_fields())
        except ValueError as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        settings["fabric"] = name.strip()
        save_settings(settings)
        fab_box.configure(values=[NONE_FAB] + fabric_names(settings))
        fab_box.set(name.strip())
        who = current["who"]                              # garments sewn from it hang by the new numbers
        if who and os.path.exists(person_path(who)):
            has = load_person(who).get("cloth") or {}
            if any(isinstance(c_, dict) and c_.get("name") == name.strip() for c_ in has.values()):
                keep("cloth", dict(cloth={g_: dict(tested, name=name.strip()) if isinstance(c_, dict) and c_.get("name") == name.strip() else c_ for g_, c_ in has.items()}))

    def delete_fabric():
        name = fab_box.get()
        if fabric_get(settings, name) is None:
            return
        fabric_delete(settings, name)
        settings["fabric"] = None
        save_settings(settings)
        fab_box.configure(values=[NONE_FAB] + fabric_names(settings))
        fab_box.set(NONE_FAB)
    fab_box.bind("<<ComboboxSelected>>", lambda e: pick_fabric())
    ttk.Button(r2d, text="Save as...", command=save_fabric_as).pack(side="left", padx=(S(8), 0))
    ttk.Button(r2d, text="Delete", command=delete_fabric).pack(side="left", padx=(S(6), 0))
    lab(r2d, "(a fabric's width, nap, stripes, shrinkage and how it hangs, under a name)", 10,
        colour=C["sub"]).pack(side="left", padx=(S(8), 0))
    lab(r2, "(45in, 150cm, blank = as drafted)", 11, colour=C["sub"]).pack(side="left", padx=S(6))
    ttk.Checkbutton(r2, text="Napped / one-way fabric", variable=nap).pack(side="left", padx=(S(14), 0))
    r2e = tk.Frame(copt, bg=C["card"])
    r2e.pack(fill="x", pady=S(4))
    lab(r2e, "Your machine", 12, "bold").pack(side="left", padx=(0, S(6)))
    ttk.Checkbutton(r2e, text="Overlocker / serger", variable=serger).pack(side="left")
    ttk.Checkbutton(r2e, text="Coverstitch", variable=coverstitch).pack(side="left", padx=(S(10), 0))
    lab(r2e, "Buttonholes", 12, "bold").pack(side="left", padx=(S(14), S(6)))
    ttk.Combobox(r2e, textvariable=buttonhole, values=["four-step", "one-step"], state="readonly",
                 width=10, font=F(12)).pack(side="left")
    lab(r2e, "(one method, not \"zigzag or a serger\")", 10,
        colour=C["sub"]).pack(side="left", padx=(S(8), 0))
    r3 = tk.Frame(copt, bg=C["card"])
    r3.pack(fill="x", pady=(S(6), 0))
    ttk.Checkbutton(r3, text="Also export SVG, DXF and HPGL (editing, plotter, cutting machine, pattern CAD or 3D)",
                    variable=export_vec).pack(side="left")
    ttk.Button(r3, text="Several sizes...", command=lambda: do_sizes()).pack(side="right")

    def paint_adv(*_):
        settings["advanced"] = adv.get()
        if adv.get():
            radv.pack(fill="x", pady=S(4), after=r3)
        else:
            radv.pack_forget()
    ttk.Checkbutton(r3, text="Advanced print options", variable=adv,
                    command=lambda: (paint_adv(), save_settings(settings))).pack(side="left", padx=(S(18), 0))
    paint_adv()
    chosen = {}
    cards = {}
    vlabels = {}            # garment -> label with the selected design version (design.py)
    thumb_labels = {}       # garment -> (picture label, stock picture)
    trust_labels = {}       # garment -> how far its pattern is tested (trust.py)
    sewn_labels = {}        # garment -> label that opens "I sewed this" (sewn_window.py)
    sketch_lock = threading.Lock()      # matplotlib draws one picture at a time

    def picture(path, scale=0.9):
        key = ("p", path, os.path.getmtime(path), scale)
        if key not in imgs:
            im = Image.open(path).convert("RGBA")
            im = im.resize((max(1, int(im.width * scale * kdpi * 0.8)), max(1, int(im.height * scale * kdpi * 0.8))),
                           Image.LANCZOS)
            imgs[key] = ImageTk.PhotoImage(im)
        return imgs[key]

    def sketch_job(k_, pdata, path):
        """Draw a person's own design of a garment for its card (a worker thread; the card is
        updated through the queue). Cached by stamp code: a changed design gets a new file."""
        try:
            import make_assets
            import preview
            import wardrobe as W
            m_ = {kk: float(vv) for kk, vv in pdata.items()
                  if not kk.startswith("_") and not isinstance(vv, (dict, list, str))}
            with sketch_lock:
                G = W.build_garment(k_, pdata, m_, name=person.get())
                make_assets._set_accent(C["accent"])
                os.makedirs(os.path.dirname(path), exist_ok=True)
                preview.sketch_png(G, path + ".tmp.png", px=(240, 150), titles=False, ink=C["accent"],
                                   fills=make_assets.thumb_fills(), bg=None, lw=1.1)
                os.replace(path + ".tmp.png", path)
            q.put(("thumb", (k_, path)))
        except Exception as ex:
            log_exception("garment card sketch %s" % k_, ex)

    def paint_sewn(pdata=None):
        """What each card says of the ones that were sewn (sewn.py)."""
        import sewn
        import trust
        try:
            pdata = load_person(person.get()) if pdata is None else pdata
        except Exception:
            pdata = {}
        for k_, l_ in sewn_labels.items():
            said_ = sewn.status(pdata, k_)
            l_.configure(text=said_ or "I sewed this...")
            try:
                w_ = trust.now(pdata, k_)
            except (ValueError, TypeError, KeyError, AttributeError):         # (a file that says something odd there: the card is shown all the same)
                w_ = ""
            trust_labels[k_].configure(text=w_ if not said_ else "The pattern has changed since." if "changed since" in w_ else "")

    def paint_versions():
        import design
        import fit as fitmod_
        paint_sewn()
        try:
            pdata = load_person(person.get())
        except Exception:
            pdata = {}
        for k_, l_ in vlabels.items():
            v = design.current_version(pdata, k_)
            l_.configure(text=("Your design: %s" % v) if v else "")
            lbl, stock = thumb_labels.get(k_, (None, None))
            if lbl is None:
                continue
            if not v:
                if stock is not None:
                    lbl.configure(image=stock)
                continue
            code = fitmod_.measurement_code(design.stamp_cfg(pdata, k_))
            path = os.path.join(data_dir(), "cache", "sketch_%s_%s%s.png" % (k_, code, "_dark" if dark else ""))
            if os.path.exists(path):
                lbl.configure(image=picture(path))
            else:
                threading.Thread(target=sketch_job, args=(k_, pdata, path), daemon=True).start()
    saved_sel = set(settings.get("garments", ["skirt"]))

    def paint(k):
        f, widgets, tick = cards[k]
        on = chosen[k]
        bgc = C["accent_soft"] if on else C["card"]
        f.configure(highlightbackground=C["accent"] if on else C["border"],
                    highlightcolor=C["accent"] if on else C["border"], highlightthickness=2 if on else 1, bg=bgc)
        for w_ in widgets:
            w_.configure(bg=bgc)
        tick.configure(text="✓  Selected" if on else "", bg=bgc)

    def toggle(k):
        chosen[k] = not chosen[k]
        paint(k)
        n = sum(chosen.values())
        status.configure(text="%d selected" % n if n else "")

    COLS = 3
    groups = {}
    for grp in ("Women's", "Men's & unisex", "Fitting muslins"):
        ghead = lab(scg.inner, grp, 16, "bold", display=True)
        ghead.pack(anchor="w", pady=(S(4), S(10)))
        grid = tk.Frame(scg.inner, bg=C["bg"])
        grid.pack(fill="x", pady=(0, S(14)))
        groups[grp] = (ghead, grid)
        items = [g for g in ALL_GARMENTS if g[3] == grp]
        for i, (k, title, desc, _) in enumerate(items):
            f = tk.Frame(grid, bg=C["card"], highlightthickness=1, highlightbackground=C["border"],
                         cursor="hand2", takefocus=True)
            f.grid(row=i // COLS, column=i % COLS, sticky="nsew", padx=(0, S(14)), pady=(0, S(14)))
            th = asset("thumbs/%s%s.png" % (k, "_dark" if dark else ""), 0.9)
            ws = [tk.Label(f, image=th, bg=C["card"]) if th else tk.Label(f, text="", bg=C["card"])]
            thumb_labels[k] = (ws[0], th)
            ws[0].pack(padx=S(12), pady=(S(12), S(4)))
            ws.append(lab(f, title, 13, "bold", display=True))
            ws[-1].pack(anchor="w", padx=S(14))
            ws.append(lab(f, "", 11, "bold", colour=C["accent"]))
            ws[-1].pack(anchor="w", padx=S(14))
            vlabels[k] = ws[-1]
            ws.append(lab(f, desc, 11, colour=C["sub"], wraplength=S(220), justify="left"))
            ws[-1].pack(anchor="w", padx=S(14))
            tick = lab(f, "", 11, "bold", colour=C["accent"])
            tick.pack(anchor="w", padx=S(14), pady=(S(2), 0))
            ws.append(tick)
            tl_ = lab(f, "", 10, colour=C["sub"], wraplength=S(220), justify="left")
            tl_.pack(anchor="w", padx=S(14))
            trust_labels[k] = tl_
            ws.append(tl_)
            sl_ = lab(f, "I sewed this...", 11, colour=C["accent"], cursor="hand2", takefocus=True)
            sl_.pack(anchor="w", padx=S(14), pady=(S(2), S(10)))
            sewn_labels[k] = sl_
            for ev_ in ("<Button-1>", "<Return>", "<space>"):
                sl_.bind(ev_, lambda e, k=k: (open_sewn(k), "break")[1])
            chosen[k] = k in saved_sel
            cards[k] = (f, ws, tick)

            def click(e, k=k):
                cards[k][0].focus_set()
                toggle(k)

            for w_ in [f] + ws:
                w_.bind("<Button-1>", click)
            ws.append(sl_)                         # (coloured with the card, but a click on it opens its own window)
            f.bind("<Return>", lambda e, k=k: toggle(k))
            f.bind("<space>", lambda e, k=k: toggle(k))
            f.bind("<FocusIn>", lambda e, k=k: cards[k][0].configure(
                highlightbackground=C["accent"], highlightthickness=2))
            f.bind("<FocusOut>", lambda e, k=k: paint(k))
            paint(k)
        for c in range(COLS):
            grid.columnconfigure(c, weight=1, uniform="g")

    # garments first, the person's own group on top; the options below, folded away
    out_open = tk.BooleanVar(value=settings.get("out_open", False))
    opt_rows = list(copt.winfo_children())[1:]
    opt_info = {}

    def paint_out(*_):
        settings["out_open"] = out_open.get()
        if out_open.get():
            for w_ in opt_rows:
                if w_ in opt_info:
                    w_.pack(**opt_info[w_])
            paint_adv()
        else:
            for w_ in opt_rows:
                if w_.winfo_manager() == "pack":
                    opt_info[w_] = {k_: v_ for k_, v_ in w_.pack_info().items() if k_ != "in"}
                w_.pack_forget()
    head_lbl = list(copt.winfo_children())[0]
    head_lbl.configure(text="Print and fabric options  (click to %s)" % ("close" if out_open.get() else "open"),
                       cursor="hand2")

    def toggle_out(*_):
        out_open.set(not out_open.get())
        head_lbl.configure(text="Print and fabric options  (click to %s)" % ("close" if out_open.get() else "open"))
        paint_out()
        save_settings(settings)
    head_lbl.bind("<Button-1>", toggle_out)
    keyed(head_lbl, toggle_out)
    for w_ in opt_rows:
        opt_info[w_] = {k_: v_ for k_, v_ in w_.pack_info().items() if k_ != "in"} \
            if w_.winfo_manager() == "pack" else None
    opt_info = {w_: i_ for w_, i_ in opt_info.items() if i_ is not None}
    if not out_open.get():
        paint_out()

    def reorder_groups():
        first = "Women's" if block_var.get() == "darts" else "Men's & unisex"
        order = [first] + [g_ for g_ in ("Women's", "Men's & unisex", "Fitting muslins") if g_ != first]
        oopt.pack_forget()
        for g_ in order:
            groups[g_][0].pack_forget()
            groups[g_][1].pack_forget()
        for g_ in order:
            groups[g_][0].pack(anchor="w", pady=(S(4), S(10)))
            groups[g_][1].pack(fill="x", pady=(0, S(14)))
        oopt.pack(fill="x", pady=(0, S(14)), padx=(0, S(12)))
    globals_["reorder_groups"] = reorder_groups
    reorder_groups()

    # details log, hidden until asked for
    logwin = {"w": None}
    logbuf = []

    def show_log():
        if logwin["w"] and logwin["w"].winfo_exists():
            logwin["w"].lift()
            return
        w = tk.Toplevel(root)
        w.title("Details")
        w.configure(bg=C["bg"])
        w.geometry("%dx%d" % (S(820), S(520)))
        t = tk.Text(w, wrap="word", font=(MONO, 10), bg=C["log"], fg=C["text"], relief="flat",
                    padx=S(12), pady=S(10), insertbackground=C["text"])
        t.pack(fill="both", expand=True)
        t.insert("end", "".join(logbuf))
        t.see("end")
        logwin["w"] = w
        logwin["t"] = t

    def say(s):
        logbuf.append(s)
        if logwin["w"] and logwin["w"].winfo_exists():
            logwin["t"].insert("end", s)
            logwin["t"].see("end")

    def selected():
        return [k for k, _, _, _ in ALL_GARMENTS if chosen[k]]

    def option_values():
        import wardrobe
        try:
            margin_mm = parse_float_opt(margin.get(), "Printer margin")
            cols_n = parse_int_opt(cols.get(), "Pages across")
            width_s = width.get().strip()
            if width_s:
                wardrobe.parse_width(width_s)
            wardrobe.parse_repeat(repeat.get())
            wardrobe.parse_shrink(shrink.get())
        except ValueError as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return None
        return dict(paper=paper.get(), trim=trim.get(), margin=margin_mm, blanks=blanks.get(),
                    cols=cols_n, width=width_s, nap=nap.get(), export=export_vec.get(),
                    repeat=repeat.get().strip(), uneven=uneven.get(), shrink=shrink.get().strip(), unit=unit.get())

    def open_preview():
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return
        keys = selected()
        if not keys:
            messagebox.showinfo(APP_NAME, "Click at least one garment first.")
            return
        who = person.get()
        if not os.path.exists(person_path(who)):
            messagebox.showinfo(APP_NAME, "Choose who the patterns are for (left side).")
            return
        if not ready(keys):
            return
        store_sa(who)
        store_machine(who)
        opts = option_values()
        if opts is None:
            return
        win = tk.Toplevel(root)
        win.title("Preview: finished measurements and fabric")
        win.configure(bg=C["bg"])
        win.geometry("%dx%d" % (S(760), S(620)))
        head = tk.Frame(win, bg=C["bg"])
        head.pack(fill="x", padx=S(20), pady=(S(18), S(8)))
        lab(head, "What you will get", 18, "bold", display=True).pack(anchor="w")
        lab(head, "No files are written. Yardage follows the cutting layout, including waste.",
            11, colour=C["sub"]).pack(anchor="w")
        txt = tk.Text(win, wrap="none", font=(MONO, 10), bg=C["log"], fg=C["text"],
                      relief="flat", padx=S(12), pady=S(10), insertbackground=C["text"])
        txt.pack(fill="both", expand=True, padx=S(20), pady=(0, S(8)))
        import fit as fitmod_f
        ed = tk.Frame(win, bg=C["bg"])
        ed.pack(fill="x", padx=S(20), pady=(0, S(6)))
        lab(ed, "Change a finished measurement:", 11, "bold").pack(side="left")
        g_box = ttk.Combobox(ed, values=[GLABEL[k] for k in keys], state="readonly", width=16, font=F(11))
        g_box.set(GLABEL[keys[0]])
        g_box.pack(side="left", padx=S(6))
        l_box = ttk.Combobox(ed, state="readonly", width=26, font=F(11))
        l_box.pack(side="left", padx=S(6))
        v_ent = ttk.Entry(ed, width=7, font=F(11), justify="right")
        v_ent.pack(side="left")
        lab(ed, unit.get(), 11, colour=C["sub"]).pack(side="left", padx=S(4))
        a_btn = ttk.Button(ed, text="Apply to this garment")
        a_btn.pack(side="left", padx=S(6))
        pstatus = lab(win, "Calculating...", 12, colour=C["sub"])
        pstatus.pack(anchor="w", padx=S(20), pady=(0, S(16)))
        res = {}

        def paint_labels(*_):
            k_ = next((k for k in keys if GLABEL[k] == g_box.get()), keys[0])
            row_ = next((r_ for r_ in res.get("rows", []) if r_["key"] == k_), None)
            labs = [l_ for l_, _ in (row_ or {}).get("finished", []) if fitmod_f.edit_key(k_, l_)]
            l_box.configure(values=labs)
            if labs and l_box.get() not in labs:
                l_box.set(labs[0])
        g_box.bind("<<ComboboxSelected>>", paint_labels)

        def apply_finished():
            import wardrobe as W_
            k_ = next((k for k in keys if GLABEL[k] == g_box.get()), None)
            if not k_ or not l_box.get():
                return
            try:
                target = parse_length(v_ent.get(), unit.get())
            except ValueError:
                pstatus.configure(text="Type the finished measurement you want, in %s." % unit.get(), fg="#d93025")
                return
            fresh = load_person(who)
            win.configure(cursor="watch")
            win.update()
            try:
                now, key_, val_, note_ = W_.set_finished(fresh, fitmod_f.numeric(fresh), k_, l_box.get(), target)
            except Exception as ex:
                pstatus.configure(text=str(ex), fg="#d93025")
                return
            finally:
                win.configure(cursor="")
            keep("design", fresh, who, garment=k_)
            pstatus.configure(text="%s %s is now %s (%s %+.0f mm for this garment only)%s." % (
                GLABEL[k_], l_box.get(), format_mm(now, unit.get()), fitmod_f.ADJ[key_][1].lower(), val_,
                ("; " + note_) if note_ else ""), fg=C["accent"])
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            work(job, done)
        a_btn.configure(command=apply_finished)

        def job():
            res["rows"] = preview_data(keys, person_path(who), nap=opts["nap"], width=opts["width"],
                                       repeat=opts["repeat"], uneven=opts["uneven"], shrink=opts["shrink"])
            return True

        def done(ok):
            if not ok:
                pstatus.configure(text="Could not calculate the preview; see Details.",
                                  fg="#d93025")
                return
            lines = []
            for row in res.get("rows", []):
                lines.append(row["title"])
                if row["yards"] is not None:
                    lines.append("  Buy %.2f yd (%.1f m) of the main fabric%s." % (
                        row["yards"], row["yards"] * 0.9144,
                        "; laid one way for nap" if opts["nap"] else ""))
                for label, value in row["finished"]:
                    e_ = (row.get("ease") or {}).get(label)
                    lines.append("    %-36s %s%s" % (label, format_mm(value, unit.get()), (
                        "   (ease %s%s)" % (format_mm(e_, unit.get()), ": tight, below the usual minimum"
                                            if e_ < 40 else "")) if e_ is not None else ""))
                for n in row["notes"]:
                    lines.append("  NOTE " + n)
                lines.append("")
            txt.insert("1.0", "\n".join(lines).rstrip() or "No finished measurements for this selection.")
            paint_labels()
            txt.configure(state="disabled")
            pstatus.configure(text="Preview only. Press Make my patterns to write the files.")

        work(job, done)

    def do_make(worn=None):
        """The patterns of the selected garments, or of an outfit ([garment, design], outfits.py) with one shopping list for all of it."""
        import outfits
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return
        keys = [g_ for g_, _ in worn] if worn else selected()
        if not keys:
            messagebox.showinfo(APP_NAME, "Click at least one garment first.")
            return
        who = person.get()
        if not os.path.exists(person_path(who)):
            messagebox.showinfo(APP_NAME, "Choose who the patterns are for (left side).")
            return
        if not ready(keys):
            return
        store_sa(who)
        store_machine(who)
        pdata = load_person(who)
        ck = pdata.get("_checks") or {}
        seen = set(ck.get("compared", [])) | set(ck.get("skipped_compare", []))
        first = [k for k in keys if not k.startswith("muslin") and k not in seen
                 and not os.path.isdir(os.path.join(out_dir(who), k))]
        if first:
            ans = messagebox.askyesnocancel(
                APP_NAME, "First time making the %s for %s.\n\nCompare with a garment you own first? It "
                "takes five minutes with a tape and catches a wrong measurement before you cut.\n\n"
                "Yes: open the comparison.   No: make them now (you will not be asked again for these)." % (
                    ", ".join(GLABEL[k].lower() for k in first), who), icon="question")
            if ans is None:
                return
            if ans:
                open_compare()
                return
            pdata.setdefault("_checks", {}).setdefault("skipped_compare", []).extend(first)
            keep("make", pdata, who)
        opts = option_values()
        if opts is None:
            return
        if worn:
            show("make")                                      # (where the progress and the files are shown)
        paper_kind = opts["paper"]
        trim_flag = opts["trim"]
        person_out = out_dir(who)
        settings.update(person=who, garments=selected() if worn else keys, paper=paper_kind, trim=trim_flag,
                        margin=margin.get(), blanks=opts["blanks"], cols=cols.get(),
                        width=opts["width"], nap=opts["nap"], export=opts["export"],
                        repeat=opts["repeat"], uneven=opts["uneven"], shrink=opts["shrink"])
        save_settings(settings)
        for w_ in results.winfo_children():
            w_.destroy()
        del logbuf[:]
        say("Making %s for %s...\n\n" % (", ".join(GLABEL[k] for k in keys), who))
        cancel_ev = threading.Event()
        busy["cancel"] = cancel_ev

        def job():
            import fit as fit_mod
            import needs
            import pipeline
            import wardrobe as W
            total = len(keys)
            raw, m = W.load_measurements(person_path(who))
            if worn:
                raw = outfits.dressed(raw, worn)              # each garment in the design it has in this outfit
            try:
                issues = fit_mod.validate_measurements(
                    raw, "mm", women=W.has_womens(keys) or None, path=person_path(who), needed=needs.needed(raw, keys))
            except fit_mod.MeasurementError as ex:
                for line in fit_mod.report(ex.issues):
                    print("  [MEASUREMENTS] " + line)
                return False
            for line in fit_mod.report(issues):
                print("  [MEASUREMENTS] " + line)
            width_mm = W.parse_width(opts["width"]) if opts["width"] else None
            # one draft feeds pieces, PDF and SVG/DXF: they cannot disagree
            made = pipeline.build_many(
                keys, raw, m, person_out, dict(
                    name=who, nap=opts["nap"], width=width_mm,
                    repeat=opts["repeat"], uneven=opts["uneven"], shrink=opts["shrink"],
                    paper_kind=paper_kind, trim=trim_flag, margin=opts["margin"],
                    blanks=opts["blanks"], cols=opts["cols"], unit=opts["unit"],
                    export_formats=("svg", "dxf", "cut", "aama", "g3d") if opts["export"] else ()),
                begun=lambda n, k: q.put(("progress", (n, total, ("Built " if k else "Building ") + GLABEL[k or keys[0]]))),
                cancelled=cancel_ev.is_set, log=lambda s: print(s))
            if made and worn:
                write_list(who, raw, m, worn, opts)
            return made

        def done(ok):
            prog.pack_forget()
            cancel_btn.pack_forget()
            go.state(["!disabled"])
            preview_btn.state(["!disabled"])
            see3d_btn.state(["!disabled"])
            status.configure(text="")
            busy["cancel"] = None
            cancelled = cancel_ev.is_set()
            outer, body = card(results, pad=16)
            outer.pack(fill="x", pady=(S(8), 0))
            top = tk.Frame(body, bg=C["card"])
            top.pack(fill="x")
            title = ("Build cancelled" if cancelled else
                     "✓  Your patterns are ready" if ok else
                     "Not finished: open Details, fix the problem, then make the patterns again")
            lab(top, title, 14, "bold", colour=C["accent"] if ok else "#d93025",
                display=True).pack(side="left")
            ttk.Button(top, text="Details", command=show_log).pack(side="right")
            ttk.Button(top, text="Open folder", command=lambda: open_path(person_out)).pack(
                side="right", padx=S(8))
            if not ok:
                lab(body, ("Stopped at your request. Any garments finished before the stop are kept."
                           if cancelled else
                           "No print buttons this time: a build or measurement check did not pass."),
                    11, colour=C["sub"], wraplength=S(620), justify="left").pack(anchor="w", pady=(S(8), 0))
                return
            import design
            pdata = load_person(person.get()) if os.path.exists(person_path(person.get())) else {}
            if worn:
                pdata = outfits.dressed(pdata, worn)
                ttk.Button(top, text="Shopping list", style="Accent.TButton", command=lambda: open_path(list_path(who))).pack(side="right")
            for k in keys:
                kdir = os.path.join(person_out, *design.folder(pdata, k).split("/"))
                pdf = os.path.join(kdir, "print", "%s_%s.pdf" % (k, paper_kind))
                html = os.path.join(kdir, "%s.html" % k)
                r = tk.Frame(body, bg=C["card"])
                r.pack(fill="x", pady=(S(8), 0))
                lab(r, GLABEL[k], 12, "bold").pack(side="left")
                chg = os.path.splitext(pdf)[0] + "_changed.pdf"

                def pdf_current(pdf, key, who):
                    """False when this PDF was made from another measurements/design set or
                    by another app version: its stamp is not today's, whatever its file date."""
                    import paper
                    import wardrobe
                    try:
                        man = paper.read_json(paper.manifest_path(pdf))
                        if not man:
                            return True
                        mark = wardrobe.stamp_mark(key, load_person(who), name=who)
                        if man.get("mark"):
                            if list(man["mark"]) != mark:
                                return False
                        else:                   # a manifest from before the mark was kept
                            code = man.get("code") or man.get("stamp", "").partition("#")[2][:6]
                            if code and code != mark[0].lstrip("#"):
                                return False
                        return not (man.get("app") and man["app"] != APP_VERSION)
                    except Exception as ex:      # a missing person must not stop a print
                        log_exception("checking the PDF's stamp", ex)
                        return True

                def open_print(p, full, key, who):
                    # Opening a PDF is not proof that it was printed: the changed-pieces
                    # baseline must describe the paper actually in the user's hand.
                    if not pdf_current(full, key, who) and not messagebox.askyesno(
                            APP_NAME,
                            "This PDF was made from an older set of measurements, fit or design, or by an "
                            "older version of the app. Its pieces may not be the ones shown now.\n\n"
                            "Make the patterns again before printing. Open the old PDF anyway?",
                            icon="warning", default=messagebox.NO, parent=root):
                        return
                    open_path(p)
                    try:
                        import paper
                        if messagebox.askyesno(
                                APP_NAME,
                                "Did you print every page of this PDF?\n\n"
                                "Yes: later builds compare against this print.\n"
                                "No: the previous printed baseline is kept.",
                                parent=root):
                            paper.mark_printed(full)
                            status.configure(text="Print baseline updated.")
                    except Exception as ex:
                        log_exception("marking a print", ex)

                def open_test_page(pdf):
                    """Just page 1: the scale-check square and how to print the rest."""
                    import paper
                    out = os.path.splitext(pdf)[0] + "_testpage.pdf"
                    try:
                        paper.cover_page(pdf, out)
                    except Exception as ex:
                        log_exception("test page", ex)
                        messagebox.showerror(APP_NAME, "Could not make the test page:\n%s" % ex)
                        return
                    open_path(out)

                def reprint_dialog(pdf, key, who):
                    """One or a few tile pages again, same ids and registration marks."""
                    import paper
                    if not pdf_current(pdf, key, who) and not messagebox.askyesno(
                            APP_NAME,
                            "This PDF was made from an older set of measurements, fit or design, or by an "
                            "older version of the app. Its pages may not be the pattern shown now.\n\n"
                            "Reprint pages from the old PDF anyway?",
                            icon="warning", default=messagebox.NO, parent=root):
                        return
                    try:
                        ids = paper.page_ids(pdf)
                    except Exception as ex:
                        log_exception("page list", ex)
                        messagebox.showerror(APP_NAME, "Could not read the PDF's pages:\n%s" % ex)
                        return
                    dw = tk.Toplevel(root)
                    dw.title("Reprint pages")
                    dw.configure(bg=C["bg"])
                    dw.transient(root)
                    lab(dw, "Which pages? (their ids, e.g. A1 B2, or page numbers: 1 = test page, 2 = map)",
                        12, "bold").pack(anchor="w", padx=S(16), pady=(S(14), S(2)))
                    lab(dw, "Tile pages in this PDF: %s" % (", ".join(sorted(ids)) or "none"),
                        10, colour=C["sub"], wraplength=S(480), justify="left").pack(
                            anchor="w", padx=S(16))
                    dw.var = tk.StringVar()
                    ttk.Entry(dw, textvariable=dw.var, width=30, font=F(12)).pack(
                        anchor="w", padx=S(16), pady=S(10))
                    br = tk.Frame(dw, bg=C["bg"])
                    br.pack(fill="x", padx=S(16), pady=(0, S(14)))

                    def ok():
                        names = dw.var.get().replace(",", " ").split()
                        tag = "".join(c for c in "_".join(names) if c.isalnum() or c in "-_") or "pages"
                        out = os.path.join(os.path.dirname(pdf), "%s_reprint_%s.pdf" % (key, tag))
                        try:
                            paper.reprint_pages(pdf, names, out)
                        except (ValueError, OSError) as ex:
                            messagebox.showerror(APP_NAME, str(ex), parent=dw)
                            return
                        dw.destroy()
                        open_path(out)
                    dw.ok = ok
                    ttk.Button(br, text="Make the PDF", style="Accent.TButton",
                               command=ok).pack(side="right")
                    ttk.Button(br, text="Cancel", command=dw.destroy).pack(side="right", padx=S(8))

                if os.path.exists(pdf):
                    ttk.Button(r, text="Print PDF", style="Accent.TButton",
                               command=lambda p=pdf, f=pdf, k=k, w=who: open_print(p, f, k, w)).pack(side="right")
                    ttk.Button(r, text="Test page", command=lambda p=pdf: open_test_page(p)).pack(
                        side="right", padx=S(8))
                    ttk.Button(r, text="Reprint pages", command=lambda p=pdf, k=k, w=who: reprint_dialog(p, k, w)).pack(
                        side="right", padx=S(8))
                if os.path.exists(chg) and os.path.exists(pdf) and os.path.getmtime(chg) >= os.path.getmtime(pdf) - 5:
                    ttk.Button(r, text="Only the changed pieces",
                               command=lambda p=chg, f=pdf, k=k, w=who: open_print(p, f, k, w)).pack(
                                   side="right", padx=S(8))
                if os.path.exists(html):
                    ttk.Button(r, text="Sewing instructions",
                               command=lambda p=html: open_path(p)).pack(side="right", padx=S(8))
                    ttk.Button(r, text="Sew it, step by step",
                               command=lambda d=kdir, k=k, w=who: begin_sewing(w, k, d)).pack(side="right", padx=S(8))
                if opts["export"]:
                    ex = os.path.join(kdir, "export")
                    if os.path.isdir(ex):
                        ttk.Button(r, text="SVG / DXF",
                                   command=lambda p=ex: open_path(p)).pack(side="right", padx=S(8))

        if work(job, done):
            go.state(["disabled"])
            preview_btn.state(["disabled"])
            see3d_btn.state(["disabled"])
            prog.configure(mode="determinate", maximum=len(keys), value=0)
            status.configure(text="Starting...")
            prog.pack(side="right", padx=S(4))
            cancel_btn.pack(side="right", padx=S(4))
        else:
            busy["cancel"] = None

    def do_sizes():
        """One garment in several sizes of the table, each a layer of one PDF (sizes.py)."""
        import sizes_window
        import wardrobe
        who = person.get()
        like = (who, load_person(who)) if who and os.path.exists(person_path(who)) else None
        keys = selected() + [k for k, _, _, _ in ALL_GARMENTS if not chosen[k]]
        return sizes_window.SizesWindow(root, keys, GLABEL, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit.get(), work,
                                        os.path.join(out_dir(who), "sizes") if who else os.path.join(data_dir(), "sizes"), like=like,
                                        women=wardrobe.has_womens(keys[:1]) or bool(like and has_bust_block(like[1])), letter=paper.get() == "letter",
                                        on_done=open_path)

    def do_3d():
        """The selected garments sewn on a dress form of this person (drape.py), in a process
        of its own, then shown in the web browser."""
        import drape
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return
        picked = selected()
        keys = [k for k in picked if k in drape.RECIPES]
        if not keys:
            messagebox.showinfo(APP_NAME, "3D can show these so far: %s.\n\nClick one of them first." % ", ".join(
                GLABEL[k] for k in drape.RECIPES if k in GLABEL))
            return
        who = person.get()
        if not os.path.exists(person_path(who)):
            messagebox.showinfo(APP_NAME, "Choose who the patterns are for (left side).")
            return
        if not ready(keys):
            return
        page = os.path.join(out_dir(who), "3D preview.html")
        for w_ in results.winfo_children():
            w_.destroy()
        del logbuf[:]
        say("3D view of %s for %s...\n\n" % (", ".join(GLABEL[k] for k in keys), who))
        cancel_ev = threading.Event()
        busy["cancel"] = cancel_ev
        res = {}

        def job():
            import tempfile
            import fit as fit_mod
            import needs
            import wardrobe as W
            raw, _ = W.load_measurements(person_path(who))
            try:
                fit_mod.validate_measurements(raw, "mm", women=W.has_womens(keys) or None, path=person_path(who), needed=needs.needed(raw, keys))
            except fit_mod.MeasurementError as ex:
                res["errors"] = {}
                for line in fit_mod.report(ex.issues):
                    print("  [MEASUREMENTS] " + line)
                return False
            os.makedirs(out_dir(who), exist_ok=True)
            talk = tempfile.mkdtemp(prefix="spm3d_")
            try:
                p = start_tool(["drape"] + keys + ["--measurements", person_path(who), "--name", who,
                                                   "--out", page, "--talk", talk])

                def read():
                    try:
                        with open(os.path.join(talk, "status.json"), encoding="utf-8") as f:
                            return json.load(f)
                    except (OSError, ValueError):
                        return {}
                seen, asked = 0, None
                while p.poll() is None:
                    if cancel_ev.is_set() and asked is None:
                        with open(os.path.join(talk, "stop"), "w"):
                            pass
                        asked = time.time()
                    if asked and time.time() - asked > 15:
                        p.kill()
                    n = read().get("done", 0)
                    if n > seen:
                        seen = n
                        q.put(("progress", (n, len(keys), "Sewing in 3D (%d of %d done)" % (n, len(keys)))))
                    time.sleep(0.15)
                res.update(read())
            finally:
                shutil.rmtree(talk, ignore_errors=True)
            for line in res.get("lines", []):
                print(line)
            if p.returncode and not cancel_ev.is_set() and not res.get("lines"):
                print("The 3D view stopped by itself (code %s)." % p.returncode)
            return p.returncode == 0 and not cancel_ev.is_set()

        def done(ok):
            prog.pack_forget()
            cancel_btn.pack_forget()
            for b_ in (go, preview_btn, see3d_btn):
                b_.state(["!disabled"])
            status.configure(text="")
            busy["cancel"] = None
            cancelled = cancel_ev.is_set()
            outer, body = card(results, pad=16)
            outer.pack(fill="x", pady=(S(8), 0))
            top = tk.Frame(body, bg=C["card"])
            top.pack(fill="x")
            lab(top, "3D view cancelled" if cancelled else "✓  The 3D view is open in your web browser" if ok else
                "No 3D view this time", 14, "bold", colour=C["accent"] if ok else "#d93025",
                display=True).pack(side="left")
            ttk.Button(top, text="Details", command=show_log).pack(side="right")
            notes = ["%s: %s." % (GLABEL.get(k, k), e) for k, e in (res.get("errors") or {}).items()]
            left = [GLABEL[k] for k in picked if k not in keys]
            if left:
                notes.append("Not in 3D yet: %s." % ", ".join(left))
            if ok:
                ttk.Button(top, text="Show it again", command=lambda: open_path(page)).pack(side="right", padx=S(8))
                notes.append("An early preview: the form's depth and the fabric's stretch are estimates. A sewn "
                             "muslin still decides the fit.")
                open_path(page)
            elif not cancelled and not notes:
                notes.append("Open Details to see why.")
            if notes:
                lab(body, " ".join(notes), 11, colour=C["sub"], wraplength=S(840), justify="left").pack(
                    anchor="w", pady=(S(8), 0))
            see3d["last"] = (ok, cancelled, res)

        if work(job, done):
            for b_ in (go, preview_btn, see3d_btn):
                b_.state(["disabled"])
            prog.configure(mode="determinate", maximum=len(keys), value=0)
            status.configure(text="Sewing in 3D (about half a minute)...")
            prog.pack(side="right", padx=S(4))
            cancel_btn.pack(side="right", padx=S(4))
        else:
            busy["cancel"] = None

    see3d = {"last": None}

    def do_cancel():
        ev = busy.get("cancel")
        if ev:
            ev.set()
            status.configure(text="Cancelling after this step...")

    cancel_btn.configure(command=do_cancel)
    go.configure(command=do_make)
    preview_btn.configure(command=open_preview)
    see3d_btn.configure(command=do_3d)

    # ---- the Outfit page (outfit_page.py)
    def list_path(who):
        return os.path.join(out_dir(who), "Shopping list.html")

    def write_list(who, raw, m, worn, opts):
        import outfits
        import wardrobe as W
        return outfits.list_for(raw, m, worn, list_path(who), who, opts["unit"], names=GLABEL, nap=opts["nap"], width=W.parse_width(opts["width"]) if opts["width"] else None,
                                stripes=W.parse_repeat(opts["repeat"]), uneven=opts["uneven"], shrink=W.parse_shrink(opts["shrink"]))

    def do_list(worn):
        """Only the shopping list of an outfit, opened in the web browser."""
        who, opts = person.get(), option_values()
        if opts is None or not ready([g_ for g_, _ in worn]):
            return

        def job():
            import outfits
            import wardrobe as W
            raw, m = W.load_measurements(person_path(who))
            write_list(who, outfits.dressed(raw, worn), m, worn, opts)
            return True
        work(job, lambda ok: open_path(list_path(who)) if ok else messagebox.showerror(APP_NAME, "The shopping list could not be written."))

    def show_outfit():
        if outfit["page"] is None:
            import outfit_page
            import outfits
            kit = types.SimpleNamespace(root=root, tk=tk, ttk=ttk, C=C, S=S, F=F, lab=lab, Scroll=Scroll, asset=asset, dark=dark)
            order = sorted((g_ for g_ in ALL_GARMENTS if g_[0] in outfits.WORN), key=lambda g_: g_[3] != ("Women's" if block_var.get() == "darts" else "Men's & unisex"))
            outfit["page"] = outfit_page.Page(kit, outfit_frame, [(g_[0], GLABEL[g_[0]]) for g_ in order], lambda: load_person(person.get()),
                                              lambda data, owner="outfits": keep(owner, data, person.get()), open_design, do_make, do_list, lambda: out_dir(person.get()),
                                              lambda: {n_: f_ for n_ in fabric_names(settings) for f_ in [fabric_get(settings, n_)] if any(f_[k_] for k_ in tested)})
        outfit["page"].show()

    def printed_manifest(key, pdata):
        """The manifest of the print this person has of a garment's selected version
        (paper.py), for the designer's 'changed since your print' marks; None if none."""
        import design
        import paper
        pdf = os.path.join(out_dir(), *design.folder(pdata, key).split("/"), "print",
                           "%s_%s.pdf" % (key, settings.get("paper", "letter")))
        return paper.read_json(paper.printed_path(pdf))

    def open_design(key=None, version=None):
        """The design editor (designer.py) for a garment (the first selected one): details such as
        collar, pockets and buttons, and the outlines, dragged with the mouse. version: the design to open ("" as drafted)."""
        import design
        import designer
        who, sel = person.get(), [key] if key else selected()
        if not os.path.exists(person_path(who)):
            messagebox.showinfo(APP_NAME, "Choose who the patterns are for (left side).")
            return None
        if not ready(sel[:1]):                              # what is typed counts, saved or not
            return None
        if key and version is not None:
            data = load_person(who)
            if (design.current_version(data, key) or "") != version and version in [""] + design.versions(data, key):
                keep("design", design.select_version(data, key, version or None), who, key)
        win = designs.get(who)
        if win is not None and win.winfo_exists():        # one window a person: two would undo each other
            win.deiconify()
            win.lift()
            win.focus_force()
            if sel:
                win.window.show_garment(sel[0])
            return win
        try:
            designs[who] = designer.open_designer(
                root, person_path(who), sel[0] if sel else "vest",
                garments=list(GLABEL.items()), dark=dark, name=who,
                save=lambda _path, raw, garment: keep("design", raw, who, garment), scale=kdpi, printed=printed_manifest,
                prefs=settings.setdefault("design_window", {}), on_closed=lambda: save_settings(settings), unit=unit.get(),
                on_saved=lambda k: (paint_versions(), outfit["page"] and who == person.get() and outfit["page"].redesigned(k), status.configure(
                    text="Design of the %s saved for %s." % (GLABEL[k].lower(), who))))
        except Exception as ex:
            log_exception("opening the designer", ex)
            messagebox.showerror(APP_NAME, "Could not open the designer:\n%s" % ex)
        return designs.get(who)

    design_btn.configure(command=open_design)

    def open_muslin(key):
        if key not in chosen:
            return
        for k in cards:
            chosen[k] = (k == key)
            paint(k)
        show("make")
        status.configure(text="%s: selected" % GLABEL[key].split(": ")[-1].capitalize())

    def sew_on(p):
        """Sew a project (projects.py) step by step, from where it was left. -> the window, or None."""
        import projects
        import sew_window

        def finished(p_):
            if messagebox.askyesno(APP_NAME, "All the steps are done. Well sewn!\n\nDo you want to note how it fits? What you see on it corrects the next one.", parent=root):
                sewn_of(p_)
        try:
            return sew_window.SewWindow(root, projects.Shelf(data_dir()), p["id"], dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), sewn=finished, booklet=booklet_of)
        except projects.ShelfError as ex:
            messagebox.showinfo(APP_NAME, "This cannot be sewn step by step: %s." % ex)
            return None

    def booklet_of(p):
        path = os.path.join(p["folder"], "%s.html" % p["garment"])
        if os.path.exists(path):
            open_path(path)
        else:
            messagebox.showinfo(APP_NAME, "Its booklet is not there any more. Make the pattern again.")

    def sewn_of(p):
        """"I sewed this" for a project: of the person it is for."""
        if p["who"] != person.get():
            if p["who"] not in list_people() or not may_leave():
                return None
            switch_to(p["who"])
        return open_sewn(p["garment"])

    def begin_sewing(who, key, folder):
        """The pattern in this folder, step by step: a new project, or the one that is open."""
        import projects
        try:
            p = projects.Shelf(data_dir()).start(who, key, folder, stage="cutting")
        except (OSError, projects.ShelfError) as ex:
            messagebox.showerror(APP_NAME, "The list of what you sew cannot be used: %s." % ex)
            return None
        return sew_on(p)

    def open_shelf():
        """What is being sewn and the fabric there is (sew_window.py). -> the window"""
        import projects
        import sew_window
        return sew_window.ShelfWindow(root, projects.Shelf(data_dir()), dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit=unit.get(), sew=sew_on,
                                      booklet=booklet_of, folder=lambda p: open_path(p["folder"]), sewn=sewn_of)

    def open_sewn(key):
        """What was made of a garment and how it fits (sewn_window.py). -> the window, or None."""
        import design
        import sewn_window
        who = person.get()
        if not os.path.exists(person_path(who)):
            messagebox.showinfo(APP_NAME, "Choose who the patterns are for (left side).")
            return None
        if not save_typed():                              # what is typed counts, saved or not
            return None

        def save(new, scope):
            keep("sewn", new, who, key)
            keep("fit" if scope == "all" else "design", new, who, key)
            if who == current["who"]:
                fill_fit()
                paint_versions()

        def photo(path, px):
            k_ = ("sewn", path, os.path.getmtime(path), px)
            if k_ not in imgs:
                try:
                    im = Image.open(path).convert("RGB")
                except Exception:
                    return None
                im.thumbnail((px, px))
                imgs[k_] = ImageTk.PhotoImage(im)
            return imgs[k_]
        kit = types.SimpleNamespace(root=root, tk=tk, ttk=ttk, filedialog=filedialog, C=C, S=S, F=F, lab=lab, card=card, Scroll=Scroll, asset=asset,
                                    segmented=segmented, dark=dark, photo=photo, open_path=open_path)
        return sewn_window.open_window(kit, who, key, GLABEL[key], lambda: load_person(who), save, out_dir(who), unit.get(),
                                       code=lambda d: fitmod.measurement_code(design.stamp_cfg(d, key)), design=lambda d: design.current_version(d, key) or "")

    def open_yards():
        """How far a length of muslin goes, and what to sew first (yards.py). -> the window, or None."""
        import tempfile

        import yards
        who = person.get()
        if busy["on"]:
            messagebox.showinfo(APP_NAME, "Still working on the last job - please wait a moment.")
            return None
        if not os.path.exists(person_path(who)) or not save_typed():
            return None
        first = yards.muslins(load_person(who))
        if not ready(first):
            return None
        metric = unit.get() == "cm"
        win = tk.Toplevel(root)
        win.title("How far does my muslin go?")
        win.configure(bg=C["bg"])
        win.geometry("%dx%d" % (S(980), S(820)))
        lab(win, "How far does my muslin go?", 18, "bold", display=True).pack(anchor="w", padx=S(20), pady=(S(18), S(2)))
        lab(win, "What to sew first, what is cut together, and what is left. The second round waits until the first has been worn and read.",
            11, colour=C["sub"]).pack(anchor="w", padx=S(20))
        row = tk.Frame(win, bg=C["bg"])
        row.pack(fill="x", padx=S(20), pady=S(10))
        lab(row, "I have", 12).pack(side="left")
        win.length = ttk.Entry(row, width=6, font=F(12), justify="right")
        win.length.insert(0, "9" if metric else "10")
        win.length.pack(side="left", padx=S(6))
        lab(row, "%s,  this wide:" % ("m" if metric else "yards"), 12).pack(side="left")
        win.wide = ttk.Entry(row, width=6, font=F(12), justify="right")
        win.wide.insert(0, "115" if metric else "45")
        win.wide.pack(side="left", padx=S(6))
        lab(row, "%s    Then try in muslin:" % ("cm" if metric else "in"), 12).pack(side="left")
        none_ = "nothing more"
        titles = [t for k, t in GLABEL.items() if not k.startswith("muslin")]
        win.then = ttk.Combobox(row, values=[none_] + titles, state="readonly", width=24, font=F(12))
        win.then.set(GLABEL["womens_shirt" if first[0] == "muslin_bodice" else "shirt"])
        win.then.pack(side="left", padx=S(6))
        go = ttk.Button(row, text="Work it out")
        go.pack(side="left", padx=S(6))
        view = tk.Label(win, bg="white")
        view.pack(fill="both", expand=True, padx=S(20), pady=(0, S(8)))
        win.said = lab(win, "", 11, wraplength=S(930), justify="left")
        win.said.pack(anchor="w", padx=S(20))
        foot = tk.Frame(win, bg=C["bg"])
        foot.pack(fill="x", padx=S(20), pady=S(12))
        win.got = None
        win.pdf = os.path.join(out_dir(who), "muslin plan.pdf")

        def run(*_):
            try:
                length = yards.parse_length(win.length.get().strip() + (" m" if metric else " yd"))
                wide = lengths.parse(win.wide.get(), unit.get())
                if not 300 <= wide <= 4000:
                    raise ValueError("How wide is the muslin? For example %s." % ("115 cm" if metric else "45 in"))
            except ValueError as ex:
                win.said.configure(text=str(ex), fg="#d93025")
                return
            then = garment_of(win.then.get())
            if then and not ready([then]):
                return
            go.configure(state="disabled")
            win.said.configure(text="Laying it out...", fg=C["sub"])
            res, tmp = {}, tempfile.mkdtemp()

            def job():
                import wardrobe as W_
                raw, m = W_.load_measurements(person_path(who))
                res["no"] = ""
                last = W_.build_garment(then, raw, m) if then else None
                if last is not None and not yards.in_muslin(last):
                    res["no"] = "  %s is cut from a cloth that stretches: muslin would not tell you anything, so it is left out." % GLABEL[then]
                    last = None
                rounds, left = yards.plan(raw, m, length, wide, then if last is not None else None, {then: last} if last is not None else None)
                yards.draw(rounds, left, wide, os.path.join(tmp, "plan.png"), unit.get(), who)
                os.makedirs(out_dir(who), exist_ok=True)
                yards.draw(rounds, left, wide, win.pdf, unit.get(), who)
                res.update(rounds=rounds, left=left)
                return True

            def done(ok):
                if not win.winfo_exists():
                    shutil.rmtree(tmp, ignore_errors=True)
                    return
                go.configure(state="normal")
                if ok:
                    im = Image.open(os.path.join(tmp, "plan.png")).convert("RGB")
                    im.thumbnail((max(S(300), view.winfo_width()), max(S(220), view.winfo_height())), Image.LANCZOS)
                    win.photo = ImageTk.PhotoImage(im)
                    view.configure(image=win.photo)
                    say_ = " ".join("%s takes %s%s." % (r_["title"], yards.say(r_["length"], unit.get()), "" if r_["fits"] else ": there is not enough left for it")
                                    for r_ in res["rounds"])
                    flat_ = "  " + yards.FLAT if any(r_["flat"] and r_["fits"] for r_ in res["rounds"]) else ""
                    win.said.configure(text="%s Left over: %s.%s%s" % (say_, yards.say(res["left"], unit.get()), flat_, res["no"]), fg=C["text"])
                    win.got = res
                    pdf_b.configure(state="normal")
                else:
                    win.said.configure(text="Could not work it out; see Details on the Make page.", fg="#d93025")
                shutil.rmtree(tmp, ignore_errors=True)
            work(job, done)

        def make_them():
            for k in cards:
                chosen[k] = k in first
                paint(k)
            show("make")
            status.configure(text="The fitting muslins: selected")
        go.configure(command=run)
        win.run, win.make_them = run, make_them
        ttk.Button(foot, text="Choose the first round to make", command=make_them).pack(side="left")
        pdf_b = ttk.Button(foot, text="Open the plan as a PDF", state="disabled", command=lambda: open_path(win.pdf))
        pdf_b.pack(side="left", padx=S(8))
        win.after(200, run)
        return win

    def open_compare():
        import compare as cmp
        win = tk.Toplevel(root)
        win.title("Compare with a garment you own")
        win.configure(bg=C["bg"])
        win.geometry("%dx%d" % (S(760), S(680)))
        lab(win, "Copy the fit of a favourite garment", 18, "bold", display=True).pack(
            anchor="w", padx=S(20), pady=(S(18), S(2)))
        lab(win, "Lay it flat and smooth, buttoned or zipped. Measure across the front; chest, "
            "waist, hips and leg opening are doubled when 'Measured flat' is ticked.",
            11, colour=C["sub"], wraplength=S(700), justify="left").pack(anchor="w", padx=S(20))
        top = tk.Frame(win, bg=C["bg"])
        top.pack(fill="x", padx=S(20), pady=S(10))
        lab(top, "Garment", 12, "bold").pack(side="left")
        gvar = tk.StringVar(value=GLABEL.get("shirt", ALL_GARMENTS[0][1]))
        ttk.Combobox(top, textvariable=gvar, values=list(GLABEL.values()),
                     state="readonly", width=26, font=F(12)).pack(side="left", padx=(S(8), S(18)))
        lab(top, "Units", 12, "bold").pack(side="left")
        uvar = tk.StringVar(value=unit.get())
        ttk.Combobox(top, textvariable=uvar, values=["in", "cm"], state="readonly", width=5,
                     font=F(12)).pack(side="left", padx=(S(8), S(18)))
        flat = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Measured flat", variable=flat).pack(side="left")
        fields = {}
        own_boxes = {k_: lengths.Field() for k_, _, _, _ in cmp.FIELDS}
        comp_units = []
        prev_unit = {"u": uvar.get()}
        for k, label, how, circ in cmp.FIELDS:
            row = tk.Frame(win, bg=C["bg"])
            row.pack(fill="x", padx=S(20), pady=S(3))
            lab(row, label, 12, "bold", width=15, anchor="w").pack(side="left")
            e = ttk.Entry(row, width=8, font=F(12), justify="right")
            e.pack(side="right")
            ul = lab(row, uvar.get(), 11, colour=C["sub"], width=3)
            ul.pack(side="right")
            comp_units.append(ul)
            lab(row, how, 10, colour=C["sub"], wraplength=S(500), justify="left").pack(
                side="left", padx=S(8))
            fields[k] = (e, circ)

        def on_compare_unit(*_):
            new = uvar.get()
            old = prev_unit["u"]
            if new == old:
                return
            for k_, (e, _circ) in fields.items():
                try:
                    put_text(e, own_boxes[k_].turn(e.get(), old, new))
                except ValueError:
                    continue
            for ul in comp_units:
                ul.configure(text=new)
            prev_unit["u"] = new

        uvar.trace_add("write", on_compare_unit)
        statusc = lab(win, "", 11, colour=C["sub"], wraplength=S(700), justify="left")
        statusc.pack(anchor="w", padx=S(20), pady=(S(4), S(8)))
        txt = tk.Text(win, height=10, wrap="none", font=(MONO, 10), bg=C["log"],
                      fg=C["text"], relief="flat", padx=S(10), pady=S(8))
        txt.pack(fill="both", expand=True, padx=S(20))
        btns = tk.Frame(win, bg=C["bg"])
        btns.pack(fill="x", padx=S(20), pady=S(12))
        apply_btn = ttk.Button(btns, text="Apply this fit", style="Accent.TButton")
        apply_btn.pack(side="right")
        apply_btn.state(["disabled"])
        res = {}

        def do_it():
            fav = {}
            for k, (e, circ) in fields.items():
                try:
                    v = own_boxes[k].read(e.get(), uvar.get())
                except ValueError as ex:
                    messagebox.showerror(APP_NAME, "%s (%s)." % (ex, cmp.FLABEL[k]), parent=win)
                    return
                if v is not None:
                    fav[k] = v * (2 if flat.get() and circ else 1)
            if not fav:
                messagebox.showwarning(APP_NAME, "Enter at least one measurement of the garment.",
                                        parent=win)
                return
            key = garment_of(gvar.get())
            who = person.get()
            if not ready([key]):
                return
            res.clear()
            apply_btn.state(["disabled"])
            statusc.configure(text="Drafting the comparison...", fg=C["sub"])

            def job():
                import wardrobe as W
                raw, m = W.load_measurements(person_path(who))
                res.update(raw=raw, data=cmp.compare(key, raw, m, fav), key=key, who=who)
                return True

            def done(ok):
                if not ok:
                    statusc.configure(text="Could not compare; see Details.", fg="#d93025")
                    return
                data = res["data"]
                unit_ = uvar.get()

                def fmt(mm):
                    return ("%.1f in" % (mm / MM_PER_IN)) if unit_ == "in" else (
                        "%.1f cm" % (mm / 10.0))

                lines = ["%-16s %12s %12s %12s" % ("", "pattern", "yours", "difference")]
                for _k, label, pat, yours, diff in data["rows"]:
                    lines.append("%-16s %12s %12s %12s" % (
                        label, fmt(pat), fmt(yours),
                        ("+" if diff >= 0 else "-") + fmt(abs(diff))))
                lines += ["", "Fit style for %s: %s (now %s)" % (
                    GLABEL[res["key"]], data["style"], data["current_style"])]
                lines += ["  " + n for n in data["notes"]]
                txt.configure(state="normal")
                txt.delete("1.0", "end")
                txt.insert("1.0", "\n".join(lines))
                txt.configure(state="disabled")
                statusc.configure(text="Compare done. Apply if it looks right.", fg=C["sub"])
                apply_btn.state(["!disabled"])
                try:                                  # a garment that fits is checked evidence
                    fresh = load_person(res["who"])
                    ck = fresh.setdefault("_checks", {}).setdefault("compared", [])
                    if res["key"] not in ck:
                        ck.append(res["key"])
                        keep("make", fresh, res["who"])
                except Exception:
                    pass

            work(job, done)

        def apply_it():
            if "data" not in res:
                return
            who = res["who"]
            fresh = load_person(who)
            cmp.apply(fresh, res["key"], res["data"])
            keep("fit", fresh, who)
            if who == current["who"]:
                fill_fit()
            statusc.configure(text="Applied to %s. Every garment after this uses the corrections."
                              % who, fg=C["accent"])

        apply_btn.configure(command=apply_it)
        ttk.Button(btns, text="Compare", style="Accent.TButton", command=do_it).pack(
            side="right", padx=S(8))
        ttk.Button(btns, text="Close", command=win.destroy).pack(side="right")

    # ================================================================ page: fit and corrections
    import fit as fitmod
    pf = make_page("fit", "Fit and corrections", "Sew a calico muslin, pin out the folds, and record "
                   "what you changed. Every garment after that is drafted with it.")
    fbar = tk.Frame(pf, bg=C["bg"])
    fbar.pack(side="bottom", fill="x", padx=S(32), pady=S(16))
    ttk.Button(fbar, text="Save fit", style="Big.Accent.TButton",
               command=lambda: save_fit()).pack(side="right")
    fit_msg = lab(fbar, "", 12, colour=C["accent"])
    fit_msg.pack(side="right", padx=S(16))
    scf = Scroll(pf, C["bg"])
    scf.pack(fill="both", expand=True, padx=(S(32), S(12)))

    of, cf = card(scf.inner)
    of.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(cf, "Fit style", 16, "bold", display=True).pack(anchor="w")
    lab(cf, "Slim, regular or relaxed scales the ease of the garment. It can apply to every "
        "garment or to one garment; the corrections below always apply to every garment.",
        11, colour=C["sub"], wraplength=S(820), justify="left").pack(anchor="w", pady=(S(2), S(10)))
    frow = tk.Frame(cf, bg=C["card"])
    frow.pack(fill="x", pady=(0, S(8)))
    lab(frow, "Apply to", 12, "bold").pack(side="left")
    fit_target = tk.StringVar(value=settings.get("fit_target") if settings.get("fit_target") in
                              FIT_TARGETS else "All garments")
    target_box = ttk.Combobox(frow, textvariable=fit_target, values=FIT_TARGETS, state="readonly",
                              width=28, font=F(12))
    target_box.pack(side="left", padx=(S(10), S(22)))
    style_var = tk.StringVar(value="regular")
    segmented(frow, style_var, (("slim", "Slim"), ("regular", "Regular"),
                                ("relaxed", "Relaxed"))).pack(side="left")
    lab(cf, "Slim: about two thirds of the drafted ease. Regular: as drafted. Relaxed: about a "
        "third more.", 11, colour=C["sub"]).pack(anchor="w")

    of2, cf2 = card(scf.inner)
    of2.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(cf2, "Corrections", 16, "bold", display=True).pack(anchor="w")
    lab(cf2, "Positive numbers add room or length, numbers with a minus take away. Fractions are fine (-1 3/8). Leave a field "
        "blank for no correction. A correction is limited to its safe range and saved in whole millimetres.", 11, colour=C["sub"],
        wraplength=S(820), justify="left").pack(anchor="w", pady=(S(2), S(10)))
    fig_notes = {}
    for key, label, help_text, direction, tgt, lo, hi in fitmod.ADJUSTMENTS:
        row = tk.Frame(cf2, bg=C["card"])
        row.pack(fill="x", pady=S(4))
        txt = tk.Frame(row, bg=C["card"])
        txt.pack(side="left", fill="x", expand=True)
        lab(txt, label, 12, "bold").pack(anchor="w")
        lab(txt, "%s (%s)" % (help_text, direction), 10, colour=C["sub"], wraplength=S(620),
            justify="left").pack(anchor="w")
        fig_notes[key] = lab(txt, "", 10, "bold", colour=C["accent"])
        fig_notes[key].pack(anchor="w")
        rng = lab(row, range_text(lo, hi, unit.get()), 10, colour=C["sub"], width=18)
        rng.pack(side="right", padx=(S(8), 0))
        u = lab(row, "in", 12, colour=C["sub"], width=3)
        u.pack(side="right")
        e = ttk.Entry(row, width=7, font=F(13), justify="right")
        e.pack(side="right")
        fit_entries[key] = (e, u, rng)
        fit_boxes[key] = lengths.Field(parts=16, signed=True)

    of3, cf3 = card(scf.inner)
    of3.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(cf3, "Test the fit", 16, "bold", display=True).pack(anchor="w")
    lab(cf3, "Make the muslin closest to what you are sewing. It is quick, in cheap calico, with "
        "balance lines at the chest, waist, hip and knee. Read it in the booklet, then come back "
        "here with the numbers.", 11, colour=C["sub"], wraplength=S(820), justify="left").pack(
            anchor="w", pady=(S(2), S(10)))
    mrow = tk.Frame(cf3, bg=C["card"])
    mrow.pack(fill="x")
    for key_, title_, _desc, _grp in MUSLINS:
        ttk.Button(mrow, text="Make a " + title_.split(": ")[-1],
                   command=lambda k=key_: open_muslin(k)).pack(side="left", padx=(0, S(8)))
    ttk.Button(mrow, text="How far does my muslin go?", command=lambda: open_yards()).pack(side="left", padx=(S(8), 0))
    ttk.Button(mrow, text="Compare with a garment you own", command=lambda: open_compare()).pack(
        side="left", padx=(S(16), 0))

    mrow2 = tk.Frame(cf3, bg=C["card"])
    mrow2.pack(fill="x", pady=(S(8), 0))
    lab(mrow2, "Sewn one? Choose what you see from pictures:", 11, colour=C["sub"]).pack(side="left", padx=(0, S(8)))
    for key_, title_, _desc, _grp in MUSLINS:
        ttk.Button(mrow2, text="How does the %s fit?" % title_.split(": ")[-1], command=lambda k=key_: open_sewn(k)).pack(side="left", padx=(0, S(8)))

    def fill_fit(style_only=False):
        raw = current["data"] or {}
        if not raw:
            try:
                raw = load_person(person.get())
            except Exception:
                raw = {}
        target = FIT_TARGET_KEY.get(fit_target.get(), "all")
        style_var.set(fitmod.style_for(raw, target))
        if style_only:
            return
        vals = fit_values(raw)
        for key, (e, u, _rng) in fit_entries.items():
            put_text(e, fit_boxes[key].put(vals.get(key) or None, unit.get()))
            u.configure(text=unit.get())
        current["fit"] = fit_now()
        paint_fig_notes()
        fit_msg.configure(text="")

    def fit_now():
        return {key: e.get().strip() for key, (e, _u, _rng) in fit_entries.items()}

    def fit_typed():
        """True when the Fit page holds something that is not saved."""
        return current["fit"] is not None and (fit_now() != current["fit"] or style_var.get() != fitmod.style_for(
            current["data"] or {}, FIT_TARGET_KEY.get(fit_target.get(), "all")))

    def paint_fig_notes(*_):
        pre = fitmod.figure_adjust({"figure": {k_: v_.get() for k_, v_ in figure_vars.items()}})
        import sewn
        learnt = sewn.reasons(current["data"], None, length=lambda mm: "%s %s" % (format_length(mm, unit.get(), 16, plus=True), unit.get()))
        for key, l_ in fig_notes.items():
            v = pre.get(key)
            l_.configure(text="\n".join((["%s %s from your shape (Measurements page); what you type here adds on top"
                                          % (format_length(v, unit.get(), 16, plus=True), unit.get())] if v else []) + learnt.get(key, [])),
                         wraplength=S(620), justify="left")
    for v_ in figure_vars.values():
        v_.trace_add("write", paint_fig_notes)
    unit_told.append(paint_fig_notes)

    def save_fit():
        target = FIT_TARGET_KEY.get(fit_target.get(), "all")
        raw = dict(current["data"] or {})
        adj = {}
        for key, (e, u, _rng) in fit_entries.items():
            try:
                v = fit_boxes[key].read(e.get(), unit.get())
            except ValueError as ex:
                messagebox.showerror(APP_NAME, "%s (%s)." % (ex, fitmod.ADJ[key][1]))
                return False
            if v is not None:
                adj[key] = v
        new, notes = fit_write(raw, target, style_var.get(), adj)
        keep("fit", new)
        settings["fit_target"] = fit_target.get()
        save_settings(settings)
        fill_fit()
        fit_msg.configure(text="Saved for %s" % current["who"])
        root.after(4000, lambda: fit_msg.configure(text=""))
        if notes:
            messagebox.showinfo(APP_NAME, "Some corrections were limited to keep the draft sane:\n\n" +
                                "\n".join("•  " + n for n in notes))
        return True

    def save_typed():
        """Save what is typed on the Measurements and Fit pages: before anything is made from it, it counts,
        saved or not. False when it cannot be saved (the reason has been shown)."""
        return bool(do_save(quiet=True) and (not fit_typed() or save_fit()))

    def ready(keys):
        """save_typed(), and the measurements these garments are drafted from are there; else it names them and shows their fields."""
        if not save_typed():
            return False
        import needs
        data = load_person(person.get())
        lack = {k: needs.missing(data, k) for k in keys}
        lack = {k: v for k, v in lack.items() if v}
        if not lack:
            return True
        show("measure")
        only_box.set(GLABEL[next(iter(lack))])
        paint_block()
        messagebox.showinfo(APP_NAME, "Not measured yet:\n\n%s\n\nTheir fields are on the Measurements page now." % "\n".join(
            "•  %s: %s" % (GLABEL[k], ", ".join(flab[q].lower() for q in v)) for k, v in lack.items()))
        return False

    def may_leave():
        """Before another person is shown or the window closes: ask about what is typed and not saved.
        False = stay."""
        what = (["measurements"] if form_now() != current["form"] else []) + (["fit corrections"] if fit_typed() else [])
        if not what or not current["who"] or not os.path.exists(person_path(current["who"])):
            return True
        ans = messagebox.askyesnocancel(APP_NAME, "The %s typed for %s are not saved yet. Save them first?" % (
            " and ".join(what), current["who"]), icon="question")
        return ans is not None and (not ans or save_typed())

    target_box.bind("<<ComboboxSelected>>", lambda e: fill_fit(style_only=True))

    # ================================================================ page: outfit
    outfit_frame = make_page("outfit", "Outfit", "Your body from your measurements, and what you would like to wear on it. Drag garments onto the body: all of it is seen "
                             "together, and all its patterns come with one shopping list.")

    # ================================================================ page: projector
    pp = make_page("project", "Projector", "Optional: trace the pieces straight onto fabric with a "
                   "projector pointing down at the floor.")
    scp = Scroll(pp, C["bg"])
    scp.pack(fill="both", expand=True, padx=(S(32), S(12)))
    try:
        import keystone
        mons = keystone.list_monitors()
    except Exception:
        mons = [(0, 0, root.winfo_screenwidth(), root.winfo_screenheight(), True)]
    mon_names = ["Screen %d: %d x %d%s" % (i + 1, m[2], m[3], "  (this computer)" if m[4] else
                                           "  (probably the projector)") for i, m in enumerate(mons)]
    o1, c1 = card(scp.inner)
    o1.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(c1, "1   Set up", 16, "bold", display=True).pack(anchor="w")
    lab(c1, "Connect the projector as a second screen, point it straight down, and turn its own keystone "
        "correction off." + (" On a Mac, set it to extend the desktop, not mirror it (System Settings > "
                             "Displays), before you open this app." if MAC else ""), 11, colour=C["sub"], wraplength=S(760), justify="left").pack(anchor="w", pady=(S(2), S(12)))
    g1 = tk.Frame(c1, bg=C["card"])
    g1.pack(fill="x")
    srow = tk.Frame(g1, bg=C["card"])
    srow.pack(fill="x", pady=S(4))
    lab(srow, "Projector screen", 12, "bold", width=18, anchor="w").pack(side="left")
    mon = tk.StringVar()
    default_mon = next((i for i, m in enumerate(mons) if not m[4]), 0)
    mon.set(mon_names[min(settings.get("monitor", default_mon), len(mons) - 1)])
    ttk.Combobox(srow, textvariable=mon, values=mon_names, state="readonly", width=40, font=F(12)).pack(
        side="left", padx=S(10))
    arow = tk.Frame(g1, bg=C["card"])
    arow.pack(fill="x", pady=S(6))
    lab(arow, "Aiming", 12, "bold", width=18, anchor="w").pack(side="left")
    aim = tk.StringVar(value=settings.get("aim") if settings.get("aim") in
                       ("straight", "mat", "sides", "corners") else "straight")
    segmented(arow, aim, (("straight", "Straight down"), ("mat", "On a cutting mat"),
                          ("sides", "Tilted: 5 sides"), ("corners", "Tilted: 4 corners"))).pack(side="left")
    geo = tk.Frame(g1, bg=C["card"])
    geo.pack(fill="x", pady=(S(6), 0))
    straight_f = tk.Frame(geo, bg=C["card"])
    wrow = tk.Frame(straight_f, bg=C["card"])
    wrow.pack(fill="x", pady=S(3))
    lab(wrow, "Picture width", 12, "bold", width=18, anchor="w").pack(side="left")
    # every length of this page: a text variable and its exact mm (lengths.Field), in the units of the app
    proj_boxes, proj_words = {}, []

    def proj_field(master, key, n, width=7, size=12):
        """One entry for the n-th length of the kind `key` (PROJECTOR)."""
        box, v = lengths.Field(signed=key == "corners_mm"), tk.StringVar()
        v.set(box.put(projector_mm(settings, key)[n], unit.get()))
        proj_boxes.setdefault(key, []).append((v, box))
        e_ = ttk.Entry(master, textvariable=v, width=width, font=F(size), justify="right")
        e_.pack(side="left")
        return e_

    def proj_text(master, size, text, **kw):
        """Words that name the units: text(unit)."""
        l_ = lab(master, text(unit.get()), size, colour=C["sub"], **kw)
        proj_words.append((l_, text))
        return l_

    def proj_units(old, new):
        for v, box in (f_ for fs_ in proj_boxes.values() for f_ in fs_):
            try:
                v.set(box.turn(v.get(), old, new))
            except ValueError:
                pass
        for l_, text in proj_words:
            l_.configure(text=text(new))
    unit_told.append(proj_units)

    def proj_read(key, what):
        """The lengths of one kind in mm (None: empty)."""
        try:
            return [box.read(v.get(), unit.get()) for v, box in proj_boxes[key]]
        except ValueError as ex:
            raise ValueError("%s: %s." % (what, ex))
    proj_field(wrow, "span_mm", 0, 8, 13)
    proj_text(wrow, 11, lambda u: "in across the light on the floor (40 to 50 is typical)" if u == "in" else
              "cm across the light on the floor (100 to 130 is typical)").pack(side="left", padx=S(10))
    sides_f = tk.Frame(geo, bg=C["card"])
    proj_text(sides_f, 11, lambda u: "Tape lengths between the calibration sheet's numbered corner brackets, in %s." % (
        "inches (fractions are fine: 48 3/8)" if u == "in" else "centimetres")).pack(anchor="w", pady=(0, S(4)))
    srow2 = tk.Frame(sides_f, bg=C["card"])
    srow2.pack(fill="x")
    for n_, label_ in enumerate(("s12", "s23", "s34", "s41", "d13")):
        lab(srow2, label_, 11, colour=C["sub"]).pack(side="left", padx=(0 if n_ == 0 else S(10), S(3)))
        proj_field(srow2, "sides_mm", n_)
    corners_f = tk.Frame(geo, bg=C["card"])
    proj_text(corners_f, 11, lambda u: "Four fabric corners in %s from a fixed origin, in order 1 top-left, 2 top-right, "
              "3 bottom-right, 4 bottom-left." % ("inches" if u == "in" else "centimetres"), wraplength=S(760),
              justify="left").pack(anchor="w", pady=(0, S(4)))
    crow = tk.Frame(corners_f, bg=C["card"])
    crow.pack(fill="x")
    for i_ in range(4):
        lab(crow, "%d" % (i_ + 1), 11, colour=C["sub"]).pack(side="left", padx=(0 if i_ == 0 else S(12), S(3)))
        proj_field(crow, "corners_mm", 2 * i_)
        lab(crow, ",", 11, colour=C["sub"]).pack(side="left")
        proj_field(crow, "corners_mm", 2 * i_ + 1)

    # optional independent calibration check (the 4 corners / 5 tape lengths fit exactly,
    # so their residual cannot reveal a bad measurement): where the sheet's centre lands
    check_f = tk.Frame(geo, bg=C["card"])
    proj_text(check_f, 11, lambda u: "Independent check (recommended): where the calibration sheet's centre lands, "
              "in %s from the same origin. Leave blank to skip." % ("inches" if u == "in" else "centimetres"),
              wraplength=S(760), justify="left").pack(anchor="w", pady=(0, S(4)))
    check_row = tk.Frame(check_f, bg=C["card"])
    check_row.pack(fill="x")
    lab(check_row, "centre x, y", 11, colour=C["sub"]).pack(side="left", padx=(0, S(3)))
    for n_ in (0, 1):
        proj_field(check_row, "check_mm", n_)
        lab(check_row, "," if n_ == 0 else "", 11, colour=C["sub"]).pack(side="left")

    # on a cutting mat (IMPROVEMENTS.md 13.2): a grid projected through four corners that
    # are nudged until it lies on the mat's printed lines; no tape, no typing
    mat_f = tk.Frame(geo, bg=C["card"])
    mrow = tk.Frame(mat_f, bg=C["card"])
    mrow.pack(fill="x", pady=S(3))
    lab(mrow, "Mat rectangle", 12, "bold", width=18, anchor="w").pack(side="left")
    mat_size = tk.StringVar(value=str(settings.get("mat", "24x18in")))
    ttk.Entry(mrow, textvariable=mat_size, width=10, font=F(13)).pack(side="left")
    lab(mrow, "a rectangle of the mat's printed grid: 24x18in, 60x45cm", 11,
        colour=C["sub"]).pack(side="left", padx=S(10))
    mrow2 = tk.Frame(mat_f, bg=C["card"])
    mrow2.pack(fill="x", pady=(S(4), 0))
    ttk.Button(mrow2, text="Calibrate on the mat", command=lambda: do_matcal()).pack(side="left")
    mat_note = lab(mrow2, "", 11, colour=C["sub"], wraplength=S(560), justify="left")
    mat_note.pack(side="left", padx=S(12))

    def mat_calib_path(w, h):
        return os.path.join(data_dir(), "projector", "mat_%dx%d.json" % (w, h))

    def paint_mat_note(*_):
        try:
            _, w, h = screen_params()
        except Exception:
            return
        have = os.path.exists(mat_calib_path(w, h))
        mat_note.configure(text=("Calibrated for this screen (%d x %d). Calibrate again whenever the projector "
                                 "or the mat has moved." % (w, h)) if have else
                           "Lay the mat under the light, press the button, and lay the projected grid on the mat's "
                           "lines: Tab picks a corner, the arrow keys move it (Shift: 10x), Enter saves.")

    def paint_aim(*_):
        for f_ in (straight_f, mat_f, sides_f, corners_f, check_f):
            f_.pack_forget()
        {"straight": straight_f, "mat": mat_f, "sides": sides_f, "corners": corners_f}[aim.get()].pack(
            fill="x", pady=(S(2), 0))
        if aim.get() in ("sides", "corners"):
            check_f.pack(fill="x", pady=(S(8), 0))
        if aim.get() == "mat":
            paint_mat_note()

    aim.trace_add("write", paint_aim)
    paint_aim()
    calib_row = tk.Frame(g1, bg=C["card"])
    calib_row.pack(fill="x", pady=(S(10), S(2)))
    ttk.Button(calib_row, text="Show calibration sheet", style="Accent.TButton",
               command=lambda: do_calibrate()).pack(side="left")
    lab(calib_row, "Shows numbered corner brackets for the tape measurements, and a scale check.",
        11, colour=C["sub"]).pack(side="left", padx=S(12))

    o2, c2 = card(scp.inner)
    o2.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(c2, "2   Room light", 16, "bold", display=True).pack(anchor="w", pady=(0, S(10)))
    pstyle = tk.StringVar(value=settings.get("pstyle", "bright"))
    lrow = tk.Frame(c2, bg=C["card"])
    lrow.pack(fill="x")
    LIGHTS = [("bright", "Lights on", "Thick yellow lines on black: easiest to see.", "#000000", "#ffeb00"),
              ("worklight", "Dim room", "Yellow lines on a soft grey glow, so you see the fabric.", "#464646", "#ffeb00"),
              ("classic", "Dark room", "White pattern pieces on black (the original look).", "#000000", "#ffffff")]
    lcards = {}

    def paint_light():
        for v, (f, ws) in lcards.items():
            on = pstyle.get() == v
            bgc = C["accent_soft"] if on else C["card"]
            f.configure(highlightbackground=C["accent"] if on else C["border"], highlightthickness=2 if on else 1,
                        bg=bgc)
            for w_ in ws:
                if not isinstance(w_, tk.Canvas):
                    w_.configure(bg=bgc)

    for i, (v, t, d, cbg, cfg) in enumerate(LIGHTS):
        f = tk.Frame(lrow, bg=C["card"], highlightthickness=1, highlightbackground=C["border"], cursor="hand2")
        f.grid(row=0, column=i, sticky="nsew", padx=(0, S(12)))
        lrow.columnconfigure(i, weight=1, uniform="l")
        cv = tk.Canvas(f, width=S(150), height=S(64), bg=cbg, highlightthickness=0)
        cv.pack(padx=S(12), pady=(S(12), S(6)))
        cv.create_polygon(S(30), S(10), S(85), S(14), S(120), S(10), S(124), S(54), S(26), S(54),
                          fill="#ffffff" if v == "classic" else "", outline=cfg, width=S(2))
        ws = [cv, lab(f, t, 13, "bold", display=True), lab(f, d, 11, colour=C["sub"], wraplength=S(200),
                                                          justify="left")]
        ws[1].pack(anchor="w", padx=S(12))
        ws[2].pack(anchor="w", padx=S(12), pady=(0, S(12)))
        lcards[v] = (f, ws)
        for w_ in [f] + ws:
            w_.bind("<Button-1>", lambda e, v=v: (pstyle.set(v), paint_light()))
        keyed(f, lambda v=v: (pstyle.set(v), paint_light()), C["text"])
    paint_light()

    o3, c3 = card(scp.inner)
    o3.pack(fill="x", pady=(0, S(16)), padx=(0, S(12)))
    lab(c3, "3   Project", 16, "bold", display=True).pack(anchor="w", pady=(0, S(10)))
    g3 = tk.Frame(c3, bg=C["card"])
    g3.pack(fill="x")
    lab(g3, "Garment", 12, "bold").pack(side="left")
    pg = tk.StringVar(value=GLABEL.get(settings.get("pgarment", "skirt"), GLABEL["skirt"]))
    ttk.Combobox(g3, textvariable=pg, values=list(GLABEL.values()), state="readonly",
                 width=26, font=F(12)).pack(side="left", padx=S(14))
    steps = tk.Frame(c3, bg=C["card"])
    steps.pack(fill="x", pady=(S(16), 0))
    plog = lab(c3, "", 11, colour=C["accent"], wraplength=S(760), justify="left")
    plog.pack(anchor="w", pady=(S(12), 0))
    phone = {"on": tk.BooleanVar(value=False), "remote": None, "viewer": None, "at": None}      # a phone as the remote control (remote.py)
    rf = tk.Frame(c3, bg=C["card"])
    rf.pack(fill="x", pady=(S(12), 0))
    ttk.Checkbutton(rf, text="Phone as remote control", variable=phone["on"], command=lambda: do_phone()).pack(anchor="w")
    phone_line = lab(rf, "", 13, wraplength=S(760), justify="left")

    def do_phone():
        """Start or stop the remote control. It is never on by itself, and ends with the app."""
        import remote
        if phone["remote"] is not None:
            phone["remote"].close()
            phone["remote"] = None
        phone_line.pack_forget()
        if not phone["on"].get():
            return
        try:
            phone["remote"] = remote.Remote(phone["at"])
        except remote.RemoteError as ex:
            phone["on"].set(False)
            phone_line.configure(text="No remote control: %s." % ex)
            phone_line.pack(anchor="w", pady=(S(4), 0))
            return
        phone_line.pack(anchor="w", pady=(S(4), 0))
        listen_phone(phone["remote"])

    def listen_phone(r_):
        if phone["remote"] is not r_ or not root.winfo_exists():
            return
        v_ = phone["viewer"]
        try:
            r_.tick(v_ if v_ is not None and v_.win.winfo_exists() else None)
        except Exception as ex:                                       # noqa: BLE001 - one button's trouble must not end the remote
            log_exception("the phone's button", ex)
        if phone_line.cget("text") != r_.line():
            phone_line.configure(text=r_.line())
        root.after(60, listen_phone, r_)

    def shown(words, more=""):
        """What the projector shows now, on the page and on the phone."""
        plog.configure(text=words + more)
        if phone["remote"] is not None:
            phone["remote"].told(words.split(". Space =")[0].split(". Right/Space =")[0])

    def screen_params():
        i = mon_names.index(mon.get())
        settings["monitor"] = i
        save_settings(settings)
        x, y, w, h, _ = mons[i]
        return i, w, h

    paint_mat_note()
    mon.trace_add("write", paint_mat_note)

    def with_check(geom):
        """Append --check when the optional independent centre was measured."""
        x, y = proj_read("check_mm", "The independent centre check")
        if x is None and y is None:
            return geom
        if x is None or y is None:
            raise ValueError("The independent centre check needs both x and y, or leave both blank.")
        return geom + ["--check", "%.1f,%.1f" % (x, y)]

    def geom_args(w=None, h=None):
        if aim.get() == "mat":
            p_ = mat_calib_path(w, h)
            if not os.path.exists(p_):
                raise ValueError("Calibrate on the mat first ('Calibrate on the mat' under Aiming), for this "
                                 "screen (%d x %d)." % (w, h))
            return ["--calib", p_]
        if aim.get() == "straight":
            sp = proj_read("span_mm", "Picture width")[0]
            if not sp:
                raise ValueError("Type how wide the picture is on the floor.")
            return ["--span", "%.1f" % sp]
        if aim.get() == "sides":
            vals = proj_read("sides_mm", "The tape lengths")
            if not all(vals):
                raise ValueError("Tilted projector: enter all 5 tape lengths (s12 s23 s34 s41 d13).")
            return with_check(["--sides", " ".join("%.1f" % v for v in vals)])
        c_ = proj_read("corners_mm", "The corners")
        if None in c_:
            raise ValueError("Each of the 4 corners needs two numbers.")
        return with_check(["--corners", " ".join("%.1f,%.1f" % p for p in zip(c_[::2], c_[1::2]))])

    def proj_params():
        i, w, h = screen_params()
        geom = geom_args(w, h)
        settings.update(pstyle=pstyle.get(), pgarment=garment_of(pg.get()),
                        aim=aim.get(), mat=mat_size.get().strip())
        for key_ in proj_boxes:
            try:
                settings[key_] = proj_read(key_, "")
            except ValueError:
                pass                                          # (of a way of aiming that is not in use)
        save_settings(settings)
        return i, geom, w, h

    def quad_of(geom, w, h):
        """The light on the floor (keystone's quad) from the aiming arguments."""
        import types
        import keystone
        ns = types.SimpleNamespace(span=None, corners=None, sides=None, calib=None, check=None, w=w, h=h)
        for i in range(0, len(geom) - 1, 2):
            setattr(ns, geom[i].lstrip("-"), geom[i + 1])
        with contextlib.redirect_stdout(io.StringIO()):
            quad = keystone._fabric_quad(ns)
        H, _ = keystone.solve_homography(keystone.display_corners(w, h), quad)
        rep = keystone.calibration_report(ns, H)
        worst = max([rep.get("d24_error_mm", 0.0), rep.get("center_error_mm", 0.0)])
        if worst > 2.0:
            plog.configure(text="WARNING: the independent calibration check is %.1f mm off. "
                                "Re-measure before cutting." % worst, fg="#d93025")
        return quad

    def do_matcal():
        import keystone
        try:
            i, w, h = screen_params()
            mat = keystone.parse_mat(mat_size.get())
        except (ValueError, SystemExit) as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        p_ = mat_calib_path(w, h)
        os.makedirs(os.path.dirname(p_), exist_ok=True)
        settings["mat"] = mat_size.get().strip()
        save_settings(settings)

        def done(q):
            paint_mat_note()
            plog.configure(text="Mat calibration saved: the gauge and the pieces now use it." if q is not None
                           else "Mat calibration left without saving.")
        keystone.MatCal(mons[i][:4], (w, h), mat, p_, parent=root, on_done=done,
                        metric=mat_size.get().strip().lower().endswith(("cm", "mm")),
                        status=lambda t: plog.configure(text=t))

    def trusted(key):
        """How far a garment's pattern is tested, for the projector's line; "" when that cannot be said."""
        import trust
        try:
            return trust.now(load_person(person.get()), key)
        except Exception as ex:                                   # noqa: BLE001 - a line of words must not stop the projector
            log_exception("how far %s is tested" % key, ex)
            return ""

    def show_live(make_items, what, note=""):
        """The live projector view (keystone.LiveModel): the pieces warped as they are shown,
        moved, turned and mirrored with the keys; nothing to rebuild after recalibrating. note: said after every line."""
        try:
            i, geom, w, h = proj_params()
            quad = quad_of(geom, w, h)
        except (ValueError, SystemExit) as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        res = {}

        def job():
            res["items"] = make_items()
            return bool(res["items"])

        def done(ok):
            import keystone
            if not ok:
                plog.configure(text="Nothing to show for %s." % what)
                return
            try:
                model = keystone.LiveModel(res["items"], quad, w, h, unit=unit.get())
            except (ValueError, SystemExit) as ex:
                messagebox.showerror(APP_NAME, str(ex))
                return
            phone["viewer"] = keystone.Viewer(None, mons[i][:4], parent=root, style=pstyle.get(), grab=True, live=model, on_close=lambda: phone.update(viewer=None),
                                              status=lambda t: shown(t, "  (screen %d)" % (i + 1) + ("  " + note if note else "")))
        plog.configure(text="Preparing %s..." % what)
        work(job, done)

    def showp(path, i):
        """The shared projector viewer (keystone.Viewer): B blanks, L switches the room light."""
        import keystone
        files = viewer_files(path)
        if not files:
            messagebox.showerror(APP_NAME, "No pictures to show in %s." % path)
            return
        phone["viewer"] = keystone.Viewer(files, mons[i][:4], parent=root, style=pstyle.get(), grab=True, on_close=lambda: phone.update(viewer=None),
                                          status=lambda t: shown(t, "  (screen %d)" % (i + 1)))

    def do_calibrate():
        try:
            i, w, h = screen_params()
        except ValueError as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        p = os.path.join(data_dir(), "projector", "calib_%dx%d.png" % (w, h))
        os.makedirs(os.path.dirname(p), exist_ok=True)

        def job():
            import keystone as ks
            ks.main(["calibrate", str(w), str(h), "--out", p])
            return True
        plog.configure(text="Preparing the calibration sheet...")
        work(job, lambda ok: ok and showp(p, i))

    def do_gauge():
        try:
            i, geom, w, h = proj_params()
        except ValueError as ex:
            messagebox.showerror(APP_NAME, str(ex))
            return
        p = os.path.join(data_dir(), "projector", "gauge_%dx%d_%s.png" % (w, h, geom_tag(geom)))
        os.makedirs(os.path.dirname(p), exist_ok=True)

        def job():
            import keystone as ks
            ks.main(["gauge"] + geom + ["--w", str(w), "--h", str(h), "--out", p])
            return True
        plog.configure(text="Preparing the gauge...")
        work(job, lambda ok: ok and showp(p, i))

    def do_frames():
        """The pattern pieces, live (pieces/*.png, made first if missing or older than
        the measurements / design / shrink / stripe settings now chosen)."""
        who = person.get()
        key = garment_of(pg.get())
        if key is None:
            return
        if not ready([key]):
            return
        opts = option_values()
        if opts is None:
            return
        import design
        kdir = os.path.join(out_dir(who), *design.folder(load_person(who), key).split("/"))
        pieces = os.path.join(kdir, "pieces")

        def items():
            import wardrobe
            try:
                sh = wardrobe.parse_shrink(opts["shrink"])
                rep = wardrobe.parse_repeat(opts["repeat"])
            except ValueError:
                return []
            want = wardrobe.expected_build_info(key, load_person(who), name=who, shrink=sh,
                                                stripes=rep, uneven=opts["uneven"])
            fresh = wardrobe.current_build(kdir, want)
            if fresh is None:
                if not build_pieces([key], who, nap=opts["nap"], width=opts["width"],
                                    repeat=opts["repeat"], uneven=opts["uneven"],
                                    shrink=opts["shrink"]):
                    return []
                if wardrobe.current_build(kdir, want) is None:
                    return []
            import keystone
            return keystone.live_items([pieces])
        show_live(items, "the pieces of the %s" % GLABEL[key], trusted(key))

    def do_layout():
        """The cutting layout of every fabric, live: stepped along the fabric with overlap,
        each step showing where the last one ended (IMPROVEMENTS.md 13.4)."""
        who = person.get()
        key = garment_of(pg.get())
        if key is None:
            return
        opts = option_values()
        if opts is None or not ready([key]):
            return
        show_live(lambda: layout_items(key, who, opts), "the cutting layout of the %s" % GLABEL[key], trusted(key))

    def layout_items(key, who, opts):
        """LiveModel items: the cutting layout of each fabric of the garment, with the
        fabric options of the Make page (width, nap, stripes)."""
        import keystone
        import wardrobe
        raw, m = wardrobe.load_measurements(person_path(who))
        G = wardrobe.build_garment(key, raw, m, name=who)
        if wardrobe.parse_shrink(opts.get("shrink")):
            wardrobe.add_shrinkage(G, *wardrobe.parse_shrink(opts["shrink"]))
        width_mm = wardrobe.parse_width(opts["width"]) if opts["width"] else None
        lays = wardrobe.garment_layouts(G, nap=opts["nap"], width=width_mm,
                                        stripes=wardrobe.parse_repeat(opts["repeat"]), uneven=opts["uneven"])
        return [keystone.layout_item(L, label="%s: cutting layout, %s, %.0f mm long" % (
            GLABEL[key], L["desc"], L["total"])) for L in lays]

    def pdf_dialog(path, on_ok, on_join=None, kept=None):
        """A bought PDF pattern (pdfpattern.py, IMPROVEMENTS.md 25): which of its layers (sizes)
        and pages to show; on_ok(show, pages) with show None when the file has no layers. on_join(show): the same for a
        print-at-home file whose pages are to be joined (pdfjoin.py). kept: how it was set up the last time (library.py).
        Returns the window (tests set .vars / .pages and call .ok())."""
        import pdfpattern
        try:
            found = pdfpattern.layers(path)
            sizes = pdfpattern.page_sizes(path)
            n = len(sizes)
        except Exception as ex:
            messagebox.showerror(APP_NAME, "Cannot read %s:\n%s" % (os.path.basename(path), ex))
            return None
        dw = tk.Toplevel(root)
        dw.title("Show a PDF pattern")
        dw.configure(bg=C["bg"])
        dw.transient(root)
        lab(dw, os.path.basename(path), 13, "bold").pack(anchor="w", padx=S(16), pady=(S(14), S(2)))
        home = [q for q in sizes if q[0] * q[1] < 330 * 450]                        # Letter, A4, A3: pages to tape together
        lab(dw, ("%d pages of paper size: a print-at-home file. 'Join the pages' puts them together into one sheet; 'Show it' shows them "
                 "one by one." if len(home) > 1 else "%d page%s. A pattern's projector or A0 (copy shop) file is the one to use here.")
            % ((n,) if len(home) > 1 else (n, "" if n == 1 else "s")), 10, colour=C["sub"], wraplength=S(460), justify="left").pack(anchor="w", padx=S(16))
        dw.vars = {}
        if found:
            lab(dw, "Layers to show (a size is usually one layer):", 11).pack(anchor="w", padx=S(16), pady=(S(10), 0))
            box = tk.Frame(dw, bg=C["bg"])
            box.pack(fill="x", padx=S(28))
            for name, on in found:
                dw.vars[name] = tk.BooleanVar(value=on if (kept or {}).get("show") is None else name in kept["show"])
                ttk.Checkbutton(box, text=name, variable=dw.vars[name]).pack(anchor="w")
        else:
            lab(dw, "This file has no layers: it is shown as it is.", 11).pack(anchor="w", padx=S(16), pady=(S(10), 0))
        pr = tk.Frame(dw, bg=C["bg"])
        pr.pack(fill="x", padx=S(16), pady=S(10))
        lab(pr, "Pages", 11).pack(side="left")
        dw.pages = tk.StringVar(value=(kept or {}).get("pages") or "all")
        ttk.Entry(pr, textvariable=dw.pages, width=14, font=F(11)).pack(side="left", padx=S(8))
        lab(pr, "all, or e.g. 1-3, 5", 10, colour=C["sub"]).pack(side="left")

        def ok():
            show = [k for k, v in dw.vars.items() if v.get()] if found else None
            pages = pdfpattern.parse_pages(dw.pages.get(), n)
            if not pages:
                messagebox.showerror(APP_NAME, "No such page: the file has %d." % n, parent=dw)
                return
            dw.destroy()
            on_ok(show, pages)
        dw.ok = ok
        br = tk.Frame(dw, bg=C["bg"])
        br.pack(fill="x", padx=S(16), pady=(0, S(14)))
        joins = on_join is not None and len(home) > 1
        ttk.Button(br, text="Show it", style="TButton" if joins else "Accent.TButton", command=ok).pack(side="right")
        ttk.Button(br, text="Cancel", command=dw.destroy).pack(side="right", padx=S(8))

        def join():
            show = [k for k, v in dw.vars.items() if v.get()] if found else None
            dw.destroy()
            return on_join(show)
        dw.join = join if joins else None
        if joins:
            ttk.Button(br, text="Join the pages...", style="Accent.TButton", command=join).pack(side="left")
        return dw

    def person_now():
        """(name, measurements) of whoever is open, for a pattern that is drafted from measurements; None when there are none."""
        try:
            m = fitmod_shape.numeric(load_person(person.get()))
        except (OSError, ValueError):
            return None
        return (person.get(), m) if m else None

    def note_pattern(path, setup):
        """A pattern file that was shown goes into the library's list with its setup (library.py); the file stays where it is."""
        import library
        try:
            L = library.Library(data_dir())
            L.change(L.add(path)[0]["id"], setup=setup, used=True)
        except (OSError, ValueError) as ex:                       # (the pattern is shown all the same)
            log_exception("the pattern library", ex)

    def open_library():
        """The patterns from elsewhere, each as it was set up (library_window.py). -> the window"""
        import webbrowser

        import library
        import library_window

        def board(path, kept):
            win = open_design()
            return win.window.panel.free_import(path, kept) if win is not None else None
        return library_window.LibraryWindow(
            root, library.Library(data_dir()), dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit=unit.get(),
            show=lambda path, setup, title: show_live(lambda: library.items(path, setup, person_now()), title), setup=do_pdf, board=board, open_file=open_path,
            open_web=webbrowser.open)

    def do_pdf(path=None, kept=None, done=None):
        """Show a pattern file live, like the pieces: a PDF page by page (keystone.live_items), the pieces of an
        SVG or DXF one by one (pattern_io.py, with the window that asks how big it is and which layers).
        kept: how it was set up the last time; done(setup): how it is now (without: the library's list keeps it)."""
        done = done or (lambda setup: note_pattern(path, setup))
        if path is None:
            from tkinter import filedialog
            path = filedialog.askopenfilename(
                parent=root, title="A pattern file", filetypes=[("Patterns", "*.pdf *.svg *.dxf *.sm2d *.val"), ("PDF pattern", "*.pdf"),
                                                                ("Pattern pieces", "*.svg *.dxf"), ("Seamly2D, Valentina", "*.sm2d *.val")],
                initialdir=settings.get("pdf_dir") or os.path.expanduser("~"))
            if not path:
                return None
            settings["pdf_dir"] = os.path.dirname(path)
            save_settings(settings)
        if not path.lower().endswith(".pdf"):
            import import_window

            def show_pieces(R, docs, _extra):
                import pattern_io
                names = {d["name"] for d in docs}
                done(iw.done)
                show_live(lambda: pattern_io.items(R, only=names), os.path.basename(path))
            iw = import_window.ImportWindow(root, path, show_pieces, dict(
                C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), verb="Show", unit=unit.get(), person=person_now(), kept=kept)
            return iw

        def go(show, pages):
            import keystone
            import library
            import pdfpattern
            done(library.pdf_setup(show, pages, len(pdfpattern.page_sizes(path))))
            show_live(lambda: keystone.live_items([path], show=show, pages=",".join(str(p + 1) for p in pages)),
                      "the PDF %s" % os.path.basename(path))

        def join(show):
            import join_window
            import library
            import pdfjoin

            def show_joined(P):
                done(library.join_setup(P, show))
                show_live(lambda: pdfjoin.items(P, show), "the PDF %s" % os.path.basename(path))

            def save(P):
                from tkinter import filedialog
                out = filedialog.asksaveasfilename(
                    parent=root, title="Save the joined sheet", defaultextension=".pdf", filetypes=[("PDF", "*.pdf")], initialdir=os.path.dirname(path),
                    initialfile=os.path.splitext(os.path.basename(path))[0] + " joined.pdf")
                if not out:
                    return
                if os.path.abspath(out) == os.path.abspath(path):
                    messagebox.showerror(APP_NAME, "Choose another name: the pattern you joined stays as it is.")
                    return
                try:
                    pdfjoin.write_pdf(P, out)
                except Exception as ex:                                            # noqa: BLE001 - a full disk, a file open in a reader
                    messagebox.showerror(APP_NAME, "The sheet could not be saved:\n%s" % ex)
                    return
                done(library.join_setup(P, show))
                plog.configure(text="Saved %s: one page of %.0f x %.0f mm, to project or for a copy shop." % (os.path.basename(out), *P.size()))
            return join_window.JoinWindow(root, path, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), unit=unit.get(), show=show, kept=(kept or {}).get("plan"), actions=[
                ("Show it", show_joined, True), ("Save as one PDF...", save, False)])
        return pdf_dialog(path, go, join, kept)

    for txt, how, cmd in (
            ("Show the yardstick gauge", "Lay a yardstick on the projected bottom ruler and raise or lower the "
             "projector until 36 inches matches. Check the side ruler too.", do_gauge),
            ("Show the pattern pieces", "Trace each piece with chalk. A big piece comes in parts: Space shows "
             "the next part; slide the fabric as the light says, until your chalk sits on the dashed line. "
             "Arrows move the pattern, R turns it, M mirrors it (the other piece of a pair cut from one "
             "layer), C puts it back, +/- line weight. G lays a square to measure over it, and four marks: stick tape "
             "under those, and you see later whether the projector has moved.", do_frames),
            ("Show the cutting layout", "Every piece where it goes on the folded fabric, step by step along "
             "it (Space), so you can chalk the whole layout and cut.", do_layout),
            ("Show a pattern file...", "A pattern from elsewhere, at true size. A PDF: its projector (A0) file, or a print-at-home file "
             "whose pages are joined here; choose the sizes (layers) to show. An SVG, DXF or Seamly pattern: its pieces one by one. The same keys as the pieces.", do_pdf),
            ("My pattern library...", "The pattern files you have shown, each with the sizes, pages and scale you chose: pick one and it is on the fabric again. "
             "Note who made it, where it is from and what its licence allows.", open_library)):
        r = tk.Frame(steps, bg=C["card"])
        r.pack(fill="x", pady=S(6))
        ttk.Button(r, text=txt, style="Accent.TButton", command=cmd, width=24).pack(side="left", anchor="n")
        lab(r, how, 11, colour=C["sub"], wraplength=S(500), justify="left").pack(side="left", padx=S(16))

    # ================================================================ page: help
    ph = make_page("help", "Help", "How the whole thing works, start to finish.")
    sch = Scroll(ph, C["bg"])
    sch.pack(fill="both", expand=True, padx=(S(32), S(12)))
    HELP = [
        ("1   Measure", "Choose a person on the left, or press '+ New person'. Fill in the measurements "
         "(the pictures show where each one goes), or choose a garment under 'Show only what I need for' and fill in "
         "just those. The form checks ranges and ratios as you type and puts "
         "a red note under a number that cannot make a pattern; amber notes are worth a second look but "
         "do not block Save. A number that is only an estimate, or still the sample's, says so until you click the note or type "
         "your own. The button beside the person renames, copies or removes them, and saves them to a file for "
         "another computer."),
        ("2   Fit and corrections", "Sew a calico muslin, pin out the folds, and read it with the booklet. "
         "Record what you changed on 'Fit and corrections': a fit style (slim, regular or relaxed) for "
         "all garments or one garment, and corrections such as more chest room or a longer sleeve. Or press 'I sewed "
         "this...' on a garment's card: click the pictures of what you see on it (it pulls here, it gapes there), and the app proposes the "
         "correction and how much. You "
         "can also copy the fit of a favourite garment you own: lay it flat, measure it, and compare."),
        ("3   Make the patterns", "On 'Make patterns', tab to a garment card and press Space (or click "
         "it), then press 'Make my patterns'. Each garment gets a print PDF and sewing instructions with "
         "pictures, which open in your web browser. The Output card chooses Letter/A4/A0/roll paper, "
         "printer margins, blank pages, fabric width, nap layout and SVG/DXF export (with an AAMA / "
         "ASTM pattern DXF for pattern CAD and 3D garment programs). 'Preview fit + "
         "fabric' shows finished measurements and yardage before anything is written. 'See in 3D' sews the "
         "chosen garments on a dress form with your measurements and "
         "opens them in your web browser, to turn round and to see where they are loose or stretched: with collars, hoods, cuffs, "
         "waistbands, pockets, buttons and zips on them; 'Inside' shows facings and linings. It is a "
         "preview: a sewn muslin still decides. In 'Design a garment', the Pose button under the body lets it raise its arms, reach, sit, "
         "bend its knees or walk, and says what the garment does. "
         "Long builds show "
         "one garment at a time and a Cancel button. Say what your machine can do beside the fabric "
         "fields (overlocker, coverstitch, one-step or four-step buttonholes) and the steps name one "
         "method instead of 'zigzag or a serger'."),
        ("Wear it first: outfits", "The 'Outfit' page shows your body from your measurements; what you have not measured is worked out from the "
         "rest, and named. Drag garments from the left onto it, or click them: a coat goes over the shirt by itself, and jeans take the place of a skirt. "
         "Double-click a garment for its details; drag it off the body to take it off. Give the outfit a name to keep it. 'Make all the patterns' makes "
         "them all, with one shopping list to print. To see it in your own fabric, test the fabric with 'How it hangs...' on the Make page "
         "(a kitchen scale and a ruler are enough), save it, and choose it under the garment's name."),
        ("Design your own version", "'Design a garment...' on the Make page opens the pattern "
         "pieces of the selected garment on a drawing board and, beside them, the garment sewn on your body. "
         "On the right, switch its details: "
         "collars, pockets and flaps, zip or buttons and how many, sleeve length, a lining, belt loops and more, "
         "depending on the garment. To change its shape, pull an edge, on the flat pieces or on the body: it lights up "
         "under the mouse, and all of it moves, a hem, a side seam, a neckline. What it is sewn to goes along, and a "
         "sleeve, collar, hood or waistband is re-drafted to fit. Pull a corner to swing both its edges; hold "
         "Ctrl to move only a part of an edge. Keep several versions of a design (New, Rename, "
         "Delete beside the garment); the one shown when you save is the one that is made, in its own "
         "folder. Drag pockets, buttons and zips from the strip above onto the garment, and off it to remove them; sleeves, "
         "collars and linings too (a flat piece comes off when it is dropped on the strip). 'Inside' shows what lies behind the cloth. "
         "Click a pocket or a button, then pull a corner for its size or the round knob to turn it. Drag the top or bottom "
         "button to respace a row; pockets you have not moved follow a reshaped outline. Under the "
         "garment, the finished chest, length and sleeve length follow every pull; type the number you want and press "
         "Enter to have exactly that. 'Compare...' shows one detail across its choices (each collar, each "
         "sleeve length), the pieces it changes drawn on top of each other. A red "
         "note tells you when something still does not match. Save, then "
         "make the patterns as usual: pieces, notions and sewing steps all follow the design."),
        ("4   Print", "Print page 1 first at 100% or 'Actual size' (never 'Fit'). A bank card must fit the "
         "card box exactly and the square must be 4 x 4 inches. Then print the rest."),
        ("5   Put the pages together (no scissors)", "Each page has a shaded strip on its right and bottom. "
         "Lay the next page ON TOP of that strip, its edge on the thick line: B1 over A1, A2 over A1's "
         "bottom, B2 over both. The small grey X marks across each join must run straight. Tape, then cut "
         "out the pieces on the heavy solid line. No label is printed across a join: every word is "
         "whole on one page."),
        ("Sew it, step by step", "Press 'Sew it, step by step' beside a finished pattern: one step at a time in large letters, with its picture. Space or Enter: done, next; the arrows "
         "look ahead and back; + and - change the size of the letters. It opens where you stopped, also tomorrow. Make the pattern again with another design, and the steps that say "
         "something else now are marked. 'My sewing...' on the left lists what you are sewing and how far it is, with notes, and keeps the fabric on your shelf: how much there is, "
         "its width, fibre, care, cost and a photo. What you cut for a project goes off the shelf. All of it stays on this computer."),
        ("Your phone as the remote control", "Tick 'Phone as remote control' at the bottom of the Projector page. It shows an address and a code of six digits: open "
         "the address in the phone's browser (the phone must be in the same Wi-Fi) and type the code. The phone then has the projector's keys as buttons: next, back, light off, move, turn, "
         "mirror, line weight. The first time Windows asks whether the app may be reached: allow it for private networks. It is off until you tick it and ends with the "
         "app; no pattern and no measurement goes to the phone, and nothing to the internet."),
        ("Projector (optional)", "Choose the projector screen. Say whether it points straight down, lights "
         "a cutting mat (then press 'Calibrate on the mat' and lay the projected grid on the mat's lines: "
         "Tab picks a corner, the arrow keys move it, Enter saves; no tape measure), or is tilted and "
         "measured with 5 tape lengths or 4 corners, plus an optional independent check of the "
          "calibration sheet's centre. Check the scale with the yardstick gauge, then show "
         "the pieces or the cutting layout. The viewer fills the chosen screen and takes the keyboard: "
         "Space shows the next part of a big piece (slide the fabric as it says, until your chalk sits on "
         "the dashed line), Backspace goes back, the arrows move the pattern 50 mm (2 in) on the floor (Shift: "
         "10 mm, 3/8 in), R turns it, M mirrors it for the second piece of a pair cut from one layer, C puts it "
         "back, +/- changes the line weight, L the room light, B blanks the light, Esc closes. G checks the scale without "
         "leaving the piece: it lays a square of 100 mm (4 in) over it to measure, and four marks that stay in one "
         "place on the floor. Stick a bit of tape under each mark when you start; when they are off the tape later, "
         "somebody has knocked the projector. The screens stay on for as long as something is projected. With the "
         "room lights on, choose 'Lights on': thick yellow lines on black stay visible where a white "
         "picture washes out. In a dim room choose 'Dim room' so you can still see the fabric and your hands."),
        ("Where are my files?", "Everything is in  %s.  The 'Open my files' button opens it. The app "
         "remembers the last page, units and paper size." % data_dir()),
    ]
    o, c = card(sch.inner)
    o.pack(fill="x", pady=(0, S(12)), padx=(0, S(12)))
    lab(c, "Start here", 15, "bold", display=True).pack(anchor="w")
    lab(c, "Your first garment, one thing after the other: a body, a design in 3D, the pattern, the scale check, the sewing and how it fitted.", 12, colour=C["sub"], wraplength=S(780),
        justify="left").pack(anchor="w", pady=(S(4), S(8)))
    ttk.Button(c, text="Your first garment...", style="Accent.TButton", command=lambda: open_start()).pack(anchor="w")
    for t, d in HELP:
        o, c = card(sch.inner)
        o.pack(fill="x", pady=(0, S(12)), padx=(0, S(12)))
        lab(c, t, 15, "bold", display=True).pack(anchor="w")
        lab(c, d, 12, colour=C["sub"], wraplength=S(780), justify="left").pack(anchor="w", pady=(S(4), 0))
    o, c = card(sch.inner)
    o.pack(fill="x", pady=(0, S(12)), padx=(0, S(12)))
    lab(c, "Patterns and tools elsewhere", 15, "bold", display=True).pack(anchor="w")
    lab(c, "Each opens in your web browser; this app downloads nothing by itself. Look at the licence of a pattern before you pass it on, and note "
        "it in 'My pattern library...' on the Projector page.", 12, colour=C["sub"], wraplength=S(780), justify="left").pack(anchor="w", pady=(S(4), S(4)))
    import library as library_
    for title_, url_, what_ in library_.ELSEWHERE:
        r_ = tk.Frame(c, bg=C["card"])
        r_.pack(fill="x", pady=(S(4), 0))
        ttk.Button(r_, text=title_, width=22, command=lambda u=url_: __import__("webbrowser").open(u)).pack(side="left", anchor="n")
        lab(r_, what_, 11, colour=C["sub"], wraplength=S(580), justify="left").pack(side="left", padx=S(12))
    o, c = card(sch.inner)
    o.pack(fill="x", pady=(0, S(12)), padx=(0, S(12)))
    lab(c, "A newer version, or a problem", 15, "bold", display=True).pack(anchor="w")
    lab(c, "The app asks GitHub for the number of the newest version, only when you press the button or tick the box. Nothing about you or your patterns goes with it, and nothing is "
        "downloaded: you get the page of the version in your web browser. A problem report is a file on your computer that you read first and hand over yourself.", 12, colour=C["sub"],
        wraplength=S(780), justify="left").pack(anchor="w", pady=(S(4), S(8)))
    r_ = tk.Frame(c, bg=C["card"])
    r_.pack(fill="x")
    ttk.Button(r_, text="Look for a newer version", command=lambda: look_for_update()).pack(side="left")
    ttk.Button(r_, text="Report a problem...", command=lambda: do_problem()).pack(side="left", padx=S(8))
    news = {"line": lab(c, "", 12, wraplength=S(780), justify="left"), "page": None, "got": [], "busy": False}
    news["line"].pack(anchor="w", pady=(S(6), 0))
    news["open"] = ttk.Button(c, text="Open its page", command=lambda: __import__("webbrowser").open(news["page"]))
    weekly = tk.BooleanVar(value=bool(settings.get("updates")))
    ttk.Checkbutton(c, text="Look once a week when the app starts", variable=weekly, command=lambda: (settings.update(updates=weekly.get()), save_settings(settings))).pack(anchor="w", pady=(S(6), 0))
    o, c = card(sch.inner)
    o.pack(fill="x", pady=(0, S(12)), padx=(0, S(12)))
    lab(c, "Licences", 15, "bold", display=True).pack(anchor="w")
    lab(c, "%s %s is made with Python, Tcl/Tk, numpy, matplotlib, Pillow, sv-ttk, pypdfium2 (PDFium), pypdf and "
        "moderngl. Each keeps its own licence; the button shows them all." % (APP_NAME, APP_VERSION), 12,
        colour=C["sub"], wraplength=S(780), justify="left").pack(anchor="w", pady=(S(4), S(8)))
    ttk.Button(c, text="Show the licences", command=lambda: show_licences()).pack(anchor="w")

    def look_for_update(quiet=False):
        """Is there a newer version (update.py)? quiet: at the start of the app; only a newer one is spoken of."""
        import update
        if news["busy"]:
            return
        news["busy"] = True
        if not quiet:
            news["line"].configure(text="Looking...")

        def ask():
            try:
                news["got"].append((update.latest(), None))
            except Exception as ex:                           # noqa: BLE001 - said in the window
                news["got"].append((None, ex))

        def heard():
            if not news["got"]:
                root.after(100, heard)
                return
            got, ex = news["got"].pop()
            news["busy"] = False
            if ex is None:
                settings["updates_at"] = time.time()
                save_settings(settings)
            is_new = got is not None and update.newer(got["version"])
            if not quiet or is_new:
                news["line"].configure(text="It could not be looked up: %s" % ex if ex else update.said(got))
            if is_new:
                news["page"] = got["page"]
                news["open"].pack(anchor="w", pady=(S(4), 0), after=news["line"])
                if quiet:
                    status.configure(text=update.said(got) + " See Help.")
            else:
                news["open"].pack_forget()
        threading.Thread(target=ask, daemon=True).start()
        root.after(100, heard)

    def do_problem():
        """A file about something that went wrong, read by the person before it is saved (problem.py). -> the window"""
        import problem
        import update
        who = person.get()
        builds = sorted(glob.glob(os.path.join(glob.escape(out_dir(who)), "**", "build.json"), recursive=True), key=os.path.getmtime)
        screen = "Screen %d x %d, scale %.2f" % (root.winfo_screenwidth(), root.winfo_screenheight(), kdpi)
        parts = problem.collect(data_dir(), person_path(who), os.path.dirname(builds[-1]) if builds else None, screen)
        return problem.ProblemWindow(root, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), parts, problem.people_in(data_dir()),
                                     lambda: filedialog.asksaveasfilename(parent=root, title="Save the problem report", defaultextension=".zip", initialfile="sewing pattern problem.zip",
                                                                          filetypes=[("Zip file", "*.zip")]), lambda: __import__("webbrowser").open(update.PROBLEMS))

    def open_start():
        """The first garment, one thing after the other (start_window.py). -> the window"""
        import design
        import projects
        import start_window
        if begun["win"] is not None and begun["win"].win.winfo_exists():
            begun["win"].win.lift()
            return begun["win"]
        first = settings.setdefault("first", {})
        first.setdefault("done", [])

        def mark(key, **more):
            first.update(more)
            if key not in first["done"]:
                first["done"].append(key)
            save_settings(settings)
        what = lambda: first.get("garment", "skirt")

        def folder():
            return os.path.join(out_dir(), *design.folder(load_person(person.get()), what()).split("/"))

        def look(key):
            first["garment"] = key
            if open_design(key) is not None:
                mark("look")

        def make():
            for k in cards:
                if chosen[k] != (k == what()):
                    toggle(k)
            show("make")
            do_make()

        def testpage():
            import paper
            pdfs = garment_pdfs(person.get(), what())
            if not pdfs:
                messagebox.showinfo(APP_NAME, "Make the pattern first: the test page is the first page of it.")
                return
            out = os.path.splitext(pdfs[0])[0] + "_testpage.pdf"
            try:
                paper.cover_page(pdfs[0], out)
            except Exception as ex:                           # noqa: BLE001 - said, and in the log
                log_exception("test page", ex)
                messagebox.showerror(APP_NAME, "Could not make the test page:\n%s" % ex)
                return
            open_path(out)

        def sew():
            if projects.sheet_of(folder()) is None:
                messagebox.showinfo(APP_NAME, "Make the pattern first.")
                return
            begin_sewing(person.get(), what(), folder())

        def done(key):
            if key in first["done"]:
                return True
            try:
                if key == "body":
                    return any(n not in ("Sample woman", "Sample man") for n in list_people())
                if key == "make":
                    return projects.sheet_of(folder()) is not None
                if key == "scale":
                    return bool(glob.glob(os.path.join(glob.escape(os.path.dirname(mat_calib_path(1, 1))), "mat_*.json")))
                if key == "sew":
                    return any(p["garment"] == what() and p["stage"] == "done" for p in projects.Shelf(data_dir()).projects())
                if key == "fit":
                    return bool((load_person(person.get()).get("sewn") or {}).get(what()))
            except Exception:                                 # noqa: BLE001 - asked every second: what cannot be read is not done
                pass
            return False
        steps = [
            ("body", "Somebody to sew for", "The sample is good for a look round. For something to wear, make a person: choose a standard size now and measure later.",
             [("Use the sample", lambda: mark("body")), ("New person...", do_new)]),
            ("look", "Choose something small", "A skirt has few pieces. The top muslin is a plain bodice in cheap cotton that shows how your measurements fit. Look at it in 3D and change what you like.",
             [("A skirt", lambda: look("skirt")), ("A top muslin", lambda: look("muslin_top"))]),
            ("make", "Make the pattern", "The pieces, a PDF to print and a booklet with every step. The first time you are asked whether to compare with a garment you own: worth five minutes.",
             [("Make the pattern", make)]),
            ("scale", "Check the scale", "Printer: print the test page at 100 % and measure its square. Projector: set it up on the Projector page and measure the gauge. Do not cut before it is right.",
             [("Open the test page", testpage), ("Set up the projector", lambda: show("project")), ("It measures right", lambda: mark("scale"))]),
            ("sew", "Cut and sew", "One step at a time in large letters. Close it when you like: it opens where you stopped.", [("Sew it, step by step", sew)]),
            ("fit", "Say how it fitted", "Click the pictures of what you see on it. The app proposes the correction, and your next pattern has it.", [("How it fitted...", lambda: open_sewn(what()))]),
        ]

        begun["win"] = start_window.StartWindow(root, dict(C=C, S=S, F=F, button="TButton", accent="Accent.TButton"), steps, done, on_close=lambda: save_settings(settings))
        w_ = begun["win"].win
        w_.transient(root)
        w_.update_idletasks()
        w_.geometry("+%d+%d" % (max(0, min(root.winfo_rootx() + root.winfo_width() - w_.winfo_reqwidth() // 3, root.winfo_screenwidth() - w_.winfo_reqwidth() - S(20))),
                                max(0, root.winfo_rooty() + S(20))))
        return begun["win"]
    begun = {"win": None}

    def show_licences():
        """THIRD_PARTY_LICENSES.txt: the copy inside the app (build_exe.bat / build_mac.sh put
        it there), or written now from the installed libraries when run from the source."""
        import provenance
        dest = os.path.join(data_dir(), provenance.LICENCE_FILE)
        try:
            src = os.path.join(HERE if FROZEN else os.path.join(HERE, ".."), provenance.LICENCE_FILE)
            if os.path.isfile(src):
                shutil.copyfile(src, dest)
            else:
                provenance.write(dest)
            open_path(dest)
        except Exception as ex:
            log_exception("licences", ex)
            messagebox.showerror(APP_NAME, "Cannot show the licences:\n%s" % ex)

    # ================================================================ wiring
    def on_person(*_, ask=True):
        new, old = person.get(), current["who"]
        if ask and old and new != old:
            person.set(old)                               # (until it is decided, the page is still theirs)
            if not may_leave():
                return
            person.set(new)
        fill_form()
        fill_fit()
        paint_versions()
        paint_sa()
        paint_machine()
        settings["person"] = person.get()
        save_settings(settings)
        if outfit["page"] is not None:
            outfit["page"].refresh()

    pick.bind("<<ComboboxSelected>>", on_person)

    def on_close():
        """The window's cross: designs and typed numbers that are not saved are asked about first."""
        for win in list(designs.values()):
            if win.winfo_exists():
                win.window.close()
                if win.winfo_exists():
                    return
        if may_leave():
            if outfit["page"] is not None:
                outfit["page"].close()
            phone["on"].set(False)
            do_phone()
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)

    def pump():
        try:
            while True:
                kind, val = q.get_nowait()
                if kind == "thumb":                      # a person's own design drawn for its card
                    k_, path_ = val
                    if k_ in thumb_labels and os.path.exists(path_):
                        thumb_labels[k_][0].configure(image=picture(path_))
                elif kind == "log":
                    say(val)
                elif kind == "progress":
                    i, total, label = val
                    prog.configure(mode="determinate", maximum=max(1, total), value=i)
                    status.configure(text=label)
                elif kind == "done":
                    busy["on"] = False
                    root.configure(cursor="")
                    ok, done = val
                    if done:
                        done(ok)
        except queue.Empty:
            pass
        root.after(100, pump)

    fill_form()
    fill_fit()
    paint_versions()
    paint_sa()
    paint_machine()
    if os.environ.get("SPM_SCREEN"):          # test hook: the windows as large as on another screen ("1024x768")
        wide_, high_ = (int(v) for v in os.environ["SPM_SCREEN"].split("x"))
        tk.Misc.winfo_screenwidth, tk.Misc.winfo_screenheight = lambda self: wide_, lambda self: high_
    w0, h0 = min(S(1240), root.winfo_screenwidth() - 40), min(S(860), root.winfo_screenheight() - 80)
    root.geometry("%dx%d+%d+%d" % (w0, h0, (root.winfo_screenwidth() - w0) // 2,
                                   max(0, (root.winfo_screenheight() - h0) // 2 - S(20))))
    root.minsize(S(1000), S(680))
    start = pick_start(settings, os.environ.get("SPM_PAGE"), os.environ.get("SPM_TAB"), tuple(pages))
    show(start)
    root.deiconify()
    if DATA_WARNINGS:
        messagebox.showwarning(APP_NAME, "\n\n".join(DATA_WARNINGS) +
                               "\n\nA copy of any unreadable file was kept beside the original.", parent=root)
    if os.environ.get("SPM_TOPMOST"):         # test hook: keep the window above everything
        root.attributes("-topmost", True)
    root.update_idletasks()
    dark_titlebar()
    root.after(100, pump)
    if not os.environ.get("SPM_UITEST"):
        if fresh:
            root.after(600, open_start)
        if settings.get("updates") and time.time() - (settings["updates_at"] if isinstance(settings.get("updates_at"), (int, float)) else 0) > 7 * 86400:
            root.after(4000, lambda: look_for_update(quiet=True))
    if os.environ.get("SPM_AUTOMAKE"):        # test hook: press "Make my patterns" at start
        root.after(800, do_make)

    def ui_test():
        """Test hook (SPM_UITEST): the form reads back exactly, also after switching units;
        the bust-dart block shows and hides the women's fields; the options fold and the
        advanced switch work. Prints UITEST PASS / FAIL and closes.
        SPM_UITEST: the parts to test (UI_PARTS), or 1 for all of them; tools/ui_selftest.py runs each in a window of its own."""
        res_ = []
        parts_ = [k_ for k_ in UI_PARTS if os.environ["SPM_UITEST"] == "1" or k_ in os.environ["SPM_UITEST"].split(",")]

        def shot_(win, name):
            """SPM_SHOTS=<folder>: a picture of a window, to look at. The window draws itself into it: nothing else on the screen is in it."""
            if os.environ.get("SPM_SHOTS") and os.name == "nt":
                import ctypes
                for _ in range(6):
                    win.update()
                    win.after(60)
                u_, g_ = ctypes.windll.user32, ctypes.windll.gdi32
                for f_ in (u_.GetDC, g_.CreateCompatibleDC, g_.CreateCompatibleBitmap, g_.SelectObject):
                    f_.restype = ctypes.c_void_p
                P_ = ctypes.c_void_p
                w_, h_, hwnd_ = win.winfo_width(), win.winfo_height(), P_(win.winfo_id())
                dc_ = P_(u_.GetDC(hwnd_))
                mem_, bmp_ = P_(g_.CreateCompatibleDC(dc_)), P_(g_.CreateCompatibleBitmap(dc_, w_, h_))
                g_.SelectObject(mem_, bmp_)
                u_.PrintWindow(hwnd_, mem_, 3)                                      # its inside, drawn in full
                head_ = (ctypes.c_uint32 * 10)(40, w_, 2 ** 32 - h_, 1 | 32 << 16)  # BITMAPINFOHEADER, top row first
                buf_ = ctypes.create_string_buffer(w_ * h_ * 4)
                g_.GetDIBits(mem_, bmp_, 0, h_, buf_, head_, 0)
                Image.frombuffer("RGB", (w_, h_), buf_, "raw", "BGRX", 0, 1).save(os.path.join(os.environ["SPM_SHOTS"], name + ".png"))
                g_.DeleteObject(bmp_)
                g_.DeleteDC(mem_)
                u_.ReleaseDC(hwnd_, dc_)

        def nobody_(name):
            """A question the test does not expect would wait for ever: it is answered with nothing, and the test fails with its words."""
            def ask(*a_, **_k):
                res_.append(("no question the test does not expect: %s %s" % (name, a_), False))
            return ask
        for name_ in ("showerror", "showwarning", "showinfo", "askokcancel", "askyesno", "askyesnocancel", "askretrycancel", "askquestion"):
            setattr(messagebox, name_, nobody_(name_))

        from time import time as time_step_
        begun_ = time_step_()

        def step_(what):
            # stderr stays line-buffered when piped: a crash still shows the last step reached
            sys.stderr.write("UITEST step: %s (at %.0f s)\n" % (what, time_step_() - begun_))
            sys.stderr.flush()
        try:
            if "form" in parts_:
                step_("form")
                d0 = dict(current["data"])
                d1, _ = read_form()
                keys_ = [k for k, _, _ in FIELDS if d0.get(k) is not None]
                res_.append(("form reads back exactly", all(d1.get(k) == d0.get(k) for k in keys_)))
                other = "cm" if unit.get() == "in" else "in"
                back_ = unit.get()
                unit.set(other)
                unit.set(back_)
                d2, _ = read_form()
                res_.append(("after a unit round trip too", all(abs(float(d2[k]) - float(d0[k])) < 0.2 for k in keys_)))
                block_var.set("darts")
                root.update_idletasks()
                n_d = sum(1 for rows_ in field_rows.values() for _k, r_ in rows_ if r_.winfo_manager() == "pack")
                block_var.set("plain")
                root.update_idletasks()
                n_p = sum(1 for rows_ in field_rows.values() for _k, r_ in rows_ if r_.winfo_manager() == "pack")
                res_.append(("the darted block shows %d fields, without %d" % (n_d, n_p), n_d == len(FIELDS) and
                             n_p == len(FIELDS) - len(WOMENS_ONLY)))
                was = out_open.get()
                toggle_out()
                toggle_out()
                res_.append(("the options fold opens and closes", out_open.get() == was))
                if not out_open.get():
                    toggle_out()
                adv.set(True)
                paint_adv()
                shown_adv = radv.winfo_manager() == "pack"
                adv.set(False)
                paint_adv()
                res_.append(("the advanced switch shows the expert options", shown_adv and radv.winfo_manager() != "pack"))
                # the units (IMPROVEMENTS.md 40): what is typed as a fraction is kept as typed, and a length may come in other units
                step_("lengths as typed")
                e_ = entries["sleeve"][0]
                said_ = []
                for t_ in ("25 3/8", "25⅜", "64.5 cm"):
                    put_text(e_, t_)
                    said_.append(read_form()[0]["sleeve"])
                put_text(e_, "25 3/8")
                unit.set("cm")
                cm_ = e_.get()
                unit.set("in")
                kept_ = e_.get(), read_form()[0]["sleeve"]
                fit_key = next(iter(fit_entries))
                f_ = fit_entries[fit_key][0]
                f_was = f_.get()
                put_text(f_, "-3/8")
                unit.set("cm")
                f_cm = f_.get()
                unit.set("in")
                f_in, f_mm = f_.get(), fit_boxes[fit_key].read(f_.get(), "in")
                put_text(f_, f_was)
                res_.append(("an arm of 25 3/8 in typed in three ways: %s mm; in cm %s and back %s; a correction of -3/8 in: %s cm, back %s"
                             % (said_, cm_, kept_, f_cm, f_in), said_ == [644.5, 644.5, 645.0] and cm_ == "64.5" and kept_ == ("25 3/8", 644.5)
                             and f_cm in ("-1", "-1.0") and f_in == "-3/8" and abs(f_mm + 9.525) < 0.01))
                # the Fit page's button picks the muslin; what is seen on it becomes a correction without typing one (44)
                step_("a muslin, sewn and read")
                picked_ = dict(chosen)
                open_muslin("muslin_top")
                only_ = selected()
                chosen.update(picked_)
                for k_ in cards:
                    paint(k_)
                sw_ = open_sewn("muslin_top")                 # (it saves what is typed first)
                before_ = load_person(person.get())
                fm_ = sw_.form
                fm_.fits.set("no")
                fm_.pick("shoulder_fold")
                fm_.pick("shoulder_drag")
                root.update_idletasks()
                asked_ = sorted(fm_.rows), fm_.seen
                photo_ = os.path.join(ASSETS, "icon.png")
                fm_.choose_photo(photo_)
                fm_.fabric.set("calico")
                fm_.view.set("same")
                shot_(sw_, "sewn")
                saved_ = fm_.save()
                shot_(sw_, "sewn_saved")
                fm_.save()                                    # (a second click)
                after_ = load_person(person.get())
                got_ = float((after_.get("adjust") or {}).get("shoulder_slope", 0)) - float((before_.get("adjust") or {}).get("shoulder_slope", 0))
                card_, page_ = sewn_labels["muslin_top"].cget("text"), fig_notes["shoulder_slope"].cget("text")
                trust_ = [trust_labels[k_].cget("text") for k_ in ("tee", "pants", "muslin_top")], trusted("tee")
                res_.append(("the cards and the projector's line say how far a pattern is tested %s" % (trust_,), "top muslin was sewn" in trust_[0][0] and trust_[1] == trust_[0][0] and
                             trust_[0][1] == "Not sewn yet: sew the trouser muslin first." and "Not sewn" not in trust_[0][2]))
                rec_ = (after_.get("sewn") or {}).get("muslin_top", [{}])[-1]
                kept_photo_ = os.path.exists(os.path.join(out_dir(), "sewn", str(rec_.get("photo"))))
                fm_.remove(0)
                last_ = load_person(person.get())
                sw_.destroy()
                res_.append(("the Fit page's button picks the muslin (%s); a click on what is seen gives %s and %+.0f mm, the card says '%s', the Fit page why; "
                             "removed again, the file is as before" % (only_, asked_[0], got_, card_), only_ == ["muslin_top"] and saved_
                             and asked_ == (["shoulder_slope"], ["shoulder_drag"]) and got_ == 8 and card_.startswith("Sewn 20") and "1 correction" in card_
                             and "top muslin" in page_ and len(after_["sewn"]["muslin_top"]) == 1 and rec_.get("view") == "same" and fm_.view.get() == "" and rec_.get("fabric") == "calico" and len(rec_.get("code", "")) == 6 and kept_photo_
                             and {k_: v_ for k_, v_ in last_.items()} == {k_: v_ for k_, v_ in before_.items()} and sewn_labels["muslin_top"].cget("text") == "I sewed this..."))
                # only what a garment needs (41): a person with two numbers can have a skirt, and a shirt asks for the rest by name
                step_("a person with two measurements")
                was_, told_, real_info_ = person.get(), [], messagebox.showinfo
                messagebox.showinfo = lambda _t, words, **kw: told_.append(words)
                fields_ = lambda: {k for rows_ in field_rows.values() for k, r_ in rows_ if r_.winfo_manager() == "pack"}
                try:
                    save_person("Two numbers", {"_block": "plain"})
                    person.set("Two numbers")
                    fill_form()
                    only_box.set(GLABEL["skirt"])
                    paint_block()
                    skirt_ = fields_()
                    page0_ = page.get()
                    show("measure")
                    shot_(root, "only_skirt")
                    show(page0_)
                    put_text(entries["seat"][0], "44 in")
                    put_text(entries["skirt_length"][0], "24 in")
                    ok_ = ready(["skirt"]), ready(["shirt"])
                    shirt_ = fields_(), only_box.get()
                    import wardrobe as W_
                    raw_, m_ = W_.load_measurements(person_path("Two numbers"))
                    sk_ = W_.build_garment("skirt", raw_, m_)
                finally:
                    messagebox.showinfo = real_info_
                    os.remove(person_path("Two numbers"))
                    person.set(was_)
                    only_box.set(ALL_OF_THEM)
                    fill_form()
                res_.append(("hips and a length are enough for a skirt (%d fields); the shirt then asks for %s" % (
                    len(skirt_), (told_ or ["nothing"])[0].split("\n\n")[1:2]), skirt_ == {"seat", "skirt_length", "waist_body", "height"} and ok_ == (True, False)
                    and len(told_) == 1 and "neck" in told_[0] and "wrist" in told_[0] and "hips" not in told_[0] and shirt_[1] == GLABEL["shirt"]
                    and {"neck", "wrist", "sleeve"} <= shirt_[0] and "inseam" not in shirt_[0] and len(sk_.pieces) > 0
                    and len(fields_()) == len(FIELDS) - len(WOMENS_ONLY)))
                # how far the muslin goes (51)
                step_("the muslin plan")
                import time as time_
                yw_ = open_yards()
                t_ = time_.time()
                while yw_.got is None and time_.time() - t_ < 60:
                    root.update()
                    time_.sleep(0.02)
                shot_(yw_, "muslin plan")
                got_ = yw_.got or {"rounds": []}
                yw_.make_them()
                picked_ = sorted(k_ for k_ in cards if chosen[k_])
                res_.append(("ten yards of muslin: %s" % yw_.said.cget("text")[:150], len(got_["rounds"]) == 3 and got_["rounds"][0]["fits"] and
                             picked_ == sorted(got_["rounds"][0]["keys"]) and os.path.getsize(yw_.pdf) > 5000))
                yw_.destroy()
                # sewing step by step, and the shelf (63)
                def press_(w, key):
                    """A key pressed in this window. Tk gives a key to nobody while another program has the keyboard (the other windows of this test do), so it is taken first."""
                    t0_ = time.time()
                    while time.time() - t0_ < 5:
                        w.focus_force()
                        root.update()
                        if root.focus_get() is not None and str(root.focus_get()).startswith(str(w)):
                            break
                    w.event_generate(key)
                    root.update()
                step_("sewing step by step")
                import projects
                raw_, m_ = W_.load_measurements(person_path(person.get()))
                G_ = W_.build_garment("tee", raw_, m_, name=person.get())
                W_.write_staged(G_, out_dir(), log=lambda s_: None)
                sw_ = begin_sewing(person.get(), "tee", os.path.join(out_dir(), "tee"))
                n_ = len(sw_.steps) - 1
                asked_, real_yes_ = [], messagebox.askyesno
                messagebox.askyesno = lambda *a_, **k_: asked_.append(a_[1]) and False
                try:
                    sw_.win.update()
                    first_ = sw_.title.cget("text")
                    for _ in range(3):                                         # (what to set up, and two steps)
                        press_(sw_.win, "<space>")
                    sw_.letters(1)
                    root.update()
                    shot_(sw_.win, "sewing")
                    seen_s = sw_.photo is not None and sw_.pic.winfo_ismapped() and sw_.pic.winfo_rooty() + sw_.pic.winfo_height() <= sw_.b_next.winfo_rooty()
                    sw_.close()
                    sw_ = begin_sewing(person.get(), "tee", os.path.join(out_dir(), "tee"))
                    again_ = sw_.k, len(projects.state(sw_.p, sw_.data)["done"])
                    for _ in range(n_):
                        sw_.done()
                    stage_ = sw_.p["stage"]
                    sw_.close()
                finally:
                    messagebox.askyesno = real_yes_
                hw_ = open_shelf()
                hw_.pick_fabric(None)
                for k_, t_ in (("name", "Grey jersey"), ("have", "2"), ("width", "60" if unit.get() == "in" else "150")):
                    hw_.words[k_].set(t_)
                hw_.keep_fabric()
                hw_.which.set("Grey jersey")
                hw_.cut.set("1.5")
                hw_.take()
                left_f = hw_.flist[0]["have"] / hw_.per
                hw_.cut.set("9")
                hw_.take()
                why_f = hw_.msg.cget("text")
                hw_.win.update()
                shot_(hw_.win, "shelf")
                low_ = [k_ for k_, b_ in dict(hw_.buttons, cut=hw_.b_cut).items() if b_.winfo_width() < b_.winfo_reqwidth() or b_.winfo_rooty() + b_.winfo_height() > hw_.win.winfo_rooty() + hw_.win.winfo_height()]
                hw_.act("remove")
                res_.append(("the T-shirt sewn step by step: from '%s', closed after two of %d steps, opened again at step %d; all done it is %s and asks how it fits (%d); of 2 on the shelf %.1f are left, %s" % (
                    first_, n_, again_[0], stage_, len(asked_), left_f, why_f), first_ == "Before you sew" and seen_s and again_ == (3, 2) and stage_ == "done" and len(asked_) == 1 and
                    abs(left_f - 0.5) < 0.01 and "there is only" in why_f and not low_ and not hw_.plist))
                hw_.close()
                res_.append(("every garment has a name of its own in the lists", len(set(GLABEL.values())) == len(GLABEL) and
                             all(garment_of(t_) == k_ and FIT_TARGET_KEY[t_] == k_ for k_, t_ in GLABEL.items())))
                # the numbers on the form are those in the pictures (45)
                import diagrams
                block_was_, seen_ = block_var.get(), {}
                for b_ in ("plain", "darts"):
                    block_var.set(b_)
                    root.update_idletasks()
                    seen_[b_] = [[int(num_labels[k_].cget("text")) for k_, r_ in rows_ if r_.winfo_manager()] for rows_ in field_rows.values()]
                block_var.set(block_was_)
                res_.append(("every form counts its fields 1, 2, 3 and its pictures have an arrow for each: %s" % seen_, seen_["plain"] != seen_["darts"] and all(
                    q_ == list(range(1, len(q_) + 1)) and q_ for v_ in seen_.values() for q_ in v_) and all(
                    set(keys_) == {i_[0] for i_ in diagrams.DIAGRAMS[d_]} for _, d_, keys_ in SECTIONS)))
                # the menu beside the person (42)
                step_("rename, copy, remove, to a file and back")
                import folders
                first_, real_bin_, real_ask3_, real_ok_, bin_ = person.get(), folders.to_bin, messagebox.askyesnocancel, messagebox.askokcancel, []

                def binned_(paths):
                    for p_ in paths:
                        bin_.append(os.path.basename(p_))
                        os.rename(p_, os.path.join(data_dir(), "binned %d" % len(bin_)))
                try:
                    folders.to_bin = binned_
                    messagebox.askyesnocancel = messagebox.askokcancel = lambda *a_, **k_: True
                    do_copy("Copy of one")
                    os.makedirs(os.path.join(out_dir(), "vest"), exist_ok=True)
                    where_ = [person.get(), current["who"]]
                    do_rename("Another: name")
                    where_ += [person.get(), os.path.isdir(os.path.join(data_dir(), "Another name", "vest")), "Copy of one" in list_people()]
                    file_ = os.path.join(data_dir(), "one" + people.EXPORT_TYPE)
                    do_export(file_)
                    do_import(file_)
                    where_ += [person.get(), load_person("Another name") == load_person("Another name (2)")]
                    do_remove()
                    there_ = list_people()
                    person.set("Another name")
                    on_person(ask=False)
                    do_remove()
                    items_ = person_menu().index("end")
                finally:
                    folders.to_bin, messagebox.askyesnocancel, messagebox.askokcancel = real_bin_, real_ask3_, real_ok_
                    person.set(first_)
                    on_person(ask=False)
                res_.append(("the menu beside the person: copy, rename, to a file and back, remove (%s)" % bin_, where_ == [
                    "Copy of one", "Copy of one", "Another name", True, False, "Another name (2)", True] and items_ == 13 and "Another name (2)" not in there_ and
                    "Another name" not in list_people() and bin_[-1] == "Another name" and "Another name.json" in bin_ and first_ in list_people()))
                step_("the keyboard, the first steps, a newer version and a problem")
                import update as up_
                def under_(w, out):
                    out.append(w)
                    for c_ in w.winfo_children():
                        under_(c_, out)
                    return out
                keys_ = lambda w: str(w.cget("takefocus")) == "1" and w.bind("<Return>") and w.bind("<space>") if w.winfo_class() in ("Frame", "Label", "Canvas") else False
                click_ = [w for w in under_(root, []) if w.winfo_class() in ("Frame", "Label") and str(w.cget("cursor")) == "hand2" and w.winfo_toplevel() is root]
                deaf_ = [str(w) for w in click_ if not (keys_(w) or keys_(w.master) or keys_(w.master.master))]
                show("measure")
                root.focus_force()
                went_ = []
                for k_ in ("make", "help", "measure"):
                    press_(navrows[k_][0], "<Return>")
                    went_.append(page.get())
                show("make")
                root.update()
                last_ = cards["muslin_pants"][0]
                last_.focus_force()
                follow_focus()
                root.update()
                y_, sc_ = last_.winfo_rooty(), last_.master
                while not isinstance(sc_, Scroll):
                    sc_ = sc_.master
                seen_ = sc_.cv.winfo_rooty() <= y_ < sc_.cv.winfo_rooty() + sc_.cv.winfo_height()
                sc_.cv.yview_moveto(0)
                show("measure")
                res_.append(("the keyboard: all %d things to click can be reached and pressed (%s), Enter in the list on the left went to %s, what is reached is scrolled into view: %s" % (
                    len(click_), deaf_ or "none left out", went_, seen_), len(click_) > 25 and not deaf_ and went_ == ["make", "help", "measure"] and seen_))
                kept_ = json.dumps(settings.get("first"))
                bw_ = open_start()
                root.update()
                at0_ = bw_.now
                bw_.press("body")
                at1_ = bw_.now
                shot_(bw_.win, "start")
                hidden_ = [k_ for k_, b_ in bw_.boxes.items() if k_ != bw_.now and b_["inner"].winfo_manager()]
                bw_.press("look", 1)
                dw_ = designs.get(person.get())
                opened_g = (dw_ is not None, settings["first"]["garment"], bw_.now)
                if dw_ is not None and dw_.winfo_exists():
                    dw_.destroy()
                    root.update()
                bw_.press("scale", 2)
                same_w = open_start() is bw_
                bw_.close()
                again_ = open_start()
                kept2_ = again_.now, sorted(again_.done)
                again_.close()
                if kept_ == "null":
                    settings.pop("first", None)
                res_.append(("the first steps: from %s to %s, only the step in hand is open, 'A top muslin' opens the design window (%s), and what is done is kept: %s" % (at0_, at1_, opened_g, kept2_),
                             (at0_, at1_) == ("body", "look") and not hidden_ and opened_g[:2] == (True, "muslin_top") and same_w and kept2_ == ("make", ["body", "look", "scale"])))
                real_latest_ = up_.latest
                try:
                    said_u = []
                    for answer_ in (dict(version="2099.1.1", page=up_.RELEASES, words=""), None, up_.UpdateError("no internet")):
                        def stub_(a_=answer_):
                            if isinstance(a_, Exception):
                                raise a_
                            return a_
                        up_.latest = stub_
                        look_for_update()
                        t0_ = time.time()
                        while news["busy"] and time.time() - t0_ < 5:
                            root.update()
                            time.sleep(0.01)
                        said_u.append((news["line"].cget("text"), bool(news["open"].winfo_manager())))
                finally:
                    up_.latest = real_latest_
                    news["line"].configure(text="")
                res_.append(("a newer version is said and its page offered, none and no internet are said in words: %s" % said_u,
                             "2099.1.1" in said_u[0][0] and [s_[1] for s_ in said_u] == [True, False, False] and "No release" in said_u[1][0] and "no internet" in said_u[2][0]))
                pw_ = do_problem()
                pw_.text.insert("1.0", "%s: the hem is too long" % person.get())
                pw_.win.update()
                shot_(pw_.win, "problem")
                zip_ = pw_.save(os.path.join(data_dir(), "problem.zip"))
                import zipfile as zf_
                with zf_.ZipFile(zip_) as z_:
                    in_ = {n_: z_.read(n_).decode("utf-8") for n_ in z_.namelist()}
                pw_.win.destroy()
                res_.append(("a problem report has %s, without the name and without the measurements" % sorted(in_), "about.txt" in in_ and "body.json" not in in_ and "hem is too long" in in_["what happened.txt"] and
                             not any(person.get().lower() in t_.lower() for t_ in in_.values())))
                step_("a design for other people")
                import design as deso_
                first_, real_yes_ = person.get(), messagebox.askyesno
                messagebox.askyesno = lambda *a_, **k_: False
                try:
                    do_copy("Somebody else")
                    b4_ = load_person("Somebody else")
                    person.set(first_)
                    on_person(ask=False)
                    d_ = load_person(first_)
                    kept_design = json.loads(json.dumps(d_.get("design") or {}))
                    deso_.store(d_, "tee", {"sleeves": "long"}, [])
                    people.update(person_path(first_), "design", d_, "tee")
                    xw_ = do_others()
                    for g_, v_ in xw_.garments.items():
                        v_.set(g_ == "tee")
                    xw_.ask()
                    xw_.wait()
                    shot_(xw_.win, "others")
                    said_o = xw_.words["Somebody else"].cget("text")
                    xw_.go(True)
                    import time as time_o
                    t0_ = time_o.time()
                    while busy["on"] and time_o.time() - t0_ < 90:
                        root.update()
                        time_o.sleep(0.01)
                    root.update()
                    a4_ = load_person("Somebody else")
                    same_o = {k_: v_ for k_, v_ in a4_.items() if k_ != "design"} == {k_: v_ for k_, v_ in b4_.items() if k_ != "design"}
                    made_o = [os.path.exists(os.path.join(out_dir("Somebody else"), *deso_.folder(a4_, "tee").split("/"), f_)) for f_ in ("tee.html", "sewing.json", "build.json")]
                    d_["design"] = kept_design
                    people.update(person_path(first_), "design", d_, "tee")
                finally:
                    messagebox.askyesno = real_yes_
                    person.set(first_)
                    on_person(ask=False)
                res_.append(("a design taken over for another person and their pattern made: %s; their other data is as before: %s; files %s" % (said_o, same_o, made_o),
                             "It works out" in said_o and same_o and all(made_o) and deso_.for_garment(a4_, "tee")["options"].get("sleeves") == "long"))
                os.remove(person_path("Somebody else"))
                pick["values"] = list_people()
                step_("measurements and designs from a file")
                # another program's measurements into the boxes, and out again (60)
                first_, real_yes_ = person.get(), messagebox.askyesno
                csv_ = os.path.join(data_dir(), "sizes.csv")
                with open(csv_, "w", encoding="utf-8") as f_:
                    f_.write("Size;38;40\nChest;88;92,5\nWaist;70;74\nHips;94;98\nWrist;15;15,5\nEar;6;6\n")
                try:
                    do_copy("Copy for files")
                    mw_ = do_measures(csv_)
                    two_ = [mw_.vcolumn.get(), mw_.values().get("chest")]
                    mw_.vcolumn.set("40")
                    mw_.read()
                    two_ += [mw_.values().get("chest"), len(mw_.values())]
                    mw_.ok()
                    got_ = read_form()[0]
                    do_save(quiet=True)
                    smis_ = os.path.join(data_dir(), "copy.smis")
                    do_measures_out(smis_)
                    import measures as ms_
                    back_ = ms_.person(ms_.read(smis_))[0]
                    d_ = load_person("Copy for files")
                    # designs for a friend in one file, and such a file opened (61)
                    import design as des_
                    sleeves_ = lambda: des_.for_garment(load_person("Copy for files"), "tee")["options"].get("sleeves")
                    d_["design"] = {}
                    des_.store(d_, "tee", {"sleeves": "long"}, [], version="long ones")
                    people.update(person_path("Copy for files"), "design", d_, "tee")
                    on_person(ask=False)
                    spm_ = os.path.join(data_dir(), "shared.spm")
                    sw_ = do_share()
                    sw_.vtitle.set("Long tee")
                    shot_(sw_.win, "share")
                    sw_.save(spm_)
                    t0_ = time.time()
                    while sw_.win.winfo_exists() and time.time() - t0_ < 60:
                        root.update()
                        time.sleep(0.01)
                    d_["design"] = {}
                    des_.store(d_, "tee", {}, [])
                    people.update(person_path("Copy for files"), "design", d_, "tee")
                    on_person(ask=False)
                    ow_ = do_shared(spm_).wait()
                    shot_(ow_.win, "shared")
                    answers_ = [list(sw_.vars), ow_.P.title, ow_.trouble, sleeves_()]
                    ow_.ok()
                    answers_ += [sleeves_()]
                    with open(spm_, "wb") as f_:
                        f_.write(b"PK nothing")
                    ow_ = do_shared(spm_).wait()
                    answers_ += [ow_.P is None and str(ow_.b_ok.cget("state")) == "disabled" and len(ow_.sub.cget("text")) > 12]
                    ow_.close()
                finally:
                    messagebox.askyesno = real_yes_
                    person.set(first_)
                    on_person(ask=False)
                    os.remove(person_path("Copy for files"))
                    switch_to(first_)
                res_.append(("measurements from a table of another program: the column chosen, filled in, saved, and written for Seamly (%s); "
                             "a design shared in a .spm file, opened again and used only when told to, a damaged file refused (%s)" % (two_, answers_),
                             two_ == ["38", 880.0, 925.0, 4] and got_["chest"] == 925 and got_["wrist"] == 155 and "chest" not in (load_person(first_).get("_measured") or []) and
                             back_["chest"] == 925 and back_["seat"] == 980 and
                             answers_[:3] == [["tee"], "Long tee", {"tee": []}] and answers_[3] != "long" and answers_[4:] == ["long", True]))
                step_("a body scan")
                import body3d as b3_
                import view3d as v3o_
                who_, m_ = person_now()
                V_, T_, N_ = b3_.Form(m_).with_head().mesh()
                was_ = load_person(who_)
                sc_ = do_scan(v3o_.save(os.path.join(data_dir(), "scan.obj"), [("body", V_, N_, T_, (1, 1, 1))]))
                shot_(sc_.win, "scan")
                off_ = [abs(r_[2] - r_[1]) / r_[1] for r_ in sc_.rows if r_[1]]
                both_ = sc_.save(os.path.join(data_dir(), "both.glb"))
                n_ = len(v3o_.read_glb(both_))
                sc_.win.destroy()
                with open(os.path.join(data_dir(), "bad.ply"), "w") as f_:
                    f_.write("solid")
                sc_ = do_scan(f_.name)
                said_ = sc_.error
                sc_.win.destroy()
                res_.append(("a body scan beside the measured numbers (within %.1f %%), both saved as a 3D file; nothing of the person changes; a file that is none is refused (%s)" % (
                    100 * max(off_), said_), len(off_) == 3 and max(off_) < 0.05 and n_ == 2 and load_person(who_) == was_ and "not a PLY" in said_))
                # whose numbers these are (36): a click on the note under one says that it is measured
                put_text(e_, "25 3/8")
                n0_ = fitmod_shape.unmeasured(read_form()[0])
                is_mine("neck")
                n1_ = fitmod_shape.unmeasured(read_form()[0])
                current["measured"].discard("neck")
                fill_form()
                res_.append(("the sample's numbers are marked until measured: %d of them; a new arm and a click on the neck's note leave %d"
                             % (len(d0.get("_estimated") or []), len(n1_)), "neck" in n0_ and [k_ for k_ in n0_ if k_ not in n1_] == ["neck"]))
                step_("your shape")
                # your shape as pictures (IMPROVEMENTS.md 15): a tile per choice, a click chooses it
                pics = all(len(figure_tiles.get(k_, {})) == len(opts_) and
                           all(t_[1][0].cget("image") for t_ in figure_tiles[k_].values())
                           for k_, _l, opts_, _d in fitmod_shape.FIGURES)
                was_back = figure_vars["back"].get()
                figure_tiles["back"]["rounded"][1][0].event_generate("<Button-1>")
                root.update_idletasks()
                clicked = figure_vars["back"].get() == "rounded"
                figure_vars["back"].set(was_back)
                res_.append(("your shape: every choice is a picture tile (%d rows), a click on one chooses it"
                             % len(figure_tiles), pics and clicked))
                step_("saving: nobody undoes the other")
                # one person open in several windows, each saving in turn (IMPROVEMENTS.md 33)
                import time as time0_

                def until0(limit):
                    t0_ = time0_.time()
                    while busy["on"] and time0_.time() - t0_ < limit:
                        root.update()
                        time0_.sleep(0.03)
                    return not busy["on"]
                asked_, answer_, real_ask = [], {"a": None}, messagebox.askyesnocancel
                messagebox.askyesnocancel = lambda t_, q_, **kw: (asked_.append(q_), answer_["a"])[1]
                picked0_, who_ = dict(chosen), person.get()
                try:
                    for k_ in chosen:
                        chosen[k_] = k_ == "vest"
                    dw = open_design()
                    dw.model.set_option("collar", "none")
                    dw.window.save()
                    in_file = lambda: people.read(person_path(who_))
                    saved_ = ((in_file().get("design") or {}).get("vest") or {}).get("options") == {"collar": "none"}
                    # a measurement typed on the form while the design window is open, then a design saved again
                    e_ = entries["chest"][0]
                    e_.delete(0, "end")
                    e_.insert(0, "42")
                    do_save()
                    took_ = dw.model.m["chest"] == 1066.8 and not dw.model.dirty
                    dw.model.set_option("chest_pocket", False)
                    dw.window.save()
                    d_ = in_file()
                    both_ = d_["chest"] == 1066.8 and d_["design"]["vest"]["options"] == {"chest_pocket": False, "collar": "none"}
                    same_ = open_design() is dw
                    # unsaved work in the design window stays when the form saves
                    dw.model.set_option("back_seam" if "back_seam" in dw.model.options else "lower_pockets", False)
                    live_ = dict(dw.model.options)
                    e_.delete(0, "end")
                    e_.insert(0, "43 1/2")
                    do_save()
                    stays_ = dw.model.options == live_ and dw.model.dirty and dw.model.m["chest"] == 1104.9
                    dw.model.step(True)
                    dw.window.save()
                    dw.destroy()
                    root.update()
                    res_.append(("a design saved, then a measurement, then a design again: all of it is in the file (%s); the open design "
                                 "window goes on with the new measurement and keeps what it has not saved" % d_["design"]["vest"]["options"],
                                 saved_ and took_ and both_ and same_ and stays_))
                    answer_["a"] = False                                    # ("compare with a garment you own first?" no)
                    do_make()
                    done_ = until0(120)
                    import design as design_
                    folder_ = os.path.join(out_dir(), *design_.folder(in_file(), "vest").split("/"), "pieces")
                    made_ = sorted(os.listdir(folder_)) if os.path.isdir(folder_) else []
                    res_.append(("... and the pieces made from it have no collar and no chest pocket (%d files)" % len(made_),
                                 done_ and in_file()["design"]["vest"]["options"] == {"chest_pocket": False, "collar": "none"} and made_ and
                                 not any("COLLAR" in f_.upper() or "CHEST" in f_.upper() for f_ in made_)))
                    # typed and not saved: asked before another person is shown
                    save_person("Second person", fitmod.standard_body("men", "M", 1750))
                    pick["values"] = list_people()
                    del asked_[:]

                    def switch(ans):
                        e_.delete(0, "end")
                        e_.insert(0, "45")
                        answer_["a"] = ans
                        person.set("Second person")
                        on_person()
                        return person.get(), e_.get(), in_file()["chest"]
                    got_ = [switch(None)]
                    got_.append(switch(False))
                    person.set(who_)
                    on_person()
                    n_free = len(asked_)
                    got_.append(switch(True))
                    person.set(who_)
                    on_person()
                    res_.append(("a typed chest and another person chosen: asked each time (cancel stays, no drops it, yes saves it): %s" % got_,
                                 [g_[0] for g_ in got_] == [who_, "Second person", "Second person"] and got_[0][1] == "45" and
                                 [g_[2] for g_ in got_] == [1104.9, 1104.9, 1143.0] and len(asked_) == 3 and n_free == 2))
                    # back to an earlier version
                    ew_ = open_earlier()
                    rows_ = [ew_.box.get(i_) for i_ in range(ew_.box.size())]
                    ew_.box.selection_set(0)
                    ew_.back()
                    res_.append(("the versions from before are kept (%d) and one can be gone back to: %s" % (len(ew_.rows), rows_[0]),
                                 "chest 45 in, was 43 1/2 in" in rows_[0] and in_file()["chest"] == 1104.9 and e_.get() == "43 1/2" and
                                 any("design of the" in r_ for r_ in rows_)))
                    ew_.destroy()
                    # the units there and back change nothing, whatever the eighths of an inch do
                    b4_ = {k: read_form()[0].get(k) for k in entries}
                    keep("measurements", dict(in_file(), shoulder=460.0, sleeve=641.0))
                    fill_form()
                    for u_ in ("cm", "in", "cm", "in"):
                        unit.set(u_)
                    res_.append(("the units switched there and back twice: every measurement is exactly as it was, nothing to save",
                                 read_form()[0]["sleeve"] == 641.0 and form_now() == current["form"] and may_leave() and b4_["chest"] == 1104.9))
                    keep("design", {}, who_, garment="vest")
                    paint_versions()
                finally:
                    messagebox.askyesnocancel = real_ask
                    chosen.update(picked0_)
                    for k_ in cards:
                        paint(k_)
            if "design" in parts_:
                step_("design window: finished chest")
                # a finished measurement typed in the design window (IMPROVEMENTS.md 16)
                import designer as dz_
                dw = dz_.open_designer(root, person_path(person.get()), key="shirt", save=lambda *a_: None)
                dw.update_idletasks()
                e_ = dw.fin_entries.get("chest")
                c_ = dict(dw.model.G.finished)["chest"]
                if e_ is not None:
                    e_.delete(0, "end")
                    e_.insert(0, "%.0f" % (c_ + 30))
                    dw.set_finished("chest", e_)          # what Enter in that box does
                    dw.update_idletasks()
                c2_ = dict(dw.model.G.finished)["chest"]
                res_.append(("the design window: the shirt's finished chest typed 30 mm larger (%.0f -> %.0f mm)"
                             % (c_, c2_), e_ is not None and abs(c2_ - (c_ + 30)) <= 2 and dw.model.dirty))
                dw.window.set_unit("in")
                dw.update_idletasks()
                e_ = dw.fin_entries.get("chest")
                in_ = e_.get()
                e_.delete(0, "end")
                e_.insert(0, "50 1/2")
                dw.set_finished("chest", e_)
                c3_ = dict(dw.model.G.finished)["chest"]
                res_.append(("... in inches it says %s; 50 1/2 typed there gives %.0f mm" % (in_, c3_), in_ == format_length(c2_, "in") and abs(c3_ - 1282.7) <= 2))
                dw.destroy()
                step_("design window: compare")
                # one option across its values in the design window (IMPROVEMENTS.md 20)
                dw = dz_.open_designer(root, person_path(person.get()), key="tee", save=lambda *a_: None)
                cw_ = dw.open_compare()
                cw_.compare_box.set("Sleeves")
                cw_.compare_now()
                rows_ = cw_.compare_data.get("rows") or []
                res_.append(("the design window compares the tee's sleeves, none to long (%s)" % ", ".join(n for n, _ in rows_),
                             {"SLEEVE", "SLEEVE BAND", "ARMHOLE BAND"} <= {n for n, _ in rows_} and len(rows_[0][1]) == 5 and
                             len(cw_.winfo_children()) >= 3))
                cw_.destroy()
                dw.destroy()
                step_("design window: the garment on the body")
                # the flat pieces and the garment on the body side by side (IMPROVEMENTS.md 30, 31): it is sewn while
                # the window is open, a seam pulled on the body moves both pieces, closing ends its process
                import time as time_
                import types
                import numpy as np_
                kept_ = {}
                dw = dz_.open_designer(root, person_path(person.get()), key="tee", save=lambda *a_: None, prefs=kept_)
                w_, t0_ = dw.window, time_.time()
                pane_, M_ = w_.body.pane, dw.model
                while time_.time() - t0_ < 60 and not (pane_.cloth is not None and pane_.cloth.state == "settled") and not w_.body.failed:
                    root.update()
                    time_.sleep(0.01)
                took_ = time_.time() - t0_
                pane_.set_arms(False)
                pane_.look("Side")
                pane_.draw()
                run_ = np_.array(max(M_.piece("FRONT").edge_runs("side"), key=len))
                spots_ = [(pane_.cloth.on_body(k_, h_)[0][0], k_) for u_ in (0.4, 0.5, 0.6)
                          for k_, h_ in pane_.cloth.from_draft("FRONT", [run_[0] + (run_[-1] - run_[0]) * u_])]
                wh_ = pane_.cv.winfo_width(), pane_.cv.winfo_height()
                seen_ = [xy_[0] for xy_, z_ in (pane_.cam.project(X_, *wh_) for X_, _ in spots_) if pane_.seen(xy_[0, 0], xy_[0, 1], z_[0])]
                ev_ = lambda x_, y_: types.SimpleNamespace(x=int(x_), y=int(y_), state=0, delta=0, num=0)
                got_, moved_ = None, {}
                if seen_:
                    x_, y_ = seen_[len(seen_) // 2]
                    pane_._press(ev_(x_, y_))
                    got_ = w_.body.grab and (M_.edits[w_.body.grab["k"]].get("grab"), w_.body.grab["seam"])
                    for i_ in range(1, 7):
                        pane_._drag(ev_(x_ + 6 * i_, y_))
                        root.update()
                    pane_._release(ev_(x_ + 36, y_))
                    far_ = lambda pc_: np_.hypot(*(np_.asarray(pc_.seam, float) - np_.asarray(pc_.seam0, float)).T)
                    moved_ = {p_.name: round(float(np_.median(far_(p_)[[i_ for i_, n_ in enumerate(p_.edges) if n_ == "side"]])), 1)
                              for p_ in M_.G.pieces if "side" in p_.edges}
                n_ = len(M_.edits)
                w_.undo()
                res_.append(("the design window: the T-shirt sewn on the body beside its pieces (%.0f s, %s), its side seam pulled there: %s "
                             "%s, one step to undo" % (took_, pane_.r.name, got_, moved_),
                             got_ == ("edge", True) and set(moved_) == {"FRONT", "BACK"} and min(moved_.values()) > 4 and
                             max(moved_.values()) - min(moved_.values()) < 1.0 and n_ == 1 and not M_.edits and M_.notes == []))
                # the body moves and the garment with it (IMPROVEMENTS.md 62): chosen in the menu, said in words, and back
                step_("design window: a pose")
                t0_, stood_ = time_.time(), pane_.body["height"]
                until_ = lambda ok_, s_: [root.update() or time_.sleep(0.01) for _ in iter(lambda: time_.time() - t0_ < s_ and not ok_() and not w_.body.failed, False)]
                until_(lambda: pane_.cloth is not None and pane_.cloth.state == "settled", 60)
                pane_.pose_menu.invoke(2)
                chip_ = pane_.chips["pose", "Pose"].cget("text")
                until_(lambda: w_.body.told, 90)
                bent_ = pane_.cloth.bent, w_.body.pose, w_.body.told, pane_.body["height"]
                shot_(dw, "pose")
                pane_.pose_menu.invoke(0)
                t0_ = time_.time()
                until_(lambda: pane_.cloth.state == "settled" and not pane_.cloth.bent, 60)
                res_.append(("the design window: '%s' from the Pose button: %s" % (chip_, bent_[2][:90]), bent_[0] and bent_[1] == "arms_up" and chip_ == "Arms up" and "hem rises" in bent_[2] and "A guide only" in bent_[2]
                             and bent_[3] > stood_ + 200 and not pane_.cloth.bent and pane_.body["height"] == stood_ and not w_.body.told and pane_.chips["pose", "Pose"].cget("text") == "Pose"))
                # whole edges on the flat pieces (IMPROVEMENTS.md 46): one lights up under the mouse in both views, all of it is pulled
                step_("design window: whole edges")
                b_ = w_.board
                b_.fit()

                def pull_(name_, edge_, dx_, dy_, state_=0):
                    """Drag the middle of an edge of a flat piece by (dx, dy) mm. -> (what lit up, the line under the board)"""
                    run_ = np_.array(max(M_.piece(name_).edge_runs(edge_), key=len))
                    p_ = (run_[0] + run_[-1]) / 2 + M_.pos[name_]
                    at_ = lambda s_: types.SimpleNamespace(x=int(round(b_.SX(p_[0] + dx_ * s_))), y=int(round(b_.SY(p_[1] + dy_ * s_))), state=state_, delta=0, num=0)
                    b_.on_move(at_(0))
                    lit_ = w_.lit and (w_.lit["kind"], sorted(w_.lit["names"]))
                    b_.on_press(at_(0))
                    for i_ in range(1, 5):
                        b_.on_drag(at_(i_ / 4))
                        root.update()
                    b_.on_release(at_(1))
                    return lit_, w_.bar.cget("text")
                long_ = lambda: dict(M_.G.finished)["length, back neck to hem"]
                l0_ = long_()
                hem_ = pull_("FRONT", "hem", 0, 50)
                l1_, field_ = long_(), w_.panel.vdx.get()
                band_ = pull_("NECKBAND", "cb end", 20, 0)
                part_ = pull_("BACK", "side", 12, 0, 0x8 if sys.platform == "darwin" else 0x4)
                kinds_ = [e_.get("grab") for e_ in M_.edits if e_["d"] != [0.0, 0.0]]
                o_ = M_.pos["SLEEVE"].copy()
                x_, y_ = b_.SX(np_.mean(M_.piece("SLEEVE").bbox[:2]) + o_[0]), b_.SY(np_.mean(M_.piece("SLEEVE").bbox[2:]) + o_[1])
                b_.on_press(ev_(x_, y_)), b_.on_drag(ev_(x_ + 30, y_ + 10)), b_.on_release(ev_(x_ + 30, y_ + 10))
                shoved_ = (M_.pos["SLEEVE"] - o_) * b_.z
                while M_.undo:
                    w_.undo()
                res_.append(("the design window: the flat front's hem lights up %s and is pulled 50 mm: %s, the finished length %+.0f mm, the panel says %s; the end of "
                             "the neckband says why it stays; Ctrl takes a part of an edge %s; a sleeve taken by its middle moves on the board %s"
                             % (hem_[0], hem_[1], l1_ - l0_, field_, kinds_, shoved_.round().tolist()),
                             hem_[0] == ("edge", ["hem"]) and abs(l1_ - l0_ - 50) < 3 and abs(float(field_) - 50) < 3 and "neckline" in band_[1] and
                             kinds_ == ["edge", None] and abs(shoved_[0] - 30) < 1.5 and not M_.edits))
                step_("design window: import")
                # a DXF or SVG put on a blank board (IMPROVEMENTS.md 60), taken off again with Undo
                import tempfile as tf_
                import math as math_
                import numpy as np_
                f_ = os.path.join(tf_.mkdtemp(), "bag.svg")
                with open(f_, "w") as fh_:
                    fh_.write('<svg xmlns="http://www.w3.org/2000/svg" width="400mm" height="300mm" viewBox="0 0 400 300"><g id="Cut">'
                              '<path d="M10 10h150v200h-150z"/><path d="M200 10h120v90h-120z"/></g><text x="30" y="80">Bag</text></svg>')
                di_ = dz_.open_designer(root, person_path(person.get()), key="tee", save=lambda *a_: None, live=False)
                iw_ = di_.window.panel.free_import(f_).wait()
                iw_.vsa.set("10 mm")
                iw_.changed()
                iw_.wait()
                iw_.ok()
                di_.update_idletasks()
                Mi_ = di_.model
                in_ = [(pc_.name, sorted(set(pc_.sa))) for pc_ in Mi_.G.pieces]
                left_as_ = dict(iw_.done, off=["BAG"])                  # (as the library keeps it: 61)
                iw_ = di_.window.panel.free_import(f_, left_as_).wait()
                again_ = (iw_.done is None and iw_.setup() == left_as_ and len(iw_.chosen()) == 1)
                iw_.close()
                res_.append(("a pattern opened again as it was set up: allowance and the piece left out", again_))
                # a cut drawn on the piece with two clicks: opened from a hinge, then the piece split along a slanted line (59)
                bi_ = di_.window.board
                bi_.fit()

                def cut_(dw_, *ends_, how_="draw"):
                    off_ = Mi_.pos["BAG"]
                    getattr(dw_, how_)()
                    for p_ in ends_:
                        x_, y_ = bi_.flat([p_], off_)
                        for kind_ in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
                            bi_.cv.event_generate(kind_, x=int(round(x_)), y=int(round(y_)))
                            root.update()
                S_ = np_.asarray(Mi_.piece("BAG").seam)
                (l_, t_), (r_, b_e) = S_.min(axis=0), S_.max(axis=0)
                # a curved line clicked on the piece; a corner put at an exact place
                dw_ = di_.window.panel.free_marks()
                dw_.kind.set("internal line")
                dw_.curved.set(True)
                cut_(dw_, (l_ + 20, t_ + 40), ((l_ + r_) / 2, t_ + 70), (r_ - 20, t_ + 40), how_="click")
                bi_.finish_polygon()
                dw_.ok()
                bi_.start_point_edit("BAG")
                bi_.point_sel = 0
                di_.window.panel.refresh()
                was_ = bi_.point_place()
                di_.window.panel.vdx.set(di_.window.number(was_[0] - 7.5))
                di_.window.panel.typed()
                bag_ = Mi_.piece("BAG")
                res_.append(("a curved line clicked on a piece (%s), and a corner typed to its place (%.1f, was %.1f)" % (
                    [len(q_[0]) for q_ in bag_.lines], bi_.point_place()[0], was_[0]),
                    len(bag_.lines) == 1 and len(bag_.lines[0][0]) > 20 and abs(bi_.point_place()[0] - was_[0] + 7.5) < 0.1))
                bi_.stop_point_edit()
                Mi_.step()
                Mi_.step()
                wide0_ = r_ - l_
                dw_ = di_.window.panel.free_ops()
                dw_.op.set("Open from a hinge")
                dw_.paint()
                dw_.ok()
                refused_ = [c_.cget("text") for c_ in dw_.winfo_children() if isinstance(c_, tk.Label)][-1]
                cut_(dw_, ((l_ + r_) / 2, b_e), ((l_ + r_) / 2, t_))
                line_ = dw_.chosen["line"]
                root.update()
                shot_(dw_, "operation")
                shot_(di_, "cut line")
                dw_.amount.set(di_.window.number(30))
                dw_.ok()
                S_ = np_.asarray(Mi_.piece("BAG").seam)
                opened_ = max(math_.dist(p_, q_) for p_ in S_[S_[:, 1] > b_e - 15] for q_ in S_[S_[:, 1] > b_e - 15]) - wide0_
                Mi_.step()
                dw_ = di_.window.panel.free_ops()
                dw_.op.set("Split piece")
                dw_.paint()
                cut_(dw_, (l_ + 0.3 * wide0_, b_e + 8), (l_ + 0.6 * wide0_, t_ - 8))
                dw_.ok()
                halves_ = [pc_.name for pc_ in Mi_.G.pieces]
                Mi_.step()
                res_.append(("a cut drawn on the piece: without a line it is refused (%s); opened from a hinge the lower edge grows by %.0f mm; a slanted line splits it (%s)" % (
                    refused_, opened_, halves_), "draw the cut line" in refused_ and line_ is not None and line_[0] == "BAG" and 25 < opened_ < 32 and
                    halves_ == ["BAG A", "BAG B", "PIECE 2"] and [pc_.name for pc_ in Mi_.G.pieces] == ["BAG", "PIECE 2"]))
                # a seam along a part of an edge (59): the longer edge only as far as the other goes, shown on the board
                dw_ = di_.window.panel.free_seam()
                qa_, qb_ = dw_.sides
                edges_ = [max(Mi_.piece(q_["piece"].get()).edge_names(), key=Mi_.piece(q_["piece"].get()).edge_len) for q_ in (qa_, qb_)]
                for q_, n_ in zip((qa_, qb_), edges_):
                    q_["edge"].set(n_)
                    dw_.fill(q_)
                long_ = [q_["long"] for q_ in (qa_, qb_)]
                more_ = qa_ if long_[0] > long_[1] else qb_
                more_["a"].set(di_.window.number(5))
                dw_.as_long()
                lit_ = [round(float(np_.hypot(*np_.diff(P_, axis=0).T).sum())) for _n, P_ in bi_.shown]
                root.update()
                shot_(dw_, "seam")
                shot_(di_, "seam board")
                more_["b"].set("9999")
                dw_.ok()
                no_ = dw_.said.cget("text")
                dw_.as_long()
                more_["b"].set(di_.window.number(5 + min(long_)))
                dw_.ok()
                s_ = Mi_.freeform["seams"][-1:]
                n_steps = len(Mi_.G.steps)
                Mi_.step()
                res_.append(("a seam along a part of an edge: %s mm and %s mm, lit as %s; too long is refused (%s); sewn as %s" % (
                    round(long_[0]), round(long_[1]), lit_, no_, [(q_["a"]["edge"], q_["b"]["edge"]) for q_ in s_]),
                    abs(long_[0] - long_[1]) > 10 and abs(lit_[0] - lit_[1]) <= 2 and "must lie on" in no_ and len(s_) == 1 and n_steps == 1 and
                    any(q_["edge"] not in edges_ for q_ in (s_[0]["a"], s_[0]["b"])) and not Mi_.freeform["seams"] and not bi_.shown))
                Mi_.step()
                res_.append(("the design window imports two pieces on a blank board, 10 mm of allowance in them; Undo takes both off (%s)" % in_,
                             Mi_.key == "custom" and in_ == [("BAG", [10.0]), ("PIECE 2", [10.0])] and not Mi_.G.pieces))
                di_.destroy()
                # a pocket dragged from the strip onto the flat front, then one onto the back on the body (item 32)
                step_("design window: parts")

                def drop_(cv_, x_, y_):
                    w_.tray.take("patch", {})
                    for i_ in range(4):
                        w_.tray.over(cv_.winfo_rootx() + int(x_) + 9 - 3 * i_, cv_.winfo_rooty() + int(y_))
                        root.update()
                    w_.tray.drop()
                    root.update()
                    return [e_ for e_ in M_.edits if "part" in e_]
                b_, off_ = w_.board, M_.pos["FRONT"]
                on1_ = drop_(b_.cv, b_.SX(130 + off_[0]), b_.SY(480 + off_[1]))
                t0_ = time_.time()                             # (aim at cloth that is at rest: the seam pulled above moved it)
                while time_.time() - t0_ < 30 and not (pane_.cloth.state == "settled" and pane_.cloth.id == w_.body.id):
                    root.update()
                    time_.sleep(0.01)
                pane_.look("Back")
                pane_.draw()
                X_ = pane_.cloth.on_body(*pane_.cloth.from_draft("BACK", [(150.0, 480.0)])[0])[0]
                xy_, z_ = pane_.cam.project(X_, *wh_)
                on2_ = drop_(pane_.cv, *xy_[0])
                at_ = [(e_["piece"], [round(v_) for v_ in e_["at"]]) for e_ in on2_]
                k_ = len(M_.edits) - 1
                w_.grabbed()
                w_.take_part(k_, on2_[-1]["at"])
                w_.carry(k_, None)
                gone_ = w_.let_go(k_)
                left_ = [e_["piece"] for e_ in M_.edits if "part" in e_]
                w_.undo()
                back_ = len(M_.edits)
                for _ in range(2):
                    w_.undo()
                res_.append(("the design window: a pocket dragged from the strip onto the flat front and onto the body's back: %s; dragged off the "
                             "garment it is gone, undo puts it back" % at_, len(on1_) == 1 and [a_[0] for a_ in at_] == ["FRONT", "BACK"]
                             and abs(at_[0][1][0] - 130) <= 6 and abs(at_[0][1][1] - 405) <= 6 and abs(at_[1][1][0] - 150) <= 3
                             and abs(at_[1][1][1] - 405) <= 3 and gone_ and left_ == ["FRONT"] and back_ == 2 and not M_.edits))
                # a buttonhole, turned upright in the panel; the strip of parts goes onto two lines in a narrow window
                k_, no_ = M_.add_part(M_.new_part("hole"), "BACK", (120.0, 300.0))
                w_.update()
                shown_ = bool(w_.panel.trow.winfo_manager())
                w_.panel.vturn.set("90")
                w_.panel.part_typed()
                hole_ = [[round(float(v_)) for v_ in q_] for ab_ in M_.piece("BACK").holes for q_ in ab_]
                for _ in range(2):
                    w_.undo()
                was_, fits_ = dw.geometry(), []
                for size_ in ("1500x850", "1000x650"):
                    dw.geometry(size_)
                    for _ in range(3):
                        root.update()
                        time_.sleep(0.05)
                    f_ = w_.tray.frame
                    fits_.append((len(w_.tray.lines[1].pack_slaves()), all(
                        t_.winfo_ismapped() and t_.winfo_rootx() + t_.winfo_width() <= f_.winfo_rootx() + f_.winfo_width() and
                        t_.winfo_rooty() + t_.winfo_height() <= f_.winfo_rooty() + f_.winfo_height() for t_ in w_.tray.tiles)))
                dw.geometry(was_)
                root.update()
                res_.append(("... a buttonhole on the back, turned upright: %s; every part of the strip in sight in a wide window and a narrow one "
                             "(on its second line: %s)" % (hole_, [n_ for n_, _ in fits_]), no_ is None and shown_ and hole_ == [[120, 291], [120, 309]]
                             and not M_.edits and all(ok_ for _, ok_ in fits_) and fits_[1][0] > 0))
                # the T-shirt's own chest pocket (IMPROVEMENTS.md 47): larger by a corner on the flat front, turned by its knob on the body
                def pull_(cv_, x_, y_, x2_, y2_):
                    for kind_, to_, st_ in (("<ButtonPress-1>", 0.0, 0), ("<B1-Motion>", 0.5, 0x100), ("<B1-Motion>", 1.0, 0x100), ("<ButtonRelease-1>", 1.0, 0x100)):
                        cv_.event_generate(kind_, x=int(round(x_ + (x2_ - x_) * to_)), y=int(round(y_ + (y2_ - y_) * to_)), state=st_)
                        root.update()
                M_.set_option("chest_pocket", True)
                w_.update()
                b_.fit()
                c_ = M_.mark_frame(M_.piece("FRONT"), "CHEST POCKET").mean(axis=0)
                pull_(b_.cv, b_.SX(c_[0]), b_.SY(c_[1]), b_.SX(c_[0]), b_.SY(c_[1]))
                own0_ = M_.shape(M_.sel)
                grip_ = next(g_ for g_ in M_.grips(M_.sel, w_.scale / b_.z) if (g_["do"], g_["x"], g_["y"]) == ("size", 1, 1))
                gx_, gy_ = b_.flat([grip_["at"]], M_.pos["FRONT"])
                pull_(b_.cv, gx_, gy_, gx_ + 20 * b_.z, gy_ - 15 * b_.z)
                own1_ = M_.shape(M_.sel)
                pane_.look("Front")
                t0_ = time_.time()
                while time_.time() - t0_ < 30 and not (pane_.cloth.state == "settled" and pane_.cloth.id == w_.body.id):
                    root.update()
                    time_.sleep(0.01)
                pane_.draw()
                w_.body.refresh()
                root.update()
                wh_ = pane_.cv.winfo_width(), pane_.cv.winfo_height()
                spot_ = lambda X_: pane_.cam.project(X_, *wh_)[0][0]
                knobs_ = [h_ for h_ in pane_.handles if h_["kind"] == "knob" and w_.body.handle_at(*spot_(h_["at"])) is h_]
                if knobs_:
                    (kx_, ky_), s_ = spot_(knobs_[0]["at"]), M_.shape(M_.sel)
                    mid_ = pane_.cloth.on_body(*pane_.cloth.from_draft("FRONT", [dz_.parts.put(s_, s_["at"], [[0, s_["h"] / 2]])[0]], knobs_[0]["worn"])[knobs_[0]["copy"]])[0][0]
                    mx_, my_ = spot_(mid_)
                    pull_(pane_.cv, kx_, ky_, mx_ + (kx_ - mx_) * 0.94 - (ky_ - my_) * 0.342, my_ + (ky_ - my_) * 0.94 + (kx_ - mx_) * 0.342)
                own2_ = M_.shape(M_.sel)
                for _ in range(3):
                    w_.undo()
                size_ = lambda s_: "%.0f x %.0f mm at %.0f degrees" % (s_["w"], s_["h"], s_["rot"])
                res_.append(("... its own chest pocket %s, a corner pulled on the flat front: %s, its knob pulled round by 20 degrees on the body: %s" % (
                    size_(own0_), size_(own1_), size_(own2_)), abs(own1_["w"] - own0_["w"] - 20) <= 3 and abs(own1_["h"] - own0_["h"] + 15) <= 3
                    and len(knobs_) > 0 and 12 <= own2_["rot"] <= 30 and abs(own2_["w"] - own1_["w"]) < 0.1 and not M_.edits))
                # sleeves and linings from the strip, on either view; a piece dragged onto the strip or off the body comes off (49)
                step_("details by hand")

                def give_(detail_, cv_):
                    root.update()                             # (the strip may have been filled anew)
                    t_ = next(t_ for t_ in w_.tray.extra if t_.detail == detail_)
                    t_.event_generate("<ButtonPress-1>", x=3, y=3)
                    x_, y_ = next((x_, y_) for y_ in range(30, cv_.winfo_height() - 20, 12) for x_ in range(20, cv_.winfo_width() - 20, 12)
                                  if w_.spot_on(cv_.winfo_rootx() + x_, cv_.winfo_rooty() + y_) is not None)
                    w_.tray.over(cv_.winfo_rootx() + x_, cv_.winfo_rooty() + y_)
                    w_.tray.drop()
                    root.update()

                def settled_():
                    t_ = time_.time()
                    while time_.time() - t_ < 40 and not (pane_.cloth is not None and pane_.cloth.key == M_.key and pane_.cloth.state == "settled" and
                                                          pane_.cloth.id == w_.body.id):
                        root.update()
                        time_.sleep(0.01)
                    pane_.draw()
                    root.update()
                def middle_(name_):                           # where one takes hold of a piece to move it
                    x0_, x1_, y0_, y1_ = M_.piece(name_).bbox
                    return np_.array([(x0_ + x1_) / 2, (y0_ + y1_) / 2]) + M_.pos[name_]
                opts0_, offers_ = dict(M_.options), [t_.detail for t_ in w_.tray.extra]
                give_(("sleeves", "long"), b_.cv)
                give_(("lining", "full"), pane_.cv)
                b_.fit()
                got1_ = (M_.options["sleeves"], M_.options["lining"], [t_.detail for t_ in w_.tray.extra])
                c_ = middle_("SLEEVE LINING")
                f_ = w_.tray.frame
                pull_(b_.cv, b_.SX(c_[0]), b_.SY(c_[1]), 60, f_.winfo_rooty() + 12 - b_.cv.winfo_rooty())
                got2_ = (M_.options["sleeves"], M_.options["lining"])
                c_ = middle_("SLEEVE")
                pull_(b_.cv, b_.SX(c_[0]), b_.SY(c_[1]), 60, f_.winfo_rooty() + 12 - b_.cv.winfo_rooty())
                bare_ = (M_.options["sleeves"], M_.piece("SLEEVE") is None, ("sleeves", "short") in [t_.detail for t_ in w_.tray.extra])
                b_.fit()
                settled_()
                shot_(dw, "design no sleeves")
                c_ = middle_("ARMHOLE BAND")
                was_ = np_.array(M_.pos["ARMHOLE BAND"])
                pull_(b_.cv, b_.SX(c_[0]), b_.SY(c_[1]), 60, f_.winfo_rooty() + 12 - b_.cv.winfo_rooty())
                stays_ = np_.allclose(M_.pos["ARMHOLE BAND"], was_) and M_.options["sleeves"] == "none"
                while M_.undo:
                    w_.undo()
                back_ = M_.options == opts0_
                give_(("neck", "v"), pane_.cv)                # another neckline: its band and the body follow, the tile that puts the old one back is there
                settled_()
                vee_ = (M_.options["neck"], "cf end" in M_.piece("NECKBAND").edges, ("neck", "crew") in [t_.detail for t_ in w_.tray.extra], bool(pane_.cloth.problems))
                b_.fit()
                shot_(dw, "design v neck")
                while M_.undo:
                    w_.undo()
                vee_ += (M_.options["neck"],)
                w_.show_garment("vest")
                settled_()
                hits_ = [(x_, y_) for y_ in range(6, pane_.cv.winfo_height() - 6, 5) for x_ in range(6, pane_.cv.winfo_width() - 6, 5)
                         for h_ in [pane_.at(x_, y_)] if h_ is not None and w_.body.place(h_)[0] == "STAND COLLAR"]
                for x_, y_ in sorted(hits_, key=lambda q_: abs(q_[0] - np_.mean([p_[0] for p_ in hits_])) + abs(q_[1] - np_.mean([p_[1] for p_ in hits_]))):
                    pull_(pane_.cv, x_, y_, 8, pane_.cv.winfo_height() - 8)
                    if M_.options["collar"] == "none":
                        break
                    while M_.undo:                            # (its edge was taken there, not its inside)
                        w_.undo()
                got3_ = M_.options["collar"]
                shot_(dw, "design strip")
                while M_.undo:
                    w_.undo()
                # what lies behind the cloth: seen, named and taken off (3D-13 g)
                w_.panel.change("lining", "body")
                root.update()
                settled_()
                outside_ = list(pane_.left_out)
                pane_.set_mode("inside")
                pane_.draw()
                root.update()
                shot_(dw, "design inside")
                seen_ = {}
                for y_ in range(6, pane_.cv.winfo_height() - 6, 9):
                    for x_ in range(6, pane_.cv.winfo_width() - 6, 9):
                        h_ = pane_.at(x_, y_)
                        if h_ is not None:
                            seen_.setdefault(w_.body.place(h_)[0], []).append((x_, y_))
                half_ = [q_ for q_ in seen_.get("FRONT LINING", [(5, 5)]) if q_[0] < pane_.cv.winfo_width() / 2] or [(5, 5)]      # one half, its middle
                x_, y_ = min(half_, key=lambda q_: np_.hypot(*(np_.array(q_) - np_.mean(half_, axis=0))))
                w_.body.hover(pane_.at(x_, y_), types.SimpleNamespace(x=x_, y=y_, state=0))
                told_ = w_.bar.cget("text")
                pull_(pane_.cv, x_, y_, 8, pane_.cv.winfo_height() - 8)
                res_.append(("... Inside shows %s (outside: not shown, %s); \"%s\"; dragged off the body the lining is %s" % (
                    ", ".join(sorted(seen_)), "; ".join(outside_), told_[:60], M_.options["lining"]),
                    {"FRONT LINING", "FRONT FACING"} <= set(seen_) and any("press Inside" in q_ for q_ in outside_) and "behind the front" in told_ and M_.options["lining"] == "none"))
                pane_.set_mode("fabric")
                while M_.undo:
                    w_.undo()
                w_.show_garment("tee")
                settled_()
                res_.append(("... from the strip: long sleeves put on on the board, a lining on the body (%s), the strip offers what is not on; the sleeve's lining "
                             "dragged onto the strip leaves %s, the sleeve after it %s sleeves, and then the armhole's band goes back to its place; the vest's collar "
                             "dragged off the body: %s" % (got1_[:2], got2_, bare_[0], got3_),
                             got1_[:2] == ("long", "full") and ("sleeves", "long") in offers_ and ("sleeves", "long") not in got1_[2] and ("sleeves", "short") in got1_[2]
                             and got2_ == ("long", "body") and bare_ == ("none", True, True) and stays_ and back_ and len(hits_) > 0 and got3_ == "none" and M_.key == "tee" and not M_.dirty))
                res_.append(("... a V-neck dropped on the body: its band is mitred and it hangs without trouble, the crew neck is offered instead, Undo puts it back (%s)" % (vee_,),
                             vee_ == ("v", True, True, False, "crew")))
                # every name on the board clear of the notches' letters and of the other names, and in view; every piece can be taken hold of,
                # not only its edges or those beside it (on a small screen too: tools/ui_selftest.py); the panel's words in full
                full_, muddle_, stuck_ = [], [], []
                dn_ = dz_.open_designer(root, person_path(person.get()), key="tee", save=lambda *a_: None, live=False)      # (a window that sews none of them)
                t_, bn_, Mn_ = time_.time(), dn_.window.board, dn_.model
                while time_.time() - t_ < 0.5:                # (its divider finds its place)
                    root.update()
                    time_.sleep(0.01)
                for g_ in ("shirt", "jeans", "sweatshirt", "sport_coat", "pants", "shorts", "jacket", "blouse", "hoodie"):
                    dn_.window.show_garment(g_)
                    root.update()
                    bn_.fit()
                    root.update()
                    names_ = bn_.cv.find_withtag("name")
                    boxes_ = [(bn_.cv.itemcget(i_, "text"), bn_.cv.bbox(i_)) for i_ in bn_.cv.find_all() if bn_.cv.type(i_) == "text"
                              and (i_ in names_ or len(bn_.cv.itemcget(i_, "text")) <= 2)]
                    full_.append(len(names_) == len(Mn_.G.pieces))
                    muddle_ += [(g_, p_[0], q_[0]) for n_, p_ in enumerate(boxes_) for q_ in boxes_[n_ + 1:] if len(p_[0] + q_[0]) > 4
                                and p_[1][0] < q_[1][2] and q_[1][0] < p_[1][2] and p_[1][1] < q_[1][3] and q_[1][1] < p_[1][3]]
                    muddle_ += [(g_, t_, "cut off") for t_, q_ in boxes_ if q_[0] < 0 or q_[1] < 0 or q_[2] > bn_.cv.winfo_width() or q_[3] > bn_.cv.winfo_height()]
                    for p_ in Mn_.G.pieces:
                        (x0_, x1_, y0_, y1_), o_ = p_.bbox, Mn_.pos[p_.name]
                        x0_, x1_, y0_, y1_ = (int(round(v_)) for v_ in (bn_.SX(x0_ + o_[0]), bn_.SX(x1_ + o_[0]), bn_.SY(y0_ + o_[1]), bn_.SY(y1_ + o_[1])))
                        if not any((bn_.piece_at(bn_.WX(x_), bn_.WY(y_)) or (None,))[0] is p_ and bn_.edge_at(x_, y_) is None and Mn_.mark_at(bn_.WX(x_), bn_.WY(y_)) is None
                                   for y_ in range(y0_, y1_ + 1, max(1, (y1_ - y0_) // 24)) for x_ in range(x0_, x1_ + 1, max(1, (x1_ - x0_) // 24))):
                            stuck_.append((g_, p_.ref))
                    shot_(dn_, "design board " + g_)
                dn_.destroy()
                w_.show_garment("vest")
                w_.status("about the coat")
                w_.show_garment("tee")
                root.update()
                stale_ = "coat" in w_.bar.cget("text")
                rows_ = [w_.panel.frame]
                for q_ in rows_:
                    rows_ += q_.winfo_children()
                short_ = [q_.cget("text") for q_ in rows_ if q_.winfo_class() in ("TRadiobutton", "TButton") and q_.winfo_ismapped() and q_.winfo_width() < q_.winfo_reqwidth()]
                short_ += ["the version"] if w_.panel.vbox.winfo_width() < w_.panel.vbox.winfo_reqwidth() else []
                res_.append(("... every piece's name on the board is in view and clear of letters and other names %s, every piece can be taken hold of %s, and the panel's "
                             "choices are written in full %s" % (muddle_[:3], stuck_[:3], short_), all(full_) and not muddle_ and not stuck_ and not short_ and not stale_))
                w_.tab("sketch")
                proc_ = w_.body.worker.process
                dw.destroy()
                root.update()
                res_.append(("... closing it ends its process and remembers how it was (%s)" % kept_, not proc_.is_alive() and kept_.get("view") == "sketch"
                             and 0.15 < kept_.get("split", 0) < 0.85))
            if "form" in parts_:
                step_("shrinkage and saved fabrics")
                # shrinkage and saved fabrics on the Make page (IMPROVEMENTS.md 26)
                sq_ = square_test()
                sq_.vals["along"].set("240")
                sq_.vals["across"].set("247.5")
                sq_.ok()
                got_sq = shrink.get()
                width.set("60in")
                nap.set(True)
                save_fabric_as("Test denim")
                width.set("")
                nap.set(False)
                shrink.set("")
                pick_fabric("Test denim")
                res_.append(("Make page: a washed test square gives the shrinkage (%s); a fabric saved under a name "
                             "fills the fabric fields again (%s, nap %s, shrinkage %s)" % (got_sq, width.get(), nap.get(),
                                                                                           shrink.get()),
                             got_sq == "4x1" and width.get() == "60in" and nap.get() and shrink.get() == "4x1"
                             and "Test denim" in fab_box.cget("values") and option_values()["shrink"] == "4x1"))
                cd_ = cloth_test()                                     # how it hangs (3D-12)
                said_, real_err = [], messagebox.showerror
                messagebox.showerror = lambda *a__, **k__: said_.append(a__[1])
                cd_.vals["weight"].set("900")
                cd_.ok()
                messagebox.showerror = real_err
                still_ = cd_.winfo_exists()
                shot_(cd_, "fabric test")
                for k__, v__ in (("weight", "3,8"), ("overhang", "85")):
                    cd_.vals[k__].set(v__)
                cd_.ok()
                kept_f = fabric_get(settings, "Test denim")
                fab_box.set(NONE_FAB)
                tested.update(weight="", overhang="")
                pick_fabric("Test denim")
                res_.append(("... how it hangs, from tests at the kitchen table: 900 g a square is refused (%s), 3,8 g and 85 mm are kept with it (%s)" % (said_, tested),
                             len(said_) == 1 and "0.3 to 12" in said_[0] and still_ and not cd_.winfo_exists() and kept_f["weight"] == "3,8" and tested["overhang"] == "85" == kept_f["overhang"]
                             and kept_f["width"] == "60in"))
                delete_fabric()
                width.set("")
                nap.set(False)
                shrink.set("")
                tested.update({k__: "" for k__ in tested})
                step_("several sizes in one PDF")
                real_open_, shown_ = open_path, []
                globals()["open_path"] = shown_.append
                try:
                    sw_ = do_sizes()
                    sw_.vkey.set(GLABEL["tee"])
                    sw_.vkind.set("men")
                    sw_.table()
                    ticked_ = [n_ for n_, v_ in sw_.vsize.items() if v_.get()]
                    for v_ in sw_.vsize.values():
                        v_.set(False)
                    sw_.make()
                    none_ = sw_.note.cget("text")
                    sw_.vsize["M"].set(True)
                    sw_.vsize["XL"].set(True)
                    sw_.vpaper.set("One large sheet (copy shop, projector)")
                    sw_.make()
                    till_ = time.time() + 60
                    while busy["on"] and time.time() < till_:
                        root.update()
                        time.sleep(0.02)
                    root.update()
                    shot_(sw_.win, "sizes")
                    import pdfpattern as pp_
                    lay_ = [n_ for n_, on_ in pp_.layers(sw_.path) if on_] if sw_.path else []
                    said_ = sw_.note.cget("text")
                    sw_.win.destroy()
                finally:
                    globals()["open_path"] = real_open_
                res_.append(("several sizes in one PDF: none chosen is refused (%s); two make a layer each (%s) and the file opens (%s)" % (none_, lay_, said_),
                             ticked_ == ["M", "L", "XL", "XXL"] and none_ == "Choose at least one size." and lay_ == ["Size M", "Size XL"]
                             and [os.path.basename(p_) for p_ in shown_] == ["tee_M-XL_sheet.pdf"]))
            if "outfit" in parts_:
                step_("outfit page")
                import tempfile
                import types

                import numpy as np_

                import design as design_
                import fit as fit__
                import needs as needs_
                from outfit_page import USUAL as USUAL_CLOTH
                import view3d as v3_
                opened_, real_open = [], globals()["open_path"]
                globals()["open_path"] = opened_.append
                show("outfit")
                pg = outfit["page"]

                def till(done, limit=90):
                    """Waits for it, so long for every garment that is sewn meanwhile: a computer with few cores sews them one after the other."""
                    t0_, n_ = time.time(), len(pg.dresser.done)
                    while not done() and time.time() - t0_ < limit:
                        root.update()
                        time.sleep(0.02)
                        if len(pg.dresser.done) > n_:
                            t0_, n_ = time.time(), len(pg.dresser.done)
                    return done()

                def on_():
                    """What is worn is what the body shows (something that was taken off again may still be sewn)."""
                    c_ = pg.pane.cloth
                    return pg.shown and [x_.partition(":")[0] for x_ in pg.shown[0]] == [g_ for g_, _ in pg.worn] and pg.last is not None and (
                        ({p_["name"] for p_ in c_.panels} if c_ else set()) == {g_ for g_, _ in pg.worn})

                def dressed_():
                    return not pg.dresser.working() and on_()

                def mouse_(w_, how, x_, y_):
                    ev_ = types.SimpleNamespace(x=x_, y=y_, x_root=w_.winfo_rootx() + x_, y_root=w_.winfo_rooty() + y_, widget=w_, state=0, num=1)
                    return ev_ if how is None else w_.event_generate(how, x=x_, y=y_, rootx=ev_.x_root, rooty=ev_.y_root)

                def spot_(key):
                    """The middle of what is seen of a garment."""
                    cv_ = pg.pane.cv
                    pg.pane.draw()
                    got_ = [(x_, y_) for y_ in range(4, cv_.winfo_height(), 8) for x_ in range(4, cv_.winfo_width(), 8)
                            for h_ in [pg.pane.at(x_, y_)] if h_ is not None and pg.under(h_) == key]
                    return min(got_, key=lambda q_: abs(q_[0] - sum(g_[0] for g_ in got_) / len(got_)) + abs(q_[1] - sum(g_[1] for g_ in got_) / len(got_))) if got_ else None
                women_ = "shirt" if needs_.missing(load_person(person.get()), "blouse") else "blouse"
                body_ = till(lambda: pg.pane.body is not None, 30)
                cv_ = pg.pane.cv
                f_ = pg.tiles["skirt"][0]                              # dragged from the rail onto the body
                a_, b_ = mouse_(f_, None, 20, 20), mouse_(cv_, None, cv_.winfo_width() // 2, cv_.winfo_height() // 2)
                f_.event_generate("<ButtonPress-1>", x=20, y=20, rootx=a_.x_root, rooty=a_.y_root)
                for t_ in (0.3, 0.7, 1.0):
                    X_, Y_ = int(a_.x_root + (b_.x_root - a_.x_root) * t_), int(a_.y_root + (b_.y_root - a_.y_root) * t_)
                    f_.event_generate("<B1-Motion>", x=X_ - f_.winfo_rootx(), y=Y_ - f_.winfo_rooty(), rootx=X_, rooty=Y_)
                    root.update()
                held_ = pg.ghost.winfo_ismapped(), pg.said.cget("text")
                f_.event_generate("<ButtonRelease-1>", x=b_.x_root - f_.winfo_rootx(), y=b_.y_root - f_.winfo_rooty(), rootx=b_.x_root, rooty=b_.y_root)
                g_ = pg.tiles[women_][0]                               # the next ones by a click
                for w__ in (g_, pg.tiles["jacket"][0]):
                    mouse_(w__, "<ButtonPress-1>", 20, 20)
                    mouse_(w__, "<ButtonRelease-1>", 20, 20)
                t0_ = time.time()
                all_ = till(dressed_)
                took_ = time.time() - t0_
                shot_(root, "outfit")
                res_.append(("Outfit: the body of %s, a skirt dragged onto it, a %s and a jacket clicked on (%s; \"%s\"), all sewn after %.0f s" % (
                    person.get(), women_, [k_ for k_, _ in pg.worn], held_[1], took_), bool(body_ and all_ and held_[0] and "skirt on" in held_[1] and [
                        k_ for k_, _ in pg.worn] == ["skirt", women_, "jacket"] and load_person(person.get())["outfits"]["on"] == pg.worn)))
                step_("outfit: a tested fabric")
                first_, usual_ = pg.last, pg.last[0]["pos"].copy()     # the skirt in a fabric that was tested (3D-12)
                none_ = pg.rows["skirt"][2] is None
                fabric_save(settings, "Test canvas", dict(weight="4", overhang="95"))
                pg.refresh()
                pg.rows["skirt"][2].set("Test canvas")
                pg.rows["skirt"][2].event_generate("<<ComboboxSelected>>")
                root.update()
                sewn_ = bool(pg.dresser.working()) and till(lambda: dressed_() and pg.last is not first_)
                shot_(root, "outfit canvas")
                now_ = pg.last[0]["pos"]
                far_ = float(np_.linalg.norm(now_ - usual_, axis=1).max()) if len(now_) == len(usual_) else -1.0
                in_ = (load_person(person.get()).get("cloth") or {}).get("skirt")
                pat_ = fit__.measurement_code(design_.stamp_cfg(load_person(person.get()), "skirt")) == fit__.measurement_code(design_.stamp_cfg(dict(load_person(person.get()), cloth={}), "skirt"))
                label_ = pg.rows["skirt"][2].get()
                pg.sew_from("skirt", USUAL_CLOTH)
                fabric_delete(settings, "Test canvas")
                pg.refresh()
                res_.append(("... the skirt sewn from a saved fabric that was tested (%s) is sewn anew and hangs otherwise (by up to %.0f mm); the pattern stays the same; back in its usual cloth" % (
                    label_, far_), bool(none_ and sewn_ and far_ > 10 and in_ and in_["name"] == "Test canvas" and pat_ and label_ == "in Test canvas" and "skirt" not in (
                        load_person(person.get()).get("cloth") or {}) and pg.rows["skirt"][2] is None and till(dressed_))))
                step_("outfit: jeans, and the saved outfit again")
                pg.keep("Town")
                n0_ = len(pg.dresser.done)
                pg.toggle("jeans")
                instead_ = [k_ for k_, _ in pg.worn], pg.said.cget("text")
                pg.choose("Town")
                back_ = [k_ for k_, _ in pg.worn] == ["skirt", women_, "jacket"]
                again_ = till(on_)                            # (not for the jeans, which are off again)
                res_.append(("... jeans take the skirt's place (%s); the saved outfit is put on again without sewing it anew" % instead_[1],
                             "skirt" not in instead_[0] and "instead of the" in instead_[1] and back_ and again_ and pg.pick.get() == "Town" and n0_ == 4))
                step_("outfit: the jacket's details, and off")
                x_, y_ = spot_("jacket")
                pg.pane.on_double(pg.pane.at(x_, y_), None)
                root.update()
                dw_ = designs.get(person.get())
                key_ = dw_ is not None and dw_.winfo_exists() and dw_.window.M.key
                if key_:
                    dw_.window.close()
                x_, y_ = spot_("jacket")
                mouse_(cv_, "<ButtonPress-1>", x_, y_)
                for t_ in (0.4, 1.0):
                    mouse_(cv_, "<B1-Motion>", int(x_ + (8 - x_) * t_), int(y_ + (cv_.winfo_height() - 8 - y_) * t_))
                    root.update()
                mouse_(cv_, "<ButtonRelease-1>", 8, cv_.winfo_height() - 8)
                res_.append(("... a double click opens the jacket's details; dragged off the body it is off (%s)" % pg.said.cget("text"),
                             key_ == "jacket" and [k_ for k_, _ in pg.worn] == ["skirt", women_] and till(on_)))
                step_("outfit: the 3D file")
                glb_ = pg.save_glb(os.path.join(tempfile.mkdtemp(), "o.glb"))
                parts__ = v3_.read_glb(glb_)
                size_ = np_.vstack([q_[1] for q_ in parts__ if q_[0] == GLABEL["skirt"]])
                res_.append(("... saved as a 3D file and read back: %s" % sorted({q_[0].partition(" ")[0] for q_ in parts__}), "body" in {q_[0] for q_ in parts__} and len(size_) > 300 and (
                    np_.abs(np_.ptp(size_, axis=0) - np_.ptp(pg.last[0]["pos"][np_.unique(pg.last[0]["tri"][np_.array([pg.last[0]["panels"][i_]["name"] == "skirt" for i_ in pg.last[0]["piece"][
                        pg.last[0]["tri"][:, 0]]])])], axis=0)).max() < 0.1)))
                data_ = load_person(person.get())
                keep_ = {k_: data_[k_] for k_ in ("sleeve",) if k_ in data_}
                part_ = {k_: v_ for k_, v_ in data_.items() if k_ not in keep_}
                real_load, pg.load = pg.load, lambda: part_
                pg.refresh()
                res_.append(("... a measurement that is not there is worked out and named (%s)" % pg.about.cget("text").partition(".")[0],
                             fit__.LABEL["sleeve"].lower() in pg.about.cget("text") and pg.cfg.get("sleeve")))
                pg.load = real_load
                pg.refresh()
                till(dressed_)
                asked_, real_ask = [], messagebox.askyesnocancel
                messagebox.askyesnocancel = lambda *a__, **k__: (asked_.append(a__), False)[1]
                step_("outfit: all its patterns")
                pg.make.invoke()
                till(lambda: not busy["on"], 170)
                messagebox.askyesnocancel = real_ask
                ask_btns = [w__.cget("text") for r_ in results.winfo_children() for c_ in r_.winfo_children() for t_ in c_.winfo_children() for w__ in t_.winfo_children() if isinstance(w__, ttk.Button)]
                shot_(root, "outfit made")
                lst_ = open(list_path(person.get()), encoding="utf-8").read() if os.path.exists(list_path(person.get())) else ""
                pdfs_ = [k_ for k_, _ in pg.worn if os.path.exists(os.path.join(out_dir(), *design_.folder(load_person(person.get()), k_).split("/"), "print", "%s_%s.pdf" % (k_, paper.get())))]
                res_.append(("... all its patterns with one button (%s) and one shopping list (%d lines of cloth)" % (pdfs_, lst_.count("<tr>") - 1),
                             page.get() == "make" and pdfs_ == ["skirt", women_] and "Shopping list" in ask_btns and GLABEL["skirt"] in lst_ and GLABEL[women_] in lst_ and lst_.count("<tr>") >= 3))
                # printing: a test page first, then only the tile pages needed again; neither
                # changes the print baseline (only "did you print it?" does)
                import paper as paper__

                def buttons_(w_):
                    out_ = []
                    for c_ in w_.winfo_children():
                        if isinstance(c_, ttk.Button):
                            out_.append(c_)
                        out_ += buttons_(c_)
                    return out_
                bmap_ = {w_.cget("text"): w_ for w_ in buttons_(results)}
                k0_ = pdfs_[0]
                pdf0_ = os.path.join(out_dir(), *design_.folder(load_person(person.get()), k0_).split("/"),
                                     "print", "%s_%s.pdf" % (k0_, paper.get()))
                before_ = paper__.read_json(paper__.printed_path(pdf0_))
                bmap_["Test page"].invoke()
                test_ok_ = bool(opened_) and opened_[-1].endswith("_testpage.pdf") and os.path.exists(opened_[-1])
                bmap_["Reprint pages"].invoke()
                dw_ = [w_ for w_ in root.winfo_children() if isinstance(w_, tk.Toplevel)
                       and w_.title() == "Reprint pages"][-1]
                first_ = sorted(paper__.page_ids(pdf0_))[0]
                dw_.var.set(first_)
                dw_.ok()
                rep_ok_ = bool(opened_) and opened_[-1].endswith("_reprint_%s.pdf" % first_) \
                    and list(paper__.page_ids(opened_[-1])) == [first_] \
                    and paper__.read_json(paper__.printed_path(pdf0_)) == before_
                res_.append(("... a test page and page %s alone are printed, without changing the print baseline" % first_,
                              test_ok_ and rep_ok_))
                show("outfit")
                do_list([list(q_) for q_ in pg.worn])
                till(lambda: not busy["on"], 60)
                res_.append(("... the shopping list alone opens", opened_[-1:] == [list_path(person.get())]))
                pg.close()
                globals()["open_path"] = real_open
            if "projector" in parts_:
                step_("mat calibration")
                # the picture's width typed in cm or in inches: the same light on the floor (40)
                aim.set("straight")
                v_, b_ = proj_boxes["span_mm"][0]
                was_, spans_ = v_.get(), []
                for u_, t_ in (("in", "50"), ("cm", "127"), ("in", "127 cm")):
                    unit.set(u_)
                    v_.set(t_)
                    spans_.append(geom_args(1920, 1080))
                v_.set(was_)
                aim.set("corners")
                for (cv_, _), t_ in zip(proj_boxes["corners_mm"], ("-1/2", "0", "10", "0", "10 1/2", "7.5", "0", "7.5")):
                    cv_.set(t_)
                res_.append(("the picture 50 in wide, 127 cm wide: %s; a corner left of the origin %s" % (spans_, geom_args(1920, 1080)[1]),
                             spans_ == [["--span", "1270.0"]] * 3 and geom_args(1920, 1080)[1].startswith("-12.7,0.0 254.0,0.0 266.7,190.5")))
                # the projector page (IMPROVEMENTS.md 13): calibrate on a mat, then the live view
                import keystone as ks_
                aim.set("mat")
                root.update_idletasks()
                res_.append(("the cutting-mat aiming shows its panel", mat_f.winfo_manager() == "pack"))
                i_, w_, h_ = screen_params()
                p_ = mat_calib_path(w_, h_)
                if os.path.exists(p_):
                    os.remove(p_)
                try:
                    geom_args(w_, h_)
                    refused = False
                except ValueError:
                    refused = True
                got_q = {}
                mc = ks_.MatCal(mons[i_][:4], (w_, h_), ks_.parse_mat("24x18in"), p_, parent=root,
                                on_done=lambda q: got_q.update(q=q))
                mc.move(1, 0, True)
                mc.next_corner()
                mc.move(0, 1, False)
                mc.save()
                g_ = geom_args(w_, h_)
                q_ = quad_of(g_, w_, h_)
                res_.append(("mat calibration in the app: refused before it is done, then saved and used (%s)"
                             % os.path.basename(p_), refused and got_q.get("q") is not None and g_[0] == "--calib"
                             and ks_.signed_area(q_) < 0))
                step_("live viewer")
                items_ = layout_items("vest", person.get(), dict(width="", nap=False, repeat="", uneven=False))
                model = ks_.LiveModel(items_, q_, w_, h_)
                said = []
                v_ = ks_.Viewer(None, mons[i_][:4], parent=root, live=model, status=said.append)
                for fn_, a_ in ((model.go, (1,)), (model.turn, ()), (model.flip, ()), (model.pan, (50, 0)),
                                (model.heavier, (1,))):
                    v_.act(fn_, *a_)
                    root.update()          # (as between two keys: Windows closes a window that does not answer for long)
                v_.next_style()
                root.update()
                ok_live = (v_.label.image is not None and model.rot == 1 and model.mirror and len(said) >= 6
                           and "cutting layout" in said[-1])
                at_, on_ = (model.i, model.k, tuple(model.at)), ks_._AWAKE["windows"]
                v_.act(model.check)
                lit_ = model.gauge and "square is" in said[-1]
                root.update()
                v_.act(model.check)
                ok_check = lit_ and not model.gauge and at_ == (model.i, model.k, tuple(model.at)) and on_ == 1
                v_.close()
                try:                                                # (a picture that cannot be read: no black window stays, nor the screens on)
                    ks_.Viewer([os.path.join(out_dir(), "none.png")], mons[i_][:4], parent=root)
                    ok_check = False
                except OSError:
                    ok_check &= ks_._AWAKE["windows"] == 0 and not any(isinstance(c_, tk.Toplevel) for c_ in root.winfo_children())
                res_.append(("G shows the square and the marks and hides them again at the same place; the screens are kept on while the viewer is open, "
                             "and no longer after it, nor after an error", ok_check))
                step_("a phone as remote control")
                import http.client
                import threading
                phone["at"] = "127.0.0.1"                              # (this computer only: nothing is opened to the network by a test)
                phone["on"].set(True)
                do_phone()
                r_, got_r = phone["remote"], []

                def phone_(path_, body_, key_=""):
                    c_ = http.client.HTTPConnection("127.0.0.1", r_.port, timeout=5)
                    c_.request("POST", path_, json.dumps(body_), {"Content-Type": "application/json", "Cookie": key_})
                    a_ = c_.getresponse()
                    a_.read()
                    return (a_.getheader("Set-Cookie") or "").split(";")[0]
                model = ks_.LiveModel(items_, q_, w_, h_)
                phone["viewer"] = ks_.Viewer(None, mons[i_][:4], parent=root, live=model, status=shown, on_close=lambda: phone.update(viewer=None))

                def hand_(code_=r_.code):
                    k_ = phone_("/enter", {"code": code_})
                    for b_ in ("next", "turn", "thicker", "blank"):
                        phone_("/press", {"button": b_}, k_)
                    got_r.append(k_)
                t_ = threading.Thread(target=hand_, daemon=True)
                t_.start()
                import time as time_r
                t0_ = time_r.time()
                while time_r.time() - t0_ < 20 and not (got_r and phone["viewer"].blank):
                    root.update()
                    time_r.sleep(0.01)
                did_ = model.rot, model.weight, phone["viewer"].blank, "is connected" in phone_line.cget("text"), "Space" not in r_.words
                phone["viewer"].close()
                phone["on"].set(False)
                do_phone()
                res_.append(("a phone as the projector's remote control: its buttons turn the piece, thicken the lines and switch the light off %s; switched off, it is gone" % (did_,),
                             did_ == (1, 1, True, True, True) and phone["viewer"] is None and phone["remote"] is None and not phone_line.winfo_ismapped()))
                aim.set("straight")
                res_.append(("the live viewer shows the vest's cutting layout in the app: next part, turn, mirror, "
                             "move, line weight, room light (%d layouts)" % len(items_), ok_live))
                step_("PDF pattern")
                # a bought PDF pattern (IMPROVEMENTS.md 25): its layers in the dialog, one size shown live
                import tempfile
                import pdfpattern
                pdf_ = os.path.join(tempfile.mkdtemp(), "bought pattern.pdf")
                pdfpattern._test_pdf(pdf_)
                got_ = {}
                dw_ = pdf_dialog(pdf_, lambda show, pages: got_.update(show=show, pages=pages))
                n_boxes = len(dw_.vars)
                dw_.vars["Size 10"].set(False)
                dw_.pages.set("1")
                dw_.ok()
                items_ = ks_.live_items([pdf_], show=got_.get("show"), pages="1")
                model = ks_.LiveModel(items_, q_, w_, h_)
                said = []
                v_ = ks_.Viewer(None, mons[i_][:4], parent=root, live=model, status=said.append)
                v_.act(model.turn)
                ok_pdf = (n_boxes == 2 and got_.get("show") == ["Size 12"] and got_.get("pages") == [0]
                          and len(items_) == 1 and "Size 12" in items_[0][3] and v_.label.image is not None)
                v_.close()
                res_.append(("a PDF pattern in the app: its two layers listed, one size chosen, shown live (%s)"
                             % (items_[0][3] if items_ else "nothing"), ok_pdf))
                # a print-at-home PDF (60): the dialog offers to join its pages; the sheet is saved and shown as one
                step_("print-at-home PDF")
                import pdfjoin_selftest as pj_
                home_ = os.path.join(tempfile.mkdtemp(), "home.pdf")
                sheet_ = ([([[20, 30], [330, 60], [300, 420], [40, 380], [20, 30]], 1.2), ([[60, 60], [280, 90], [250, 380]], 0.5), ([[30, 200], [320, 250]], 0.5)], (350, 440))
                pj_.cut_up(home_, sheet_, covers=1)
                from tkinter import filedialog as fd_
                shown_j, real_live, real_ask = [], ks_.Viewer, fd_.asksaveasfilename

                class JoinedViewer:
                    def __init__(self, files, rect, live=None, **kw):
                        shown_j.append(live)
                ks_.Viewer = JoinedViewer
                try:
                    dw_ = do_pdf(home_)
                    jw_ = dw_.join().wait()
                    lies_ = dict(jw_.P.cells)
                    jw_.vcols.set("1")
                    jw_.changed()
                    jw_.wait()
                    wrong_ = jw_.P.cols == 1 and "CHECK" in jw_.notes.get("1.0", "end")
                    jw_.again()
                    out_j = home_[:-4] + " joined.pdf"
                    fd_.asksaveasfilename = lambda **kw: out_j
                    jw_.buttons[1].invoke()
                    size_ = pdfpattern.page_sizes(out_j)
                    jw_.buttons[0].invoke()
                    t0_ = time.time()
                    while not shown_j and time.time() - t0_ < 30:
                        root.update()
                        time.sleep(0.02)
                finally:
                    ks_.Viewer, fd_.asksaveasfilename = real_live, real_ask
                res_.append(("a print-at-home PDF in the app: its 4 pages joined to one sheet of %.0f x %.0f mm, corrected and put back, saved and shown (%s)" % (
                    *size_[0], shown_j[0].items[0][3] if shown_j else "NOT SHOWN"),
                    lies_ == {(0, 0): 1, (1, 0): 2, (0, 1): 3, (1, 1): 4} and wrong_ and len(size_) == 1 and bool(shown_j) and "4 pages joined" in shown_j[0].items[0][3]))
                step_("the pieces shown are the pieces just built")
                # do_frames reuses a complete build, and rebuilds when the options change:
                # an old piece must never reach the fabric after a design/measurement edit.
                seen_, real_viewer = {}, ks_.Viewer

                class FakeViewer:
                    def __init__(self, files, rect, parent=None, style=None, grab=False, live=None,
                                 status=None, **kw):
                        seen_["live"] = live

                    def close(self):
                        pass
                ks_.Viewer = FakeViewer
                try:
                    def builds_():
                        return {p_: os.path.getmtime(p_) for p_ in glob.glob(
                            os.path.join(out_dir(person.get()), "**", "build.json"), recursive=True)}

                    def until_idle_(limit=90):
                        t0_ = time.time()
                        while busy["on"] and time.time() - t0_ < limit:
                            root.update()
                            time.sleep(0.02)
                        return not busy["on"]

                    old_shrink = shrink.get()
                    do_frames()
                    ok_fresh = until_idle_() and seen_.get("live") is not None
                    first_builds = builds_()
                    do_frames()
                    ok_fresh &= until_idle_() and builds_() == first_builds
                    shrink.set("4")
                    do_frames()
                    ok_fresh &= until_idle_()
                    after_ = builds_()
                    changed_ = [p_ for p_, t_ in after_.items() if t_ != first_builds.get(p_)]
                    ok_fresh &= bool(changed_) and all(
                        json.load(open(p_, encoding="utf-8")).get("shrink") == [4.0, 0.0]
                        for p_ in changed_)
                    shrink.set(old_shrink)
                    do_frames()
                    until_idle_()
                finally:
                    ks_.Viewer = real_viewer
                res_.append(("the projector uses a build made from the choices now: a fresh build is reused, "
                              "4%% shrinkage rebuilds it (%s)" % (changed_ if 'changed_' in locals() else []), ok_fresh))
                step_("an SVG or DXF pattern on the projector")
                # a pattern made elsewhere (IMPROVEMENTS.md 60): nothing is shown before its size is known; a piece can be left out
                import types
                td_ = tempfile.mkdtemp()
                files_ = {"mm.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="300mm" height="200mm" viewBox="0 0 300 200">%s</svg>',
                          "px.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200">%s</svg>'}
                for n_, t_ in files_.items():
                    with open(os.path.join(td_, n_), "w") as f_:
                        f_.write(t_ % '<g id="Cut"><path d="M10 10h100v150h-100z"/><path d="M150 10h100v80h-100z"/></g>')
                iw_ = do_pdf(os.path.join(td_, "px.svg")).wait()
                asks_ = str(iw_.b_ok.cget("state")) == "disabled" and not iw_.chosen()
                iw_.vscale.set(next(k_ for k_ in iw_.scale_names if k_.startswith("72 per inch")))
                iw_.changed()
                iw_.wait()
                asks_ &= len(iw_.chosen()) == 2 and str(iw_.b_ok.cget("state")) == "normal"
                iw_.close()
                seen_.clear()
                ks_.Viewer = FakeViewer
                try:
                    iw_ = do_pdf(os.path.join(td_, "mm.svg")).wait()
                    iw_.draw()
                    x0_, y0_, x1_, y1_ = iw_.boxes[1][1]
                    iw_.click(types.SimpleNamespace(x=(x0_ + x1_) / 2, y=(y0_ + y1_) / 2))
                    words_ = iw_.b_ok.cget("text")
                    iw_.ok()
                    ok_svg = until_idle_() and seen_.get("live") is not None
                finally:
                    ks_.Viewer = real_viewer
                shown_ = [q_[3] for q_ in seen_["live"].items] if ok_svg else []
                res_.append(("a pattern from another program: its size is asked for when it does not say; a piece clicked is left out "
                             "(%s), the other one shown live (%s)" % (words_, shown_), asks_ and ok_svg and words_ == "Show 1 piece" and shown_ == ["mm: PIECE 1"]))
                step_("a pattern drafted from measurements")
                import seamly_selftest as sl_
                sm_ = sl_.put(td_, "skirt.sm2d", sl_.skirt("0.6.8", "new"))
                iw_ = do_pdf(sm_).wait()
                asked_ = [str(iw_.b_ok.cget("state")), iw_.D is None, len(iw_.vmore)]
                iw_.from_person()
                iw_.wait()
                mine_ = person_now()[1]
                wide_ = [d_["seam"] for d_ in iw_.chosen()]
                wide_ = max(p_[0] for p_ in wide_[0]) - min(p_[0] for p_ in wide_[0]) if wide_ else 0
                iw_.from_file(sl_.put(td_, "part.smis", '<vit><unit>cm</unit><body-measurements><m name="hip_circ" value="100"/></body-measurements></vit>'))
                iw_.wait()
                asked_ += [list(iw_.vmore), iw_.D is None]
                iw_.vmore["waist_circ"].set(format_length(720.0, unit.get()))
                iw_.redraft()
                iw_.wait()
                got_ = len(iw_.chosen())
                iw_.close()
                res_.append(("a Seamly pattern in the app: it asks for its measurements, is drafted for the person who is open (%.0f mm wide), and from a file "
                             "with one of them typed (%s)" % (wide_, asked_), asked_ == ["disabled", True, 0, ["waist_circ"], True] and got_ == 1 and
                             abs(wide_ - (mine_["seat"] / 4 + mine_["seat"] / 100 + 60)) < 0.2))
                step_("the pattern library")
                # everything shown so far is in it (61), each as it was set up; one click and it is on the fabric again
                lw_ = open_library()
                lw_.win.update()
                by_ = {q_["title"]: q_ for q_ in lw_.shown}
                kinds_ = {k_: (q_.get("setup") or {}).get("kind") for k_, q_ in by_.items()}
                lw_.pick(by_["home"]["id"])
                lw_.words["licence"].set("for my own use only")
                lw_.words["source"].set("example.com/home")
                lw_.words["tags"].set("summer, knit")
                lw_.keep()
                shot_(lw_.win, "library")
                cut_off_ = lw_.hidden()
                lib_ = [str(lw_.buttons[k_].cget("state")) for k_ in ("show", "board", "open_web", "find")]
                seen_.clear()
                ks_.Viewer = FakeViewer
                try:
                    lw_.act("show")
                    until_idle_()
                    lib_ += [seen_["live"].items[0][3] if seen_.get("live") else "NOT SHOWN"]
                    lw_.vfind.set("knit")
                    lib_ += [[q_["title"] for q_ in lw_.shown]]
                    lw_.vfind.set("")
                    lw_.pick(by_["mm"]["id"])
                    seen_.clear()
                    lw_.act("show")
                    until_idle_()
                    lib_ += [[q_[3] for q_ in seen_["live"].items] if seen_.get("live") else "NOT SHOWN"]
                finally:
                    ks_.Viewer = real_viewer
                left_as_ = {"kind": "pdf", "show": ["Size 12"], "pages": "1"}
                dw_ = pdf_dialog(pdf_, lambda *a_: None, kept=left_as_)
                lib_ += [{k_: v_.get() for k_, v_ in dw_.vars.items()}, dw_.pages.get()]
                dw_.destroy()
                lw_.add(pdf_)
                lib_ += [str(lw_.buttons["show"].cget("state")), len(lw_.shown) - len(by_)]
                os.remove(os.path.join(td_, "mm.svg"))
                lw_.pick(by_["mm"]["id"])
                lib_ += [str(lw_.buttons["show"].cget("state")), str(lw_.buttons["find"].cget("state")), "NOT THERE" in lw_.facts.cget("text")]
                lw_.close()
                res_.append(("the pattern library: what was shown is in it as it was set up (%s), shown again with one click, found by a tag, a file that is gone is said (%s); every button is in sight (%s)" % (
                    kinds_, lib_, cut_off_ or "yes"), not cut_off_ and kinds_ == {"home": "join", "mm": "pieces"} and lib_[:4] == ["normal", "disabled", "normal", "disabled"] and "4 pages joined" in lib_[4] and
                    lib_[5:] == [["home"], ["mm: PIECE 1"], {"Size 10": False, "Size 12": True}, "1", "normal", 1, "disabled", "normal", True]))
            if "3d" in parts_:
                step_("3D view")
                # a T-shirt sewn on this person's form in its own process, the page opened; then Cancel
                opened, real_open = [], globals()["open_path"]
                globals()["open_path"] = opened.append
                picked_ = dict(chosen)

                def until(limit):
                    t0_ = time.time()
                    while busy["on"] and time.time() - t0_ < limit:
                        root.update()
                        time.sleep(0.03)
                    return time.time() - t0_
                try:
                    show("make")
                    for k_ in chosen:
                        chosen[k_] = k_ in ("tee", "vest")
                    root.update()
                    fits_ = sum(w__.winfo_reqwidth() for w__ in (go, preview_btn, see3d_btn, design_btn)) < S(1000) - S(210)
                    do_3d()
                    until(120)
                    ok_, _, got3 = see3d["last"] or (False, None, None)
                    page_ = os.path.join(out_dir(), "3D preview.html")
                    res_.append(("See in 3D: the T-shirt and the vest sewn and shown, the buttons fit "
                                 "(%s)" % ((got3 or {}).get("lines") or (got3, "".join(logbuf)[-400:])),
                                 ok_ and got3.get("shown") == ["tee", "vest"] and opened == [page_] and os.path.exists(page_)
                                 and fits_))
                    do_3d()
                    until(2.5)
                    do_cancel()
                    t_ = until(20)
                    res_.append(("... and Cancel ends it (%.1f s), nothing opened" % t_,
                                 bool(see3d["last"][1]) and t_ < 6 and len(opened) == 1))
                finally:
                    globals()["open_path"] = real_open
                    chosen.update(picked_)
        except Exception as ex:
            res_.append(("no error: %r" % ex, False))
        out_ = sys.__stdout__ or sys.stdout             # (while a job runs, sys.stdout is the app's own log)
        for name_, ok_ in res_:
            print("  [%s] %s" % ("PASS" if ok_ else "FAIL", name_), file=out_)
        print("UITEST %s" % ("PASS" if all(ok_ for _, ok_ in res_) else "FAIL"), file=out_)
        out_.flush()
        step_("closing")
        root.destroy()
    if os.environ.get("SPM_UITEST"):
        root.after(1500, ui_test)
    root.mainloop()


def main():
    # a windowed .exe has no console: print() would fail on sys.stdout = None
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    if len(sys.argv) > 1 and sys.argv[1] == "--tool":
        sys.exit(run_tool(sys.argv[2:]))
    import argparse
    ap = argparse.ArgumentParser(prog="SewingPatternMaker", description=__doc__)
    ap.add_argument("--version", action="version", version="%(prog)s " + APP_VERSION)
    ap.parse_args()
    gui()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
