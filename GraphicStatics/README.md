# Graphic statics thrust line for stacked blocks (Grasshopper, Rhino 8)

`gs_thrust_line.py` is one **Python 3 Script** component. It takes 2D Rhino curves of
stacked blocks and draws:

* the **force diagram**: load line, pole and rays, with the force in every ray
* the **funicular polygon** and the **thrust line**, which is the locus of pressure points on each joint
* a **joint-by-joint check**: does the thrust stay inside each contact (eccentricity)
  and can friction hold it (sliding, F_t/F_n ≤ μ)

All loads are self-weight: `W = Area · depth · ρ / 1000` (kips, with ft and lb/ft³), as in the
draft's `A*depth*rho/1000` expression. Model areas are converted to ft² from the Rhino document
units.

![auto](img/auto_admissible.png)

*Example file, `auto = True`: thrust line inside the middle third of every joint, H = 1.30 k.*

## Setup

1. Drop a **Python 3 Script** component (Rhino 8 → Maths → Script) and paste in all of
   `gs_thrust_line.py`.
2. Add these inputs (zoom in on the component and click ⊕). Right-click each one and set its
   access and type hint:

| input | access | type hint | wire from |
|---|---|---|---|
| `crvs` | List | Curve | Curve param (Set Multiple Curves), the draft's first component |
| `rho` | Item | float | slider `density (lb/ft3)` |
| `depth` | Item | float | slider `depth (ft)` |
| `A` | Item | Point3d | Point param: left support (optional) |
| `B` | Item | Point3d | Point param: right support (optional, default = A mirrored) |
| `C` | Item | Point3d | Point param: point the line must pass through (optional) |
| `H` | Item | float | slider: horizontal thrust in kips (used when C is empty) |
| `O` | Item | Point3d | Point param: top of load line (optional) |
| `fscale` | Item | float | slider: model units per kip (optional) |
| `mu` | Item | float | slider: friction coefficient (default 0.6) |
| `auto` | Item | bool | Boolean Toggle: find the best admissible thrust line |

3. Add these outputs: `W cen blocks act_lines load_line load_pts pole rays ray_forces thrust
   funicular funic_pts joints joint_pts joint_ok ecc slide tag_pts tags`.
   (`out` is already there and prints the report.)
4. Preview: `thrust` (thick red, e.g. Custom Preview), `rays`, `load_line` and `pole`.
   Wire `tag_pts` and `tags` into a **Text Tag** to label the weights and ray forces.

The variable names must match exactly. Unconnected optional inputs fall back to their defaults.

## Three ways to drive it

| mode | set | what happens |
|---|---|---|
| **Given thrust** | `H` (slider) | V_A is solved so the line closes from A to B. Move the slider to see the line change. |
| **Three-pin** | `C` | H is solved so the line passes through A, C and B (e.g. C at the crown). |
| **Auto** | `auto = True` | Searches the support position along the base of the end block, and the crown height, for the line with the smallest joint eccentricity that does not slide. Overrides H and C. If you set `A`, only the crown height is searched. |

If `H`, `C` and `auto` are all empty, C defaults to the centroid of the highest block.

## How it maps onto the draft (`261125_Myles_GS_example.gh`)

| draft components | here |
|---|---|
| Area → centroids, Sort List by centroid x | blocks sorted by centroid along the span (`W`, `cen`, `blocks`) |
| Expression `A*depth*rho/1000`, Unit Z | `W` (kips), drawn downward from `O` as `load_line` |
| Python "move point by each vector" | `load_pts` |
| Division by 2, Move along X by slider, Point | pole = O − (H, V_A)·fscale. V_A = W/2 only for symmetric cases; here it is solved from A and B. |
| Line / Vector 2Pt from the pole | `rays` (the length divided by fscale is the force in kips, given in `ray_forces`) |
| YZ Plane mirror of the half | not needed: every block is analysed. B defaults to A mirrored about the centre of mass. |
| *(missing)* | funicular/thrust line drawn on the structure, plus the joint and sliding check |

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
blocks k and k+1 is the line of action of the joint force. Where it crosses the shared edge of
the two blocks (found automatically) is the pressure point on that joint:

* `ecc = |2t − 1|`: 0 = centre of the joint, ≤ 1/3 = middle third, 1 = edge, > 1 = outside
  (hinge, which is not admissible)
* `slide = F_t / F_n`: the joint slides if this is greater than μ

Requirements: closed planar curves, all in one vertical plane (XZ, YZ, or XY with gravity −Y).
Consecutive blocks along the span must share an edge. Blocks are ordered by centroid x, which
works for arches and corbelled arches whose blocks get higher toward the crown.

## Results for the example file (ρ = 120 pcf, depth = 1 ft)

* 11 blocks, W = 28.94 k, V_A = V_B = 14.47 k.
* **Auto:** A = (5.59, 0), H = 1.30 k, max ecc 0.25, worst F_t/F_n = 0.59 at the top corbel
  joint. The arch can stand, but only with a fairly narrow range of H.
* **The draft's support point** A = (2.39, 0), with C at the crown (H = 3.89 k), leaves 6 of
  10 joints (below). With A fixed at 2.39, no value of H works (best max ecc ≈ 1.49). The
  thrust has to land nearer the middle of the base block: an admissible, non-sliding line
  exists only for A between about x = 5.6 and 6.0 ft (with μ = 0.6).

![draft](img/draft_support_point.png)
