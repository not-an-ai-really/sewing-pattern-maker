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


def _built(key, raw, m, out_root, options):
    """build_outputs() in a process of its own: (ok, title, failed checks, what it said). The garment itself stays there."""
    said = []
    r = build_outputs(key, raw, m, out_root, log=said.append, **options)
    return r["ok"], r["G"].title, [b[0] for b in r["failures"]], said


def build_many(keys, raw, m, out_root, options, begun=lambda n, key: None, cancelled=lambda: False, log=print, workers=None):
    """build_outputs() for several garments, side by side in processes where the computer has the cores for it; the files are the same
    as one after the other. begun(how many are finished, a garment that just was, or None at the start). It stops at the first garment that fails
    and when cancelled() says so: what is being built then is finished, the rest is left.

    -> True when all of them were built."""
    workers = min(len(keys), 6, max(1, (os.cpu_count() or 2) // 2)) if workers is None else workers
    begun(0, None)

    def tell(ok, title, failures, said):
        for line in said:
            log(line)
        if failures:
            log("%s: %d check(s) failed: %s" % (title, len(failures), "; ".join(failures)))
        return ok
    if workers < 2 or len(keys) < 2:
        for i, k in enumerate(keys, 1):
            if cancelled() or not tell(*_built(k, raw, m, out_root, options)):
                return False
            begun(i, k)
        return True
    import multiprocessing
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    ok, done, told = True, set(), 0
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = [pool.submit(_built, k, raw, m, out_root, options) for k in keys]
        try:
            while ok and len(done) < len(jobs):
                if cancelled():
                    ok = False
                    break
                now, _ = wait([f for f in jobs if f not in done], timeout=0.2, return_when=FIRST_COMPLETED)
                for f in now:
                    done.add(f)
                    begun(len(done), keys[jobs.index(f)])
                    ok = f.result()[0] and ok
                while told < len(jobs) and jobs[told] in done:           # said in the order they were asked for
                    tell(*jobs[told].result())
                    told += 1
            for f in jobs[told:]:
                if f in done:
                    tell(*f.result())
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    return ok
