#! python3
"""
GS Thrust Line  -  graphic statics for 2D stacked-block structures under self-weight
=====================================================================================
Paste this whole file into a Grasshopper "Python 3 Script" component (Rhino 8). The file
defines a GH_ScriptInstance class ("SDK mode"), so the component computes in RunScript
and draws the thrust lines, poles and rays in colour itself (see COLORS below).
Create the 7 inputs and 8 outputs below (zoom in, use + / -). Names must match exactly;
the outputs must be in this order.

INPUTS                 access  type hint  notes
------------------------------------------------------------------------------------
crvs      blocks       List    Curve      closed planar block outlines, any order, in
                                          the XZ, YZ or XY (gravity -Y) plane. Blocks do
                                          NOT need shared edges: small gaps, overlaps and
                                          mismatched vertices are fine (see GAP_FRAC)
rho       density      Item    float      lb/ft^3                         (default 120)
depth     depth        Item    float      ft, out of plane                (default 1)
H         thrust       Item    float      kips. EMPTY = auto: the best-fitting line
                                          (smallest joint eccentricity, no sliding)
supports  supports     List    Point3d    optional: [A] or [A, B]. Empty = free along
                                          the base of the end blocks (auto/min/max) or
                                          under the end centroids (given H)
ecc_lim   zone         Item    float      zone the min/max lines must stay in:
                                          1 = whole joint (default), 0.333 = middle third
mu        friction     Item    float      optional friction coefficient. If set, joints
                                          are checked for sliding and every line
                                          (auto / min / max) must not slide

OUTPUTS   (lists of 3 are always [selected line, minimum thrust, maximum thrust])
------------------------------------------------------------------------------------
out        report: weights, H, reactions, joint-by-joint check, min/max thrust
W          block weights [kips], ordered along the span
Hs         [H, H_min, H_max]  horizontal thrust [kips]
thrust     [thrust line, min-thrust line, max-thrust line]  (locus of pressure points)
load_line  load line of the force diagram
poles      [pole, pole_min, pole_max]
rays       tree {0} selected, {1} min, {2} max: rays from each pole to the load line
labels     TextDots: block weights, ray forces, H values, and joint results
           (ecc = distance from joint centre / half-joint; > 1 means outside)

Colour preview (drawn by the component): selected line green, minimum-thrust line blue,
maximum-thrust line red (each with its own pole and rays), load line dark grey, joint
crossings green = ok / orange = outside or sliding. Edit COLORS to change them.

Contacts between neighbouring blocks are found without shared edges: nearly parallel
edges (within PAR_ANGLE) closer than GAP_FRAC x block size give an edge contact on the
mid-line between them; otherwise a corner contact becomes a point (hinge). The supports
are the lowest near-horizontal edge of each end block.

Units: W = A[ft^2] * depth[ft] * rho[lb/ft^3] / 1000 = kips; model areas are converted
to ft^2 from the Rhino document units.

Method:
  * W_i acts vertically through each block centroid; blocks are ordered along the span.
  * Thrust line A -> B with horizontal thrust H (classic funicular):
        z(x) = zA + [ V_A (x - xA) - sum_{x_i < x} W_i (x - x_i) ] / H
        V_A  = [ H (zB - zA) + sum W_i (xB - x_i) ] / (xB - xA)
    It is drawn as the locus of the points where the joint forces cross the joints.
  * Force diagram: load line hangs from O, the pole sits H left and V_A below O; each
    ray is parallel to its thrust segment and its length / scale is the force.
  * Min / max thrust (Heyman limit analysis): with the left reaction (H, V_A, M_A) as
    unknowns, "the force passes through each contact (within ecc_lim), is compressive
    (and does not slide)" is linear, so H_min and H_max are two 3-variable linear
    programs, solved exactly by the built-in simplex below.
"""

import math

# --------------------------------------------------------------------------------
# Pure-python core (no Rhino dependency, so it can be tested outside Grasshopper).
# All 2D coordinates are (u, v): u = horizontal along the span, v = vertical (up).
# --------------------------------------------------------------------------------


def polygon_area_centroid(pts):
    """Shoelace area and centroid of a closed polygon [(u, v), ...]."""
    a = cx = cy = 0.0
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    a *= 0.5
    if abs(a) < 1e-15:
        return 0.0, (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)
    return abs(a), (cx / (6 * a), cy / (6 * a))


def _edges(poly):
    n = len(poly)
    return [(poly[i], poly[(i + 1) % n]) for i in range(n) if poly[i] != poly[(i + 1) % n]]


GAP_FRAC = 0.15      # contacts are found across gaps / overlaps up to this fraction of
                     # the smaller block's size (sqrt of its area). Edit if needed.
PAR_ANGLE = 10.0     # max angle [deg] between two edges to count as facing each other


def _closest_on_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return (a[0] + t * dx, a[1] + t * dy)


def find_contact(blk_a, blk_b, tol):
    """Contact between two blocks WITHOUT requiring a shared edge.
    1. Edge contact: any pair of edges (one per block) that are nearly parallel
       (< PAR_ANGLE) and closer than the gap tolerance; the contact is the overlap of
       their projections, placed on the mid-line between them. Works for exact
       shared edges, small gaps, small overlaps and mismatched vertices.
    2. Point contact: otherwise, if the blocks come within the gap tolerance, the
       contact is the single closest point (a hinge the thrust must pass through).
    Returns dict(seg=(p0, p1), n=(nx, nz) unit normal pointing from a into b,
    kind='edge'|'point', gap=signed gap) or None."""
    pa, pb = blk_a["poly"], blk_b["poly"]
    size = math.sqrt(max(min(blk_a["area"], blk_b["area"]), 0.0))
    gmax = max(tol, GAP_FRAC * size)
    cos_lim = math.cos(math.radians(PAR_ANGLE))
    ca, cb = blk_a["cen"], blk_b["cen"]
    best, best_score = None, 0.0
    for a0, a1 in _edges(pa):
        dx, dy = a1[0] - a0[0], a1[1] - a0[1]
        La = math.hypot(dx, dy)
        if La < tol:
            continue
        ux, uy = dx / La, dy / La
        nx, ny = -uy, ux
        for b0, b1 in _edges(pb):
            ex, ey = b1[0] - b0[0], b1[1] - b0[1]
            Lb = math.hypot(ex, ey)
            if Lb < tol or abs(ux * ex + uy * ey) / Lb < cos_lim:
                continue
            # coordinates of b's ends in a's edge frame
            t0 = (b0[0] - a0[0]) * ux + (b0[1] - a0[1]) * uy
            t1 = (b1[0] - a0[0]) * ux + (b1[1] - a0[1]) * uy
            d0 = (b0[0] - a0[0]) * nx + (b0[1] - a0[1]) * ny
            d1 = (b1[0] - a0[0]) * nx + (b1[1] - a0[1]) * ny
            if t1 < t0:
                t0, t1, d0, d1 = t1, t0, d1, d0
            lo, hi = max(0.0, t0), min(La, t1)
            if hi - lo <= tol:
                continue

            def off(t):
                return d0 if t1 == t0 else d0 + (d1 - d0) * (t - t0) / (t1 - t0)
            dlo, dhi = off(lo), off(hi)
            dist = max(abs(dlo), abs(dhi))
            if dist > gmax:
                continue
            score = (hi - lo) * (1.0 - dist / gmax) ** 2 + 1e-12
            if score > best_score:
                q0 = (a0[0] + ux * lo + nx * 0.5 * dlo, a0[1] + uy * lo + ny * 0.5 * dlo)
                q1 = (a0[0] + ux * hi + nx * 0.5 * dhi, a0[1] + uy * hi + ny * 0.5 * dhi)
                jx, jy = q1[0] - q0[0], q1[1] - q0[1]
                jl = math.hypot(jx, jy)
                n = (jy / jl, -jx / jl)
                if (cb[0] - ca[0]) * n[0] + (cb[1] - ca[1]) * n[1] < 0:
                    n = (-n[0], -n[1])
                best_score = score
                best = dict(seg=(q0, q1), n=n, kind="edge", gap=0.5 * (dlo + dhi))
    if best is not None:
        return best
    # point contact: closest approach between the two outlines
    dmin, pair = float("inf"), None
    for P, Q in ((pa, pb), (pb, pa)):
        for v in P:
            for e0, e1 in _edges(Q):
                c = _closest_on_seg(v, e0, e1)
                d = math.hypot(c[0] - v[0], c[1] - v[1])
                if d < dmin:
                    dmin, pair = d, (v, c) if P is pa else (c, v)
    if pair is None or dmin > gmax:
        return None
    m = (0.5 * (pair[0][0] + pair[1][0]), 0.5 * (pair[0][1] + pair[1][1]))
    nx, ny = pair[1][0] - pair[0][0], pair[1][1] - pair[0][1]
    if math.hypot(nx, ny) < tol:
        nx, ny = cb[0] - ca[0], cb[1] - ca[1]
    L = math.hypot(nx, ny)
    return dict(seg=(m, m), n=(nx / L, ny / L), kind="point", gap=dmin)


def _closest_on_line(p, l0, l1):
    dx, dy = l1[0] - l0[0], l1[1] - l0[1]
    t = ((p[0] - l0[0]) * dx + (p[1] - l0[1]) * dy) / (dx * dx + dy * dy)
    return (l0[0] + t * dx, l0[1] + t * dy)


def line_segment_hit(l0, l1, s0, s1):
    """Intersect the infinite line l0-l1 with segment s0-s1.
    Returns (point, t) with t the parameter along s (0..1 = inside), or (None, None)."""
    rx, ry = l1[0] - l0[0], l1[1] - l0[1]
    sx, sy = s1[0] - s0[0], s1[1] - s0[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-12:
        return None, None
    t = ((l0[0] - s0[0]) * ry - (l0[1] - s0[1]) * rx) / (sx * ry - sy * rx)
    return (s0[0] + t * sx, s0[1] + t * sy), t


def solve_thrust(blocks, rho, depth, A=None, B=None, C=None, H=None,
                 area_to_ft2=1.0, tol=1e-6, mu=0.6):
    """
    blocks : list of dicts {area, cen:(u,v), poly:[(u,v),...]} in model units
    Returns a dict with everything needed to draw the diagrams.
    """
    if not blocks:
        raise ValueError("no blocks")

    blocks = sorted(blocks, key=lambda b: (b["cen"][0], -b["cen"][1]))
    W = [b["area"] * area_to_ft2 * depth * rho / 1000.0 for b in blocks]   # kips
    xs = [b["cen"][0] for b in blocks]
    Wt = sum(W)
    xg = sum(w * x for w, x in zip(W, xs)) / Wt

    # ---- default support points ------------------------------------------------
    if A is None:
        b0 = blocks[0]
        A = (b0["cen"][0], min(p[1] for p in b0["poly"]))
    if B is None:
        B = (2 * xg - A[0], A[1])
    xA, zA = A
    xB, zB = B
    if abs(xB - xA) < tol:
        raise ValueError("A and B must be horizontally apart")
    if xB < xA:  # always work left -> right
        raise ValueError("A must be left of B (smaller horizontal coordinate)")

    def M0(x):
        """moment at x of the weights on a simple span A-B (positive sagging)."""
        RA = sum(w * (xB - xi) for w, xi in zip(W, xs)) / (xB - xA)
        return RA * (x - xA) - sum(w * (x - xi) for w, xi in zip(W, xs) if xi < x)

    # ---- horizontal thrust -----------------------------------------------------
    if C is None and H is None:
        top = max(blocks, key=lambda b: max(p[1] for p in b["poly"]))
        C = top["cen"]
    if C is not None:
        xC, zC = C
        rise = (zC - zA) - (zB - zA) * (xC - xA) / (xB - xA)
        if abs(rise) < tol:
            raise ValueError("C lies on the chord A-B: thrust is infinite")
        H = M0(xC) / rise
    if H is None or abs(H) < 1e-12:
        raise ValueError("H must be non-zero")

    VA = (H * (zB - zA) + sum(w * (xB - xi) for w, xi in zip(W, xs))) / (xB - xA)
    VB = Wt - VA

    def z_at(x):
        return zA + (VA * (x - xA) - sum(w * (x - xi) for w, xi in zip(W, xs) if xi < x)) / H

    funicular = [A] + [(x, z_at(x)) for x in xs] + [B]
    thrust = funicular  # local alias used for the joint intersections below

    # internal force in each segment of the thrust line (n + 1 segments)
    seg_forces, cum = [], 0.0
    for k in range(len(W) + 1):
        V = VA - cum
        seg_forces.append(math.hypot(H, V))
        if k < len(W):
            cum += W[k]

    # ---- joints between consecutive blocks ------------------------------------
    joints = []
    for k in range(len(blocks) - 1):
        con = find_contact(blocks[k], blocks[k + 1], tol)
        if con is None:
            joints.append(dict(seg=None, pt=None, ok=False, ecc=None, slide=None, k=k,
                               kind=None))
            continue
        seg, (nx, nz) = con["seg"], con["n"]
        Fx, Fz = H, VA - sum(W[:k + 1])        # force from block k onto block k+1
        if con["kind"] == "point":
            # hinge: the thrust must pass through the contact point
            l0, l1 = thrust[k + 1], thrust[k + 2]
            p = _closest_on_line(seg[0], l0, l1)
            size = math.sqrt(min(blocks[k]["area"], blocks[k + 1]["area"]))
            dist = math.hypot(p[0] - seg[0][0], p[1] - seg[0][1])
            inside = dist <= 0.02 * size
            ecc = 0.0 if inside else dist / (0.02 * size)
            p = seg[0]
        else:
            p, t = line_segment_hit(thrust[k + 1], thrust[k + 2], seg[0], seg[1])
            if p is None:
                joints.append(dict(seg=seg, pt=None, ok=False, ecc=None, slide=None, k=k,
                                   kind=con["kind"]))
                continue
            ecc = abs(2 * t - 1)
            inside = -1e-9 <= t <= 1 + 1e-9
        # friction demand: force resolved on the contact normal / tangent
        fn = Fx * nx + Fz * nz
        ft = abs(-Fx * nz + Fz * nx)
        dem = ft / fn if fn > 1e-12 else float("inf")     # fn <= 0 would be tension
        slides = mu is not None and dem > mu
        joints.append(dict(seg=seg, pt=p, ok=inside and fn > 0 and not slides,
                           inside=inside and fn > 0, ecc=ecc, slide=dem, k=k,
                           kind=con["kind"]))

    locus = [A] + [j["pt"] for j in joints if j["pt"] is not None] + [B]
    eccs = [j["ecc"] if j["ecc"] is not None else float("inf") for j in joints]
    return dict(blocks=blocks, W=W, Wt=Wt, xg=xg, A=A, B=B, C=C, H=H, VA=VA, VB=VB, mu=mu,
                funicular=funicular, thrust=locus, seg_forces=seg_forces, joints=joints,
                max_ecc=max(eccs) if eccs else 0.0)


def find_admissible(blocks, rho, depth, A=None, B=None, area_to_ft2=1.0, tol=1e-6,
                    n_pos=41, n_z=60, mu=0.6):
    """Find the thrust line with the smallest maximum joint eccentricity.
    Search variables: the support point A along the bottom of the left-most block
    (only if A is None; B is mirrored unless given) and the height zc at which the
    line crosses the vertical through the centre of mass (H is solved from it).
    Parameterising by zc instead of H avoids the very narrow A-H valley."""
    base = sorted(blocks, key=lambda b: (b["cen"][0], -b["cen"][1]))
    areas = [b["area"] for b in base]
    xg = sum(a * b["cen"][0] for a, b in zip(areas, base)) / sum(areas)
    vmin = min(p[1] for b in base for p in b["poly"])
    vmax = max(p[1] for b in base for p in b["poly"])
    eA = _base_edge(base[0], tol=tol)
    eB = _base_edge(base[-1], tol=tol)
    if A is None:
        u0, u1 = eA[0][0], eA[1][0]
        cands = [u0 + (u1 - u0) * (i + 0.5) / n_pos for i in range(n_pos)]
    else:
        u0 = u1 = A[0]
        cands = [A[0]]

    def ptA(u):
        return A if A is not None else (u, _z_on_edge(eA, u))

    def ptB(u):
        if B is not None:
            return B
        ub = min(max(2 * xg - u, eB[0][0]), eB[1][0])        # mirrored, kept on the base
        return (ub, _z_on_edge(eB, ub))
    zs = [vmin + (vmax - vmin) * (i + 0.5) / n_z for i in range(n_z)]

    def run(u, zc):
        try:
            return solve_thrust(blocks, rho, depth, A=ptA(u), B=ptB(u), C=(xg, zc),
                                area_to_ft2=area_to_ft2, tol=tol, mu=mu)
        except ValueError:
            return None

    def score(u, zc):
        r = run(u, zc)
        if r is None or r["H"] <= 0:
            return float("inf")
        # eccentricity, plus a penalty for joints that would slide
        pen = sum(max(0.0, j["slide"] - mu) for j in r["joints"]
                  if mu is not None and j["slide"] is not None)
        return r["max_ecc"] + 10.0 * pen

    f, u, zc = float("inf"), None, None
    for uu in cands:
        for z in zs:
            sc = score(uu, z)
            if sc < f:
                f, u, zc = sc, uu, z
    if u is None:
        raise ValueError("auto: no compressive (H > 0) thrust line exists for this A - "
                         "move A inward or leave it empty")
    # pattern search (axis + diagonal moves) on (u, zc)
    du = (u1 - u0) / n_pos
    dz = (vmax - vmin) / n_z
    while dz > 1e-7 * (vmax - vmin):
        moved = False
        for su, sz in ((du, 0), (-du, 0), (0, dz), (0, -dz),
                       (du, dz), (du, -dz), (-du, dz), (-du, -dz)):
            uu, z = u + su, zc + sz
            if (su != 0 and not (u0 <= uu <= u1)) or (su == 0 and sz == 0):
                continue
            sc = score(uu, z)
            if sc < f - 1e-12:
                f, u, zc, moved = sc, uu, z, True
                break
        if not moved:
            du *= 0.5
            dz *= 0.5
    res = run(u, zc)
    res["C"] = None   # report H as found by the search, not as user-given C
    res["auto"] = True
    return res


# --------------------------------------------------------------------------------
# Minimum / maximum thrust (limit analysis as a small linear program)
# --------------------------------------------------------------------------------
# Unknowns x = (H, VA, MA): the left support reaction (H, VA) acting on the first
# block and its moment about the origin MA = uA*VA - vA*H. For the part of the
# structure left of a joint the resultant force F and its moment are LINEAR in x:
#     F = (H, VA - Wc),   M = MA - Sx     (Wc = sum W_i, Sx = sum W_i u_i on the left)
# The resultant passes through the contact segment e1-e2 and is compressive iff
#     m(e1) >= 0,  m(e2) <= 0,  F.n >= 0       (e1 -> e2 oriented so t x n = +1)
# with m(p) = M - (p x F). Friction |F.t| <= mu F.n is linear too. So the min and
# max H of all thrust lines that fit inside the geometry are two small LPs.


def lp_max(c, A, b, eps=1e-9):
    """maximise c.y  s.t.  A y <= b, y >= 0   (dense two-phase simplex, Bland's rule).
    Returns y, or None if infeasible. Assumes the problem is bounded."""
    m, n = len(A), len(c)
    art = [i for i in range(m) if b[i] < 0]
    na = len(art)
    ncol = n + m + na
    T = []
    for i in range(m):
        row = [0.0] * (ncol + 1)
        sgn = -1.0 if b[i] < 0 else 1.0
        for j in range(n):
            row[j] = sgn * A[i][j]
        row[n + i] = sgn
        row[-1] = sgn * b[i]
        T.append(row)
    basis = [n + i for i in range(m)]
    for k, i in enumerate(art):
        T[i][n + m + k] = 1.0
        basis[i] = n + m + k

    def pivot(r, col):
        pv = T[r][col]
        T[r] = [v / pv for v in T[r]]
        for i in range(len(T)):
            if i != r and abs(T[i][col]) > 0.0:
                f = T[i][col]
                Ti, Tr = T[i], T[r]
                T[i] = [a - f * bb for a, bb in zip(Ti, Tr)]
        basis[r] = col

    def run(obj, allowed):
        # obj: cost per column (maximise); reduced costs computed each iteration
        for _ in range(5000):
            cb = [obj[basis[i]] for i in range(len(T))]
            enter = None
            for j in allowed:
                rc = obj[j] - sum(cb[i] * T[i][j] for i in range(len(T)))
                if rc > eps:
                    enter = j
                    break                                   # Bland: first improving
            if enter is None:
                return True
            best, r = None, None
            for i in range(len(T)):
                if T[i][enter] > eps:
                    ratio = T[i][-1] / T[i][enter]
                    if best is None or ratio < best - 1e-12 or \
                            (abs(ratio - best) <= 1e-12 and basis[i] < basis[r]):
                        best, r = ratio, i
            if r is None:
                return False                                # unbounded
            pivot(r, enter)
        return True

    if na:
        obj1 = [0.0] * (n + m) + [-1.0] * na
        run(obj1, list(range(ncol)))
        infeas = sum(T[i][-1] for i in range(len(T)) if basis[i] >= n + m)
        if infeas > 1e-7 * (1 + max(abs(v) for v in b)):
            return None
        for i in range(len(T)):                             # drive artificials out
            if basis[i] >= n + m:
                for j in range(n + m):
                    if abs(T[i][j]) > eps:
                        pivot(i, j)
                        break
    obj2 = list(c) + [0.0] * (m + na)
    if not run(obj2, list(range(n + m))):
        return None
    y = [0.0] * n
    for i, bi in enumerate(basis):
        if bi < n:
            y[bi] = T[i][-1]
    return y


def _base_edge(block, cen=None, tol=1e-6):
    """Support edge of an end block: its lowest near-horizontal edge (within
    PAR_ANGLE), ordered left -> right. No exact horizontality or shared ground line
    is needed. Falls back to the lowest vertex (a point support)."""
    sin_lim = math.sin(math.radians(PAR_ANGLE))
    cand = []
    for p0, p1 in _edges(block["poly"]):
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        if L > tol and abs(p1[1] - p0[1]) / L <= sin_lim:
            cand.append((0.5 * (p0[1] + p1[1]), -L, (p0, p1) if p0[0] <= p1[0] else (p1, p0)))
    if not cand:
        v = min(block["poly"], key=lambda q: q[1])
        return (v, v)
    vlow = min(c[0] for c in cand)
    size = math.sqrt(max(block["area"], 0.0))
    near = [c for c in cand if c[0] <= vlow + GAP_FRAC * size]
    return min(near, key=lambda c: (c[1], c[0]))[2]          # longest of the lowest


def _z_on_edge(e, u):
    (x0, z0), (x1, z1) = e
    return z0 if abs(x1 - x0) < 1e-12 else z0 + (z1 - z0) * (u - x0) / (x1 - x0)


def thrust_bounds(blocks, rho, depth, A=None, B=None, area_to_ft2=1.0, tol=1e-6,
                  ecc_lim=1.0, mu=None):
    """Minimum and maximum thrust lines that fit inside the geometry.
    ecc_lim : 1.0 = anywhere inside each joint, 1/3 = middle third.
    mu      : if given, joints must not slide either.
    A, B    : fixed support points (else free along the base of the end blocks).
    Returns (res_min, res_max, info); res_* are solve_thrust() results or None."""
    blocks = sorted(blocks, key=lambda b: (b["cen"][0], -b["cen"][1]))
    W = [b["area"] * area_to_ft2 * depth * rho / 1000.0 for b in blocks]
    xs = [b["cen"][0] for b in blocks]
    Wt = sum(W)
    n = len(blocks)

    # contacts as (e_mid, half-length, unit normal pointing "downstream", Wc, Sx)
    contacts = []

    def add_contact(seg, n_hint_from, Wc, Sx, fixed=None, normal=None):
        if fixed is not None:                                # a fixed point
            contacts.append((fixed, 0.0, None, Wc, Sx))
            return
        if normal is not None:                               # from find_contact
            (a0, a1) = seg
            mx, mz = 0.5 * (a0[0] + a1[0]), 0.5 * (a0[1] + a1[1])
            L = math.hypot(a1[0] - a0[0], a1[1] - a0[1])
            contacts.append(((mx, mz), 0.5 * L * ecc_lim, normal, Wc, Sx))
            return
        (a0, a1) = seg
        mx, mz = 0.5 * (a0[0] + a1[0]), 0.5 * (a0[1] + a1[1])
        dx, dz = a1[0] - a0[0], a1[1] - a0[1]
        L = math.hypot(dx, dz)
        nx, nz = dz / L, -dx / L
        # normal must point away from n_hint_from (the "upstream" side)
        if (mx - n_hint_from[0]) * nx + (mz - n_hint_from[1]) * nz < 0:
            nx, nz = -nx, -nz
        contacts.append(((mx, mz), 0.5 * L * ecc_lim, (nx, nz), Wc, Sx))

    info = dict(missing=[])
    # left support: ground -> block 0 (upstream = below the base)
    e = _base_edge(blocks[0], blocks[0]["cen"], tol)
    if A is None and e[0] == e[1]:
        A = e[0]                                             # point support
    if A is None:
        c0 = blocks[0]["cen"]
        add_contact(e, (c0[0], 2 * e[0][1] - c0[1]), 0.0, 0.0)
    else:
        add_contact(None, None, 0.0, 0.0, fixed=A)
    Wc = Sx = 0.0
    for k in range(n - 1):
        Wc += W[k]
        Sx += W[k] * xs[k]
        con = find_contact(blocks[k], blocks[k + 1], tol)
        if con is None:
            info["missing"].append(k)
            continue
        add_contact(con["seg"], None, Wc, Sx, normal=con["n"])
    Wc += W[-1]
    Sx += W[-1] * xs[-1]
    e = _base_edge(blocks[-1], blocks[-1]["cen"], tol)
    if B is None and e[0] == e[1]:
        B = e[0]
    if B is None:
        add_contact(e, blocks[-1]["cen"], Wc, Sx)          # block -> ground
    else:
        add_contact(None, None, Wc, Sx, fixed=B)

    # constraints  a.x + c >= 0
    G = []

    def moment_row(p, Wc_, Sx_):
        # m(p) = H*pz - VA*px + MA + (px*Wc - Sx)
        return [p[1], -p[0], 1.0], p[0] * Wc_ - Sx_

    for mid, h, nrm, Wc_, Sx_ in contacts:
        if nrm is None:                                      # fixed point: m = 0
            a, c = moment_row(mid, Wc_, Sx_)
            G.append((a, c))
            G.append(([-v for v in a], -c))
            continue
        nx, nz = nrm
        tx, tz = nz, -nx                                     # t x n = +1
        e1 = (mid[0] - h * tx, mid[1] - h * tz)
        e2 = (mid[0] + h * tx, mid[1] + h * tz)
        a, c = moment_row(e1, Wc_, Sx_)
        G.append((a, c))                                     # m(e1) >= 0
        a, c = moment_row(e2, Wc_, Sx_)
        G.append(([-v for v in a], -c))                      # m(e2) <= 0
        fn_a, fn_c = [nx, nz, 0.0], -nz * Wc_                # F.n
        G.append((fn_a, fn_c))
        if mu is not None:
            ft_a, ft_c = [tx, tz, 0.0], -tz * Wc_            # F.t
            G.append(([mu * p - q for p, q in zip(fn_a, ft_a)], mu * fn_c - ft_c))
            G.append(([mu * p + q for p, q in zip(fn_a, ft_a)], mu * fn_c + ft_c))

    # bounds: 0 <= H <= big, |VA| <= big, |MA| <= bigM
    span = max(abs(p[i]) for b in blocks for p in b["poly"] for i in (0, 1)) + 1.0
    big = 1e3 * Wt
    lo = [0.0, -big, -big * span * 2]
    hi = [big, big, big * span * 2]
    # A y <= b with x = y + lo:   -(a.y) <= c + a.lo
    Am = [[-v for v in a] for a, c in G]
    bm = [c + sum(ai * li for ai, li in zip(a, lo)) for a, c in G]
    for j in range(3):
        row = [0.0] * 3
        row[j] = 1.0
        Am.append(row)
        bm.append(hi[j] - lo[j])

    out = []
    for sense in (-1.0, 1.0):                                # min H, then max H
        y = lp_max([sense, 0.0, 0.0], Am, bm)
        if y is None:
            out.append(None)
            continue
        H, VA, MA = (yi + li for yi, li in zip(y, lo))
        if H >= 0.999 * big:
            info["unbounded"] = True
            out.append(None)
            continue
        if H <= 1e-9 * Wt:
            out.append(None)
            info["zero_H"] = True
            continue
        out.append(_res_from_reaction(blocks, rho, depth, H, VA, MA, A, B,
                                      area_to_ft2, tol, mu if mu is not None else 0.6,
                                      W, xs))
    info["ecc_lim"] = ecc_lim
    info["mu"] = mu
    return out[0], out[1], info


def _line_pt(F, M):
    """a point on the line of action {p : p x F = M} (closest to the origin)."""
    f2 = F[0] ** 2 + F[1] ** 2
    return (M * F[1] / f2, -M * F[0] / f2)


def _res_from_reaction(blocks, rho, depth, H, VA, MA, A, B, area_to_ft2, tol, mu, W, xs):
    """Turn an LP solution (H, VA, MA) into support points and a full solve_thrust()."""
    Wt, Sx = sum(W), sum(w * x for w, x in zip(W, xs))
    if A is None:
        e = _base_edge(blocks[0], None, tol)
        F = (H, VA)
        p0 = _line_pt(F, MA)
        A, _ = line_segment_hit(p0, (p0[0] + F[0], p0[1] + F[1]), e[0], e[1])
    if B is None:
        e = _base_edge(blocks[-1], None, tol)
        F = (H, VA - Wt)
        p0 = _line_pt(F, MA - Sx)
        B, _ = line_segment_hit(p0, (p0[0] + F[0], p0[1] + F[1]), e[0], e[1])
    return solve_thrust(blocks, rho, depth, A=A, B=B, H=H, area_to_ft2=area_to_ft2,
                        tol=tol, mu=mu)


def force_diagram(res, O, s):
    """Load line from O downward, pole H*s left and VA*s below O (all in (u, v))."""
    ou, ov = O
    load_pts, cum = [(ou, ov)], 0.0
    for w in res["W"]:
        cum += w
        load_pts.append((ou, ov - cum * s))
    pole = (ou - res["H"] * s, ov - res["VA"] * s)
    return load_pts, pole


def report(res):
    L = []
    L.append("Blocks: %d   total weight = %.3f kips" % (len(res["W"]), res["Wt"]))
    for i, (w, b) in enumerate(zip(res["W"], res["blocks"])):
        L.append("  block %2d  W = %8.3f k   centroid u = %.3f" % (i, w, b["cen"][0]))
    via_c = "  (solved through C)" if res["C"] else ""
    L.append("H   (horizontal thrust) = %.3f kips%s" % (res["H"], via_c))
    if res.get("auto"):
        L.append("    (auto: minimum-eccentricity search)")
    L.append("V_A = %.3f kips   V_B = %.3f kips" % (res["VA"], res["VB"]))
    L.append("A = (%.3f, %.3f)   B = (%.3f, %.3f)" % (res["A"] + res["B"]))
    L.append("Max thrust-line force   = %.3f kips" % max(res["seg_forces"]))
    bad = 0
    L.append("Joint check (ecc: 0 = centre, 1 = edge; %s):" %
             ("sliding if F_t/F_n > mu = %g" % res["mu"] if res["mu"] is not None
              else "friction not checked - set mu"))
    for j in res["joints"]:
        if j["seg"] is None:
            L.append("  joint %2d-%2d  blocks do not touch (gap > GAP_FRAC x block size)" %
                     (j["k"], j["k"] + 1))
            bad += 1
        elif j["pt"] is None:
            L.append("  joint %2d-%2d  thrust parallel to joint" % (j["k"], j["k"] + 1))
            bad += 1
        else:
            flag = []
            if not j["inside"]:
                flag.append("OUTSIDE -> hinge")
            if res["mu"] is not None and j["slide"] > res["mu"]:
                flag.append("SLIDES (needs mu >= %.2f)" % j["slide"])
            bad += 0 if j["ok"] else 1
            if j.get("kind") == "point":
                flag.insert(0, "point contact")
            L.append("  joint %2d-%2d  ecc = %.2f  F_t/F_n = %.2f  %s" %
                     (j["k"], j["k"] + 1, j["ecc"], j["slide"], ", ".join(flag) or "ok"))
    L.append("RESULT: %s   (max ecc = %.2f; <= 0.33 = middle third)" %
             (("thrust line inside all joints" + (", no sliding" if res["mu"] is not None else ""))
              if bad == 0 else
              "%d joint(s) fail" % bad, res["max_ecc"]))
    return "\n".join(L)


def report_bounds(rmin, rmax, info):
    L = ["", "Min / max thrust lines that fit (ecc_lim = %.3g%s):" %
         (info["ecc_lim"],
          ", no sliding at mu = %g" % info["mu"] if info["mu"] is not None else "")]
    if rmin is None or rmax is None:
        if info.get("unbounded"):
            L.append("  maximum thrust is unbounded (check the support edges)")
        else:
            L.append("  NO thrust line fits inside the geometry -> not stable under self-weight")
        return "\n".join(L)
    for nm, r in (("min", rmin), ("max", rmax)):
        touch = [j["k"] for j in r["joints"]
                 if j["ecc"] is not None and j["ecc"] >= info["ecc_lim"] - 1e-6]
        sl = [j["k"] for j in r["joints"] if info["mu"] is not None and j["slide"] is not None
              and j["slide"] >= info["mu"] - 1e-6]
        L.append("  H_%s = %.3f kips   A = (%.3f, %.3f)  B = (%.3f, %.3f)   touches joints %s%s" %
                 ((nm, r["H"]) + r["A"] + r["B"] +
                  (touch, ("   at friction limit %s" % sl) if sl else "")))
    L.append("  H_max / H_min = %.2f" % (rmax["H"] / rmin["H"]))
    if info["missing"]:
        L.append("  WARNING: no contact found after blocks %s (not constrained)" % info["missing"])
    return "\n".join(L)



# --------------------------------------------------------------------------------
# Grasshopper / RhinoCommon wrapper
# --------------------------------------------------------------------------------
try:
    import Rhino
    import Rhino.Geometry as rg
    _IN_RHINO = True
except ImportError:
    _IN_RHINO = False


def _gh_main(g):
    curves = [c for c in (g.get("crvs") or []) if c is not None]
    if not curves:
        raise ValueError("connect closed block curves to 'crvs'")
    _rho = g.get("rho") if g.get("rho") is not None else 120.0
    _depth = g.get("depth") if g.get("depth") is not None else 1.0
    _mu = g.get("mu")
    _ecc = g.get("ecc_lim") if g.get("ecc_lim") is not None else 1.0
    _H = g.get("H")

    doc = Rhino.RhinoDoc.ActiveDoc
    mtol = doc.ModelAbsoluteTolerance if doc else 0.001
    try:
        lf = Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem, Rhino.UnitSystem.Feet)
    except Exception:
        lf = 1.0
    a2 = lf * lf
    tol = mtol * 10

    # --- drawing plane ------------------------------------------------------------
    bb = rg.BoundingBox.Empty
    for c in curves:
        bb = rg.BoundingBox.Union(bb, c.GetBoundingBox(True))
    ext = (bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y, bb.Max.Z - bb.Min.Z)
    flat = max(ext) * 1e-6 + mtol
    if ext[1] <= flat:
        ui, vi, wi = 0, 2, 1                                   # XZ, gravity -Z
    elif ext[0] <= flat:
        ui, vi, wi = 1, 2, 0                                   # YZ, gravity -Z
    elif ext[2] <= flat:
        ui, vi, wi = 0, 1, 2                                   # XY, gravity -Y
    else:
        raise ValueError("block curves must lie in the XZ, YZ or XY plane")
    w0 = (bb.Min.X, bb.Min.Y, bb.Min.Z)[wi]

    def to2(p):
        return ((p.X, p.Y, p.Z)[ui], (p.X, p.Y, p.Z)[vi])

    def to3(uv):
        c = [0.0, 0.0, 0.0]
        c[ui], c[vi], c[wi] = uv[0], uv[1], w0
        return rg.Point3d(c[0], c[1], c[2])

    # --- blocks -------------------------------------------------------------------
    blocks = []
    for c in curves:
        if not c.IsClosed:
            raise ValueError("all block curves must be closed")
        amp = rg.AreaMassProperties.Compute(c)
        ok, pl = c.TryGetPolyline()
        if not ok:
            pl = c.ToPolyline(mtol, 0.05, 0, 0).ToPolyline()
        poly = [to2(p) for p in pl]
        if len(poly) > 1 and poly[0] == poly[-1]:
            poly = poly[:-1]
        blocks.append(dict(area=amp.Area, cen=to2(amp.Centroid), poly=poly))

    sup = [to2(p) for p in (g.get("supports") or []) if p is not None]
    A = sup[0] if len(sup) > 0 else None
    B = sup[1] if len(sup) > 1 else None

    # --- selected line: given H, or auto ----------------------------------------
    if _H is None:
        res = find_admissible(blocks, _rho, _depth, A=A, B=B, area_to_ft2=a2, tol=tol, mu=_mu)
    else:
        res = solve_thrust(blocks, _rho, _depth, A=A, B=B, H=_H, area_to_ft2=a2, tol=tol, mu=_mu)

    # --- min / max thrust ---------------------------------------------------------
    try:
        rmin, rmax, binfo = thrust_bounds(blocks, _rho, _depth, A=A, B=B, area_to_ft2=a2,
                                          tol=tol, ecc_lim=_ecc, mu=_mu)
    except ValueError as e:
        rmin = rmax = None
        binfo = dict(ecc_lim=_ecc, mu=_mu, missing=[], error=str(e))
    lines = [res, rmin, rmax]

    # --- force diagram (shared load line, one pole per line) -----------------------
    umin, vmin = to2(bb.Min)
    umax, vmax = to2(bb.Max)
    height, width = vmax - vmin, umax - umin
    s = 0.75 * height / res["Wt"]                              # model units per kip
    Hmax = max(abs(r["H"]) for r in lines if r is not None)
    O2 = (umax + 0.3 * width + Hmax * s, vmax)

    o = {}
    load2, _ = force_diagram(res, O2, s)
    load3 = [to3(p) for p in load2]
    o["load_line"] = rg.PolylineCurve(load3)
    o["W"] = res["W"]
    o["H"], o["thrust"], o["poles"], o["rays"] = [], [], [], []
    for r in lines:
        if r is None:
            o["H"].append(None); o["thrust"].append(None); o["poles"].append(None)
            o["rays"].append([])
            continue
        _, pole2 = force_diagram(r, O2, s)
        pole3 = to3(pole2)
        o["H"].append(r["H"])
        o["thrust"].append(rg.PolylineCurve([to3(p) for p in r["thrust"]]))
        o["poles"].append(pole3)
        o["rays"].append([rg.Line(pole3, p) for p in load3])

    # --- labels -------------------------------------------------------------------
    dots = []

    def dot(text, uv):
        dots.append(rg.TextDot(text, to3(uv)))

    for i, w in enumerate(res["W"]):
        dot("W%d %.2fk" % (i, w), (O2[0] + 0.04 * width, 0.5 * (load2[i][1] + load2[i + 1][1])))
    pole0 = to2(o["poles"][0])
    for p, f in zip(load2, res["seg_forces"]):                # force in each ray
        dot("%.2fk" % f, (0.5 * (p[0] + pole0[0]), 0.5 * (p[1] + pole0[1])))
    for nm, r in zip(("H", "H_min", "H_max"), lines):
        if r is not None:
            _, p2 = force_diagram(r, O2, s)
            dot("%s %.2fk" % (nm, r["H"]), p2)
    for j in res["joints"]:
        if j["pt"] is not None:
            dot(("ok %.2f" if j["ok"] else "X %.2f") % j["ecc"], j["pt"])
    o["labels"] = dots

    o["joint_draw"] = [(to3(j["pt"]), j["ok"]) for j in res["joints"] if j["pt"] is not None]
    o["out"] = report(res) + report_bounds(rmin, rmax, binfo)
    if binfo.get("error"):
        o["out"] += "\n  min/max not computed: " + binfo["error"]
    o["ok"] = all(j["ok"] for j in res["joints"])
    return o


# Preview colours (R, G, B) - edit freely
COLORS = {
    "selected": (0, 150, 70),      # green : given-H / auto thrust line
    "min": (30, 100, 210),         # blue  : minimum-thrust line
    "max": (210, 30, 45),          # red   : maximum-thrust line
    "load": (40, 40, 40),          # load line
    "joint_ok": (0, 150, 70),      # joint crossing inside the contact
    "joint_bad": (255, 140, 0),    # joint crossing outside / sliding
}
_KEYS = ("selected", "min", "max")

try:
    import System
    import System.Drawing
    import Grasshopper
except ImportError:                       # outside Rhino: stubs so the core can be tested
    import types as _types
    Grasshopper = _types.SimpleNamespace(Kernel=_types.SimpleNamespace(GH_ScriptInstance=object))
    System = None


def _col(key):
    return System.Drawing.Color.FromArgb(*COLORS[key])


def _as_tree(branches):
    try:
        from ghpythonlib import treehelpers
        return treehelpers.list_to_tree(branches)
    except Exception:
        return [ln for branch in branches for ln in branch]


def _set_message(o):
    try:
        ghenv.Component.Message = ("OK" if o["ok"] else "FAIL") + "  H=%.2fk" % o["H"][0]
    except Exception:
        pass


# Fallback: if the component runs this file in plain SCRIPT mode (inputs are globals),
# compute anyway so the outputs and report still work (colour preview needs SDK mode).
if _IN_RHINO and "ghenv" in globals() and "crvs" in globals():
    try:
        _o = _gh_main(globals())
        W, Hs, thrust, load_line = _o["W"], _o["H"], _o["thrust"], _o["load_line"]
        poles, rays, labels = _o["poles"], _as_tree(_o["rays"]), _o["labels"]
        print(_o["out"])
        print("\n(script mode: colour preview is off - see README, 'SDK mode')")
        _set_message(_o)
    except Exception as _e:
        ghenv.Component.Message = "ERROR"
        ghenv.Component.AddRuntimeMessage(
            Grasshopper.Kernel.GH_RuntimeMessageLevel.Error, str(_e))
        print("ERROR:", _e)


# --------------------------------------------------------------------------------
# SDK-mode component (must stay the LAST block of the file, shaped like Rhino 8's
# template: Grasshopper calls RunScript, then DrawViewportWires for the colours).
# If your Rhino refuses SDK mode, delete everything from "class GSThrustLine" to the
# end: the script-mode block above still computes everything (no colour preview).
# --------------------------------------------------------------------------------
class GSThrustLine(Grasshopper.Kernel.GH_ScriptInstance):
    def RunScript(self, crvs, rho, depth, H, supports, ecc_lim, mu):
        self._o = None
        try:
            ghenv.Component.Message = "running"
        except Exception:
            pass
        o = _gh_main(dict(crvs=crvs, rho=rho, depth=depth, H=H, supports=supports,
                          ecc_lim=ecc_lim, mu=mu))
        self._o = o
        print(o["out"])
        _set_message(o)
        return o["W"], o["H"], o["thrust"], o["load_line"], o["poles"], \
            _as_tree(o["rays"]), o["labels"]

    @property
    def ClippingBox(self):
        bb = rg.BoundingBox.Empty
        o = getattr(self, "_o", None)
        if o:
            for c in [c for c in o["thrust"] if c is not None] + [o["load_line"]]:
                bb = rg.BoundingBox.Union(bb, c.GetBoundingBox(True))
            for p in o["poles"]:
                if p is not None:
                    bb = rg.BoundingBox.Union(bb, rg.BoundingBox(p, p))
        return bb

    def DrawViewportWires(self, args):
        o = getattr(self, "_o", None)
        if not o:
            return
        d = args.Display
        d.DrawCurve(o["load_line"], _col("load"), 3)
        for key, crv, pole, rays in zip(_KEYS, o["thrust"], o["poles"], o["rays"]):
            if crv is None:
                continue
            c = _col(key)
            for ln in rays:
                d.DrawLine(ln, c, 1)
            d.DrawCurve(crv, c, 4 if key == "selected" else 3)
            d.DrawPoint(pole, Rhino.Display.PointStyle.RoundSimple, 5, c)
        for pt, ok in o["joint_draw"]:
            d.DrawPoint(pt, Rhino.Display.PointStyle.RoundSimple, 4,
                        _col("joint_ok" if ok else "joint_bad"))
