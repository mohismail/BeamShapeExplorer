# TCC thin-walled plywood sections (Beam Shape Explorer › TCC)

Three components let the TCC shape-optimisation workflow (Ismail & Mayencourt, IASS-IWSS 2026)
use thin-walled plywood timber sections (T / I / box / trough: glued plywood webs + bottom flange,
concrete slab on top) instead of solid CLT/glulam.

They replace this chain in the TCC script (`250312_TCC_stress_model_paul_v5.gh`):

```
Section Builder → Surface Split → Area Moments → Expression (gamma, EIeff, stresses)
```

with

```
TCC Thin-Walled Section ─┐
TCC Concrete ────────────┼─→ TCC Gamma Analysis → EIeff (to deflection script), constraints (to Radical)
TCC Timber Panel (web) ──┤
TCC Timber Panel (flange, optional)
```

Every component works on one section per call (item access), so lists of depths / moments /
shears along the span give one result per analysis station, the same as the BSE load envelopes.

## Units

| Where | Units |
|---|---|
| Geometry inputs | m (BSE convention) |
| Materials | MPa, kg/m³, kgCO2e/kg |
| Slip modulus K | kN/mm per connector; for a continuous connector give the value per metre with s = 1 m |
| M, V, L | kN·m, kN, m |
| Outputs | EI_eff in kN·m²; a, z_NA in mm; stresses in MPa; connector force in kN |

## TCC Thin-Walled Section

Inputs: timber depth h (underside of flange to top of webs), slab thickness hc and width bc, interlayer d
(gap between web tops and slab, no stiffness), web thickness tw (normal to the web), number of webs nw,
web spacing sw (centre to centre at the bottom of the webs), web slope θ (from vertical; outer webs lean
outwards for θ > 0, i.e. a trough), bottom flange bf × tf (0 = no flange), preview plane.

The section is drawn with the top of the slab at the plane origin and depth along −Y of the plane, as in
Section Builder. Outputs: section object, slab / web / flange outlines, planar regions, part areas.

## TCC Gamma Analysis — method

EN 1995-1-1 Annex B, generalised to the real part shapes:

* Parts: 1 = slab (γ1 from K, s), 2 = webs (γ2 = 1, reference), 3 = bottom flange (γ3 = 1 if glued,
  i.e. K3 = 0, else from K3, s3). γi = 1 / (1 + π² Ei Ai si / (Ki L²)).
* Areas, centroids and second moments of every part come from the polygons, so no part is assumed
  symmetric about its own centroid (the `0.5·M/Ieff·E·h` simplification in the old Expression components).
* Neutral axis z_NA = Σ γi Ei Ai zi / Σ γi Ei Ai; ai = zi − z_NA;
  EI_eff = Σ (Ei Ii + γi Ei Ai ai²).
* Normal stress at height z in part i (tension +, sagging M > 0): σ = −Ei M (γi ai + z − zi) / EI_eff,
  evaluated at the true top and bottom fibres of every part.
* Shear flow at a horizontal cut: q(z) = V/EI_eff · Σ Ei [γi ai Ai,below + (zi,below − zi) Ai,below].
  The web shear stress q / (nw·tw) is scanned over the web height (and at the neutral axis) for τ_w,max.
  With a two-part rectangle section this gives Annex B eq. (B.9) exactly.
* Glue line (web–flange): τ_g = q(tf) / (nw·tw), checked against the rolling (planar) shear strength of the flange.
* Connector force (B.10): F1 = γ1 E1 A1 a1 s1 V / EI_eff.
* Perforated-web connector (hole diameter dh > 0, one hole per connector spacing): ligament shear
  τ = q_interface · s1 / (s1 − dh) / (nw·tw); the EC5 9.1.1 web capacity uses the net web depth h_w − dh.

### Checks and constraints

Each check gives a utilisation u = E/R and a constraint c = (R − E)/R · 100 % (positive = satisfied),
plus the governing (smallest) constraint `cMin` for Radical/DSE:

* slab compression (fc) and, if fct > 0, slab tension;
* webs and flange: extreme-fibre tension (ft) and compression (fc) — for webs enter in-plane (edgewise)
  bending-related strengths, EC5 9.1.1(7);
* web shear τ_w,max vs fv;
* EC5 9.1.1: h_w ≤ 70 b_w (h_w measured along the web) and web shear capacity per web
  (b_w h_w (1 + 0.5 h_f/h_w) fv, reduced to 35 b_w² (…) for h_w > 35 b_w). The whole V is given to the webs
  (V / nw / cos θ), and only the bottom flange is counted as h_f (the slab is not a timber flange); both are conservative;
* glue line rolling shear (glued flange only);
* connector force vs capacity (if FRd > 0);
* web ligament shear at the hole row (if dh > 0).

Web buckling is not checked; a Remark is shown when h_w > 35 b_w.

For the **Optimization Sampler** (Optimization tab), connect `u` with Constraint Limit `1` and type `<=`
(or `c` with limit `0` and type `>=`), and use `CO2` (kgCO2e/m) or the mass as the objective.
Each check stays a separate constraint, so the run CSV shows which one governs.

### Stages

| Stage | Meaning |
|---|---|
| 0 | Short-term composite (instantaneous moduli and K) |
| 1 | Construction: timber section alone carries wet concrete + construction load (E_c = 0, γ1 = 0). Give M, V for that load case. |
| 2 | Long-term composite: E_fin = E/(1 + ψ2·kdef) for each material (concrete uses its creep coefficient φ as kdef); K_fin = K/(1 + ψ2·kdef,conn) with kdef,conn = 2√(kdef,1·kdef,2) (EN 1995-1-1 2.3.2.2) |

Feed `EIeff` (kN·m²) of each station to the existing midpoint-integration deflection script.

## Materials

`TCC Timber Panel` defaults are **placeholders**, not design values. Replace them with declared values
(EN 12369-2 or manufacturer data) for the layup and orientation used, and set the EPD carbon factor.
`TCC Concrete` defaults: C30/37 mean values, 0.129 kgCO2e/kg (ICE, as in the TCC script).
All strengths are used as entered: give design values if the constraints are meant as design checks.

## Not yet done

* plywood material table (CSV) from APA PDS / EN 12369-2 and EPD carbon value;
* discrete panel thickness handling (snap / DSE sampler);
* fabrication limits (1220 × 2440 sheets, splices, nesting);
* Karamba3D shell validation and web buckling.

## Tests

`tests/TCCGammaTests.cs` checks the engine against hand calculations (two-part Annex B textbook case,
no-connection and rigid limits, glued I-section vs transformed section, trough web area). Run with Mono from
the repo root; the command is at the top of the file.
