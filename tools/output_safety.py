#!/usr/bin/env python3
"""output_safety.py — the checks that decide whether a pattern may be cut.

Every output writer (wardrobe, paper, export, the app) uses these helpers, so a
seam failure or a forced measurement cannot produce a normal-looking pattern
without a visible warning. Directory promotion is atomic: a failed build never
replaces the last good one.
"""
import os
import shutil


class OutputBlocked(ValueError):
    """A garment has failed checks and the caller did not force output."""

    def __init__(self, garment, failures):
        self.garment = garment
        self.failures = list(failures)
        super().__init__("%s: %d check(s) failed" % (
            getattr(garment, "title", getattr(garment, "key", "pattern")), len(self.failures)))


def failed_checks(G):
    """The failed (label, a, b, tol) entries of a garment's own seam checks."""
    out = []
    for label, a, b, tol in getattr(G, "checks", []):
        ok = (a >= b) if tol is None else abs(a - b) <= tol
        if not ok:
            out.append((label, a, b, tol))
    return out


def mark_warning(G, text):
    """Add a permanent, visible warning to the garment stamp and every piece.

    Repeated calls add each warning once. The un-warninged stamp is kept so the
    suffix is never duplicated.
    """
    warnings = list(getattr(G, "output_warnings", []) or [])
    if text not in warnings:
        warnings.append(text)
    G.output_warnings = warnings
    if not hasattr(G, "stamp_base"):
        G.stamp_base = getattr(G, "stamp", "")
    suffix = " · " + " / ".join(warnings)
    G.stamp = (G.stamp_base + suffix) if G.stamp_base else suffix.strip(" ·")
    for pc in getattr(G, "pieces", []):
        pc.stamp = G.stamp
    return G.stamp


def require_checks(G, force=False):
    """Raise OutputBlocked if G's checks fail; with force, mark the output instead."""
    bad = failed_checks(G)
    if bad and not force:
        raise OutputBlocked(G, bad)
    if bad:
        mark_warning(G, "SEAM CHECK FAILED")
    return bad


def remove_dir(path):
    """Remove a directory if it exists (a staging folder from an earlier run)."""
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)


def replace_dir(src, dst):
    """Swap a finished build directory into place, keeping the old one until the swap works."""
    backup = dst + ".old"
    remove_dir(backup)
    if os.path.isdir(dst):
        os.replace(dst, backup)
    try:
        os.replace(src, dst)
    except Exception:
        if os.path.isdir(backup) and not os.path.isdir(dst):
            os.replace(backup, dst)
        raise
    remove_dir(backup)
    return dst