#!/usr/bin/env python3
"""pipeline.py — one draft, every output, for the app and for tests.

The window must not call wardrobe, paper and export one after another: that
used to draft the same garment three times, and the three outputs could differ
if the person's file changed in between. build_outputs() drafts once, checks
once, and feeds the same garment to the piece/booklet, PDF and vector writers.
"""
import os

import wardrobe as W


def _repeat(value):
    if not value:
        return None
    return value if isinstance(value, tuple) else W.parse_repeat(value)


def _shrink(value):
    if not value:
        return None
    return value if isinstance(value, tuple) else W.parse_shrink(value)


def build_outputs(key, raw, m, out_root, name=None, nap=False, width=None, repeat=None,
                  uneven=False, shrink=None, paper_kind="letter", trim=False, margin=None,
                  blanks=True, cols=None, export_formats=(), unit=None, log=print):
    """Build one garment and write its pieces, booklet, PDF and optional vectors. unit "in": inches beside the
    millimetres in the booklet's steps.

    Returns dict(ok, G, failures, summary, pdf, files). A failed seam check is
    not written at all; the caller decides how to present the failure.
    """
    import export as export_mod
    import paper as paper_mod

    G = W.build_garment(key, raw, m, name=name)
    for note in G.design_notes:
        log("  NOTE " + note)
    bad = W.failed_checks(G)
    if bad:
        return dict(ok=False, G=G, failures=bad, summary=None, pdf=None, files=[])
    shrink_ = _shrink(shrink)
    if shrink_:
        W.add_shrinkage(G, *shrink_)
    if isinstance(width, str):
        width = W.parse_width(width) if width.strip() else None
    stripes = _repeat(repeat)
    if stripes:
        W.add_match_lines(G, stripes)
    ok, summary = W.write_staged(G, out_root, nap=nap, width=width, stripes=stripes,
                                 uneven=uneven, steps=True, unit=unit, log=log)
    if not ok:
        return dict(ok=False, G=G, failures=[], summary=summary, pdf=None, files=[])
    pdf = paper_mod.write_garment_pdf(
        G, out_root, paper_kind=paper_kind, cols=cols, blanks=blanks,
        mode="trim" if trim else "notrim", margin=margin)
    files = []
    if export_formats:
        files = export_mod.export_garment(
            G, os.path.join(out_root, *G.folder.split("/"), "export"), tuple(export_formats))
    return dict(ok=True, G=G, failures=[], summary=summary, pdf=pdf, files=files)