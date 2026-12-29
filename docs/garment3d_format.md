# garment3d.json, version 1

A garment as it is cut and sewn, for a program that wants to sew it in 3D: every piece of fabric with its stitching line, which stretch of which edge is sewn
to which, where each piece goes on the body, the body's measurements, and the cloth. The format is our own. Anybody may read and write it.

`python tools\export.py --only shirt --format g3d` writes `shirt_garment3d.json`; the app writes it with *Also export SVG, DXF and HPGL*. **It holds the measurements of the
person it is made for, and not their name.** Think of that before you pass it on.

The file is JSON in plain ASCII. Lengths are millimetres, stiffness is newtons per metre. On a flat piece x goes right and **y goes down**.

## The whole

| Key | What it is |
|---|---|
| `format`, `version` | `"garment3d"`, `1`. A reader refuses a version it does not know. |
| `units`, `program` | `"mm"`; the program that wrote it |
| `build` | SHA-256 of `garment`, `body`, `fabric`, `pieces` and `seams` together, as JSON with sorted keys and without spaces. The same number is the same garment on the same body: a drape made for another number is out of date. |
| `garment` | `key`, `title`, and `shrink`: percent along and across the grain that main-fabric pieces were made larger for the first wash (`[0, 0]`: not at all) |
| `body` | the measurements the garment was drafted from: name and mm |
| `fabric` | the main fabric: `name` (or null), `kind` (knit, fleece, shirting, woven, twill, denim, coating), `weight` in g/m2, `along` and `across`: how hard it is to stretch along and across the grain, in N/m, and `overhang`: mm that a strip sticks out over the edge of a table before its tip is 41.5 degrees down (or null). `tested` lists which of them somebody measured; the others are guesses. |
| `pieces` | a list, one entry for **every piece of fabric that is cut**, linings and interfacing too |
| `seams` | a list, one entry for every seam |

## A piece

| Key | What it is |
|---|---|
| `id` | its name in this file; `seams` use it |
| `piece`, `name` | the pattern piece it is cut from |
| `fabric`, `layer` | `self`, `rib`, `lining`, `interfacing`, `pocketing` ...; `layer` is `shell`, `lining`, `interfacing` or `pocketing` |
| `copy`, `mirrored`, `whole` | which copy; `mirrored`: turned over against the drafted one; `whole`: cut on the fold and opened out |
| `grain` | the direction of the grain, length 1, or null |
| `place` | where a shell piece goes on the body: `front`, `back`, `side`, `sleeve`, `band`, `collar`, `stand`, `hood`, `flap`, `leg front`, `leg back`, `skirt`, `waistband` ..., or null: sewn on afterwards (pockets, facings) |
| `side` | `left` or `right` **of the wearer**, or `middle`; null where `place` is null |
| `outline` | the **stitching line** (not the cut line): a closed ring of points `[x, y]`; the first is not repeated |
| `runs` | the ring divided into edges, in the order of the ring; a whole piece's crease comes last |

A **run** has

- `edge`: its name (`side`, `armhole`, `hem` ...). A piece can have several runs of one name.
- `kind`: `outline` or `fold`. An `outline` run goes from point `start` over `segments` segments, on round the end of the ring where it must. A `fold` run is the
  straight line across the piece from point `start` to point `end`.
- `length` in mm; places on a run are given in mm **along it, from its first point**.
- `role`: `sewn`, `fold`, `free` (a hem or an edge that is turned in), `overlap` (closed by buttons or a zip), `dart`, `placement` (stitched down on top of another
  piece), `bonded` (interfacing).
- `notches`: `at` (mm along the run), `letter` (or null), `double`.

## A seam

- `step`: the number of the sewing step that makes it, or null.
- `sides`: the two stretches that are sewn together. Each has `piece` (an `id`), `run` (its place in that piece's `runs`, from 0), and `start` and `end` in mm along the run.
  When `end` is smaller than `start`, that side is sewn backwards along its run. Both sides can be on one piece.
- `match`: pairs `[a, b]` that meet: `a` mm from the first side's `start` towards its `end`, and `b` mm from the second side's. The first pair is `[0, 0]`, the last the two
  whole lengths; between them are notches and places where one piece ends and the next begins. Between two pairs the cloth is spread evenly.
- `how`: `even`, or `stretched` when the two sides are of different length on purpose (a knit band, gathers, ease).

## A reader

This is a whole reader in Python, without any library. The app's own test runs it, just as it stands here, on every garment.

```python
import json


def load(path):
    """[(step, [(piece, edge, points), (piece, edge, points)])]: point n of one side is sewn to point n of the other."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if d["format"] != "garment3d" or d["version"] != 1:
        raise ValueError("not a garment3d file of version 1")
    pieces = {p["id"]: p for p in d["pieces"]}

    def line(piece, run):
        ring = piece["outline"]
        if run["kind"] == "fold":
            return [ring[run["start"]], ring[run["end"]]]
        return [ring[(run["start"] + k) % len(ring)] for k in range(run["segments"] + 1)]

    def along(points, mm):
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            long = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            if mm <= long and long > 0:
                return [x0 + (x1 - x0) * mm / long, y0 + (y1 - y0) * mm / long]
            mm -= long
        return points[-1]

    seams = []
    for s in d["seams"]:
        sides = []
        for k, q in enumerate(s["sides"]):
            piece = pieces[q["piece"]]
            run = piece["runs"][q["run"]]
            way = 1 if q["end"] >= q["start"] else -1
            points = line(piece, run)
            sides.append((q["piece"], run["edge"], [along(points, q["start"] + way * m[k]) for m in s["match"]]))
        seams.append((s["step"], sides))
    return seams
```
