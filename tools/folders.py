#!/usr/bin/env python3
"""
folders.py — where the app keeps its files, and the recycle bin (IMPROVEMENTS.md, 42).

    base()          ...\\Documents\\Sewing Patterns: people, patterns, settings. Windows is asked where Documents is (with OneDrive it is often
                    not under the user's folder); a folder that is in use at the old place stays in use
    to_bin(paths)   files and folders into the recycle bin (the Trash on a Mac), never deleted

    python tools\\folders.py --selftest

SPM_DOCUMENTS=<folder> stands in for what Windows says (the tests).
"""
import os
import shutil
import sys
import time

NAME = "Sewing Patterns"
PROFILE, DOCUMENTS = "{5E6C858F-0E22-4760-9AFE-EA3317B67173}", "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"


def _known(folder_id):
    """A folder as Windows knows it (SHGetKnownFolderPath), or None."""
    if os.name != "nt":
        return None
    import ctypes
    import uuid
    try:
        said = ctypes.c_wchar_p()
        guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(folder_id).bytes_le)
        ask = ctypes.windll.shell32.SHGetKnownFolderPath
        ask.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        if ask(ctypes.byref(guid), 0, None, ctypes.byref(said)) != 0:
            return None
        path = said.value
        ctypes.windll.ole32.CoTaskMemFree(said)
        return path
    except (AttributeError, OSError, ValueError):
        return None


def _same(a, b):
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def real_documents():
    """The Documents folder Windows has for this user, or None: when it cannot say, or when another home folder was set for this run (then
    everything belongs in there: the tests)."""
    if os.environ.get("SPM_DOCUMENTS"):
        return os.environ["SPM_DOCUMENTS"]
    return _known(DOCUMENTS) if _same(_known(PROFILE), os.path.expanduser("~")) else None


def base():
    """The folder of the app's data (it may not exist yet)."""
    home = os.path.expanduser("~")
    old = os.path.join(home, "Documents")
    for d in (old, home):
        if os.path.isdir(os.path.join(d, NAME, "people")):               # in use already
            return os.path.join(d, NAME)
    real = real_documents()
    d = real if real and os.path.isdir(real) else old if os.path.isdir(old) else home
    return os.path.join(d, NAME)


def to_bin(paths):
    """Files and folders into the recycle bin. OSError when it does not take them (nothing is deleted then)."""
    paths = [os.path.abspath(p) for p in paths if os.path.exists(p)]
    if not paths:
        return
    if os.name != "nt":
        trash = os.path.join(os.path.expanduser("~"), ".Trash" if sys.platform == "darwin" else ".local/share/Trash/files")
        os.makedirs(trash, exist_ok=True)
        for p in paths:
            stem, ext = os.path.splitext(os.path.basename(p))
            dest = os.path.join(trash, stem + ext)
            if os.path.exists(dest):
                dest = os.path.join(trash, "%s %s%s" % (stem, time.strftime("%Y-%m-%d %H.%M.%S"), ext))
            shutil.move(p, dest)
        return
    import ctypes
    from ctypes import wintypes

    class Op(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p), ("fFlags", ctypes.c_ushort),
                    ("aborted", wintypes.BOOL), ("mappings", ctypes.c_void_p), ("title", ctypes.c_void_p)]
    names = ctypes.create_unicode_buffer("\0".join(paths) + "\0")        # (a list, ended by an empty name)
    # delete, with undo; no questions, except where something would be deleted for good
    op = Op(None, 3, ctypes.cast(names, ctypes.c_void_p), None, 0x0040 | 0x0010 | 0x0004 | 0x4000, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.aborted or any(os.path.exists(p) for p in paths):
        raise OSError("the recycle bin did not take it%s" % (" (%d)" % code if code else ""))


def selftest():
    import tempfile
    failures = []

    def check(name, ok, detail=""):
        print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, "  " + detail if detail and not ok else ""))
        if not ok:
            failures.append(name)
    keep = {k: os.environ.get(k) for k in ("USERPROFILE", "HOME", "SPM_DOCUMENTS")}
    known = _known(DOCUMENTS)
    check("Windows says where Documents is", os.name != "nt" or bool(known) and os.path.isabs(known), str(known))
    with tempfile.TemporaryDirectory() as d:
        try:
            os.environ["USERPROFILE"] = os.environ["HOME"] = home = os.path.join(d, "home")
            cloud = os.path.join(d, "OneDrive", "Documents")
            os.makedirs(home)
            os.makedirs(cloud)
            os.environ.pop("SPM_DOCUMENTS", None)
            check("another home folder keeps everything in it", base() == os.path.join(home, NAME) and real_documents() is None, base())
            os.makedirs(os.path.join(home, "Documents"))
            check("... in its Documents", base() == os.path.join(home, "Documents", NAME), base())
            os.environ["SPM_DOCUMENTS"] = cloud
            check("a moved Documents folder gets the new files", base() == os.path.join(cloud, NAME), base())
            os.makedirs(os.path.join(home, "Documents", NAME, "people"))
            check("what is in use at the old place stays in use", base() == os.path.join(home, "Documents", NAME), base())
        finally:
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    print("FOLDERS SELFTEST", "FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else (print(base()) or 0))
