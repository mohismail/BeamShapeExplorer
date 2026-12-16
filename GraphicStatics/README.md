# Graphic statics thrust line for stacked blocks (Grasshopper, Rhino 8)

`gs_thrust_line.py` is one **Python 3 Script** component. It takes 2D Rhino curves of
stacked blocks and draws:

* the **force diagram**: load line, pole and rays, with the force in every ray
* the **thrust line**, which is the locus of pressure points on each joint
* the **minimum- and maximum-thrust lines**, the two extreme thrust lines that still fit
  inside the geometry, with their poles and rays in the same force diagram (lists ordered
  [selected, min, max])
* a **joint-by-joint check**: does the thrust stay inside each contact (eccentricity)
  and can friction hold it (sliding, F_t/F_n ≤ μ)
* everything **in colour**, drawn by the component itself: selected line green, minimum
  thrust blue, maximum thrust red, each with its own pole and rays

Blocks **do not need shared edges**. Contacts are found across small gaps and overlaps,
between edges whose vertices don't match, and at corner-to-corner (point) contacts.

All loads are self-weight: `W = Area · depth · ρ / 1000` (kips, with ft and lb/ft³), as in the
draft's `A*depth*rho/1000` expression. Model areas are converted to ft² from the Rhino document
units.

![colours](img/colors.png)

*Example file, auto (`H` empty) with `mu = 0.6`. Green: selected line, H = 1.30 k. Blue/red:
minimum/maximum thrust that fits (0.30 k and 3.03 k). Dots: joint crossings, green = ok,
orange = outside or sliding.*

## Setup

1. Drop a **Python 3 Script** component (Rhino 8 → Maths → Script) and paste in all of
   `gs_thrust_line.py`. The file defines a `GH_ScriptInstance` class, so the component runs
   in *SDK mode*: it computes in `RunScript` and draws the coloured preview itself.
2. Add **7 inputs** (zoom in, click ⊕). Right-click each to set its access and type hint:

| input | access | type hint | meaning |
|---|---|---|---|
| `crvs` | List | Curve | block outlines (closed, planar, any order) |
| `rho` | Item | float | density, lb/ft³ (default 120) |
| `depth` | Item | float | out-of-plane depth, ft (default 1) |
| `H` | Item | float | horizontal thrust, kips. **Empty = auto** (best-fitting line) |
| `supports` | List | Point3d | optional: `[A]` or `[A, B]`. Empty = free along the base of the end blocks |
| `ecc_lim` | Item | float | zone the min/max lines must stay in: 1 = whole joint (default), 0.333 = middle third |
| `mu` | Item | float | optional friction coefficient. If set, every line must also not slide |

3. Add **8 outputs**, **in this order** (SDK mode fills them in order). `out` already
   exists and prints the full report.

| output | contents |
|---|---|
| `out` | report: weights, H, reactions, joint check, min/max thrust |
| `W` | block weights (kips), ordered along the span |
| `Hs` | `[H, H_min, H_max]` (not `H`: an input already has that name) |
| `thrust` | `[thrust line, min-thrust line, max-thrust line]` |
| `load_line` | load line of the force diagram |
| `poles` | `[pole, pole_min, pole_max]` |
| `rays` | tree: `{0}` selected, `{1}` min, `{2}` max |
| `labels` | TextDots: weights, ray forces, H values, and the result at each joint (`ok 0.25` / `X 1.40` = eccentricity) |

4. Preview: nothing to wire. The component draws the coloured lines, poles, rays and
   joint dots, and `labels` preview on their own. To change the colours, edit the `COLORS`
   dictionary near the end of the script (RGB values).

Lists of three are always ordered **[selected line, minimum thrust, maximum thrust]**. An
item is null when no such line fits.

### Troubleshooting

* **Wrong or empty results.** Re-paste the latest script. If `out` stays empty and the
  outputs stay null, the component never ran the code. The message under the component
  can be left over from an older version, so don't trust it on its own. Disable and
  re-enable the component (or press F5) to force it to run again.
* **`IndentationError` / "unindent does not match …" when pasting.** Select everything in
  the script editor (Ctrl+A) before pasting so no old code is left behind, and copy the
  file from the raw file, not from a viewer that wraps long lines. If the error points at
  the `class GSThrustLine` block and won't go away, delete everything from `class
  GSThrustLine` to the end of the file. The script then runs in script mode with all
  outputs working, but without the colour preview.
* **No colours, and `out` ends with "script mode: colour preview is off".** The component
  is running the file as a plain script. Results and outputs still work, but the coloured
  preview needs SDK mode, which Rhino 8 picks when the script defines a top-level `class
  GSThrustLine(Grasshopper.Kernel.GH_ScriptInstance)`. Open the script editor, make sure
  the whole file is pasted, and close the editor so the component re-reads it. If the
  inputs or outputs get renamed, set them back to the names in the tables above.

## Driving it

| set | what happens |
|---|---|
| nothing (`H` empty) | **Auto:** finds the line with the smallest joint eccentricity (and no sliding if `mu` is set). The supports may move along the base of the end blocks. |
| `H` slider | **Given thrust:** V_A is solved so the line closes from A to B. Move the slider and the line changes. Without `supports`, A and B sit under the end blocks' centroids. |
| `supports` | Fixes A (and B) for all three lines. B defaults to A mirrored about the centre of mass. |
| `mu` | Adds the sliding check to the report and makes auto/min/max respect it |
| `ecc_lim` | Narrows the zone for the min/max lines (1/3 = middle third) |

The force-diagram scale (load line = 75 % of the structure height) and its position (right
of the structure) are automatic. Move the outputs if you want them elsewhere.

## Minimum and maximum thrust

The component always computes the two extreme thrust lines that still fit inside the
geometry. This is Heyman's limit analysis. The supports are free to move along the base of
the end blocks, unless you fix them with `supports`.

* **Minimum thrust (blue, item 1 of `thrust` and `Hs`):** the arch spreads as far as it can. The line
  touches the edges of the joints where the arch would open into a mechanism if the
  supports moved apart.
* **Maximum thrust (red, item 2):** the arch is squeezed as hard as it can be.
  The hinges sit on the opposite edges.
* **Any H between `H_min` and `H_max`** has at least one thrust line inside the geometry.
  If no line fits, the report says so: the structure cannot stand under its own weight.
* **`ecc_lim` narrows the allowed zone.** Set it to 1/3 to keep both lines in the middle
  third of every joint. Set `mu` to also forbid sliding.

All three poles are drawn on the same load line (items 1 and 2 of `poles`, branches {1}
and {2} of `rays`).

How it is solved: take the left reaction (H, V_A) and its moment M_A as the unknowns. For
the part of the structure left of any joint, the resultant force and its moment are
linear in them. "Passes through the contact, ±ecc_lim × half-width about its centre, and is
compressive" (and |F_t| ≤ μF_n) is then a set of linear inequalities, so min H and max H are
two 3-variable linear programs. A small built-in simplex solves them exactly (no
numpy/scipy) in about 0.01 s.

![minmax](img/minmax_geometry.png)

*Example file, `ecc_lim = 1`: H_min = 0.30 k, H_max = 3.03 k. The dots are the hinges.*

![minmax third](img/minmax_middle_third.png)

*Same file, `ecc_lim = 1/3` (middle third): H_min = 1.07 k, H_max = 1.63 k.*

## How it maps onto the draft (`261125_Myles_GS_example.gh`)

| draft components | here |
|---|---|
| Area → centroids, Sort List by centroid x | blocks sorted by centroid along the span (`W`) |
| Expression `A*depth*rho/1000`, Unit Z | `W` (kips), drawn downward as `load_line` |
| Division by 2, Move along X by slider, Point | `poles`: H to the left and V_A below the top of the load line. V_A = W/2 only for symmetric cases; here it is solved from A and B. |
| Line / Vector 2Pt from the pole | `rays` (the force in each ray is printed in `labels`) |
| YZ Plane mirror of the half | not needed: every block is analysed. B defaults to A mirrored about the centre of mass. |
| *(missing)* | thrust line drawn on the structure, min/max thrust lines, joint and sliding check |

## Method

Each weight Wᵢ acts vertically through its block's centroid xᵢ. For a thrust line from
A to B with horizontal thrust H:

```
z(x) = zA + [ V_A (x − xA) − Σ_{xᵢ<x} Wᵢ (x − xᵢ) ] / H
V_A  = [ H (zB − zA) + Σ Wᵢ (xB − xᵢ) ] / (xB − xA)           (line closes through B)
H    = M0(xC) / [ (zC − zA) − (zB − zA)(xC − xA)/(xB − xA) ]   (line passes through C)
```

Force diagram: the load line hangs down from O, and the pole sits H to the left and V_A below
O. Each ray is then parallel to its segment of the funicular polygon. The segment between
blocks k and k+1 is the line of action of the joint force. Where it crosses the contact
between the two blocks is the pressure point on that joint:

* `ecc = |2t − 1|`: 0 = centre of the joint, ≤ 1/3 = middle third, 1 = edge, > 1 = outside
  (hinge, which is not admissible)
* `slide = F_t / F_n`: the joint slides if this is greater than μ

### Contacts without shared edges

Each pair of neighbouring blocks (ordered by centroid along the span) gets a contact:

1. **Edge contact.** Any two edges, one from each block, that are nearly parallel (within
   `PAR_ANGLE` = 10°) and closer than `GAP_FRAC` = 0.15 × the smaller block's size
   (√area). The contact is the overlap of the two edges, placed on the mid-line between
   them. This covers exact shared edges, small gaps, small overlaps, tilted faces and
   vertices that don't line up.
2. **Point contact.** If no edges face each other but the blocks come within that gap
   (e.g. corner to corner), the contact is a single point. The thrust must pass through
   it, like a hinge.
3. **No contact.** If the blocks are further apart than that, the report says they don't
   touch, and that joint is not checked.

The supports are the lowest near-horizontal edge of each end block (or its lowest vertex),
so the base doesn't need to be perfectly level. `GAP_FRAC` and `PAR_ANGLE` are constants at
the top of the core code if you need to change them.

![no shared edges](img/no_shared_edges.png)

*The same arch with random gaps, overlaps and jitter. Every contact is still found and the
results barely change (H_min 0.34 k, H_max 3.06 k).*

Requirements: closed planar curves, all in one vertical plane (XZ, YZ, or XY with gravity −Y).
Blocks are ordered by centroid x, which works for arches and corbelled arches whose blocks
get higher toward the crown. Where blocks overlap, the overlapping area is counted in both
weights, so keep overlaps small.

## Results for the example file (ρ = 120 pcf, depth = 1 ft)

* 11 blocks, W = 28.94 k, V_A = V_B = 14.47 k.
* **Auto:** A = (5.59, 0), H = 1.30 k, max ecc 0.25, worst F_t/F_n = 0.59 at the top corbel
  joint. The arch can stand, but only with a fairly narrow range of H.
* **Min/max thrust (inside the geometry):** H from 0.30 k to 3.03 k (ratio 10). Inside the
  middle third: 1.07 k to 1.63 k. Inside the geometry with no sliding at μ = 0.6: 0.95 k to
  1.31 k, limited by friction at the top corbel and keystone joints.
* **The draft's support point** A = (2.39, 0), with C at the crown (H = 3.89 k), leaves 6 of
  10 joints (below). With A fixed at 2.39, no value of H works (best max ecc ≈ 1.49). The
  thrust has to land nearer the middle of the base block: an admissible, non-sliding line
  exists only for A between about x = 5.6 and 6.0 ft (with μ = 0.6).

![draft](img/draft_support_point.png)
