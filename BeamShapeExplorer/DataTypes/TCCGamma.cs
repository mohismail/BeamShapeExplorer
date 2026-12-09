using System;
using System.Collections.Generic;
using System.Text;

namespace BeamShapeExplorer.DataTypes
{
    public enum TCCStage
    {
        /// <summary>Composite, instantaneous (t = 0) stiffness.</summary>
        ShortTerm = 0,
        /// <summary>Construction stage: wet concrete carried by the timber section alone (gamma1 = 0).</summary>
        Construction = 1,
        /// <summary>Composite, final (t = inf): E/(1+psi2*kdef), K/(1+psi2*kdef,conn).</summary>
        LongTerm = 2
    }

    /// <summary>Inputs for one section analysis. Internal units: N, mm, MPa.</summary>
    public class TCCAnalysisInput
    {
        public TCCSection Section;
        public TCCMaterial Concrete, Web, Flange; // Flange may be null -> same as Web

        /// <summary>Concrete-timber connector slip modulus per connector (N/mm).</summary>
        public double K1;
        /// <summary>Concrete-timber connector spacing (mm). For continuous connectors give K1 per s1 length.</summary>
        public double S1;
        /// <summary>Design capacity of one concrete-timber connector (N); 0 = not checked.</summary>
        public double F1Rd;
        /// <summary>Web-flange connector slip modulus (N/mm); &lt;= 0 means glued (gamma3 = 1).</summary>
        public double K3;
        /// <summary>Web-flange connector spacing (mm).</summary>
        public double S3;
        /// <summary>Hole diameter in the web connector row (mm), e.g. perforated-web connector; 0 = none.</summary>
        public double HoleD;

        public double L;  // span (mm)
        public double M;  // bending moment (Nmm), sagging positive
        public double V;  // shear force (N)

        public TCCStage Stage = TCCStage.ShortTerm;
        public double Psi2 = 0.3;
    }

    public class TCCCheck
    {
        public string Name;
        public double Demand, Capacity;
        public string Unit;
        public double Utilisation { get { return Capacity > 0 ? Demand / Capacity : double.PositiveInfinity; } }
        /// <summary>Normalised constraint in %: (R - E) / R * 100, positive = satisfied.</summary>
        public double Constraint { get { return Capacity > 0 ? (Capacity - Demand) / Capacity * 100.0 : -100.0; } }

        public TCCCheck(string name, double demand, double capacity, string unit)
        {
            Name = name; Demand = demand; Capacity = capacity; Unit = unit;
        }

        public override string ToString()
        {
            return string.Format("{0}: {1:0.###} / {2:0.###} {3}  (u = {4:0.000}, c = {5:0.0} %)",
                Name, Demand, Capacity, Unit, Utilisation, Constraint);
        }
    }

    public class TCCPartResult
    {
        public string Name;
        public double E, Area, Zc, I, Gamma, A;      // A = a_i, distance part centroid -> neutral axis (+ above)
        public double SigmaTop, SigmaBottom;         // extreme fibre stresses (MPa), tension positive
        public double SigmaAxial, SigmaBending;      // Annex B split: gamma*E*a*M/EI and max |E*M*(z-zc)/EI|
        public double MassPerM, CarbonPerM;          // kg/m, kgCO2e/m
    }

    public class TCCResult
    {
        public List<TCCPartResult> Parts = new List<TCCPartResult>();
        public double EIeff;       // N mm2
        public double ZNA;         // mm from timber underside
        public double TauWebMax;   // MPa
        public double ZTauWebMax;  // mm
        public double TauGlue;     // MPa, web-flange glue line (0 if no glued flange)
        public double F1, F3;      // N per connector
        public double ShearFlowInterface; // N/mm, slab-timber interface
        public List<TCCCheck> Checks = new List<TCCCheck>();
        public List<string> Notes = new List<string>();

        public double MassPerM { get { double s = 0; foreach (var p in Parts) s += p.MassPerM; return s; } }
        public double CarbonPerM { get { double s = 0; foreach (var p in Parts) s += p.CarbonPerM; return s; } }

        public string Report()
        {
            StringBuilder sb = new StringBuilder();
            sb.AppendLine(string.Format("EI_eff = {0:0.000} kNm2, z_NA = {1:0.0} mm", EIeff / 1e9, ZNA));
            foreach (var p in Parts)
                sb.AppendLine(string.Format("{0}: E = {1:0} MPa, A = {2:0} mm2, gamma = {3:0.000}, a = {4:0.0} mm, " +
                    "sigma top/bot = {5:0.00}/{6:0.00} MPa", p.Name, p.E, p.Area, p.Gamma, p.A, p.SigmaTop, p.SigmaBottom));
            sb.AppendLine(string.Format("tau_web,max = {0:0.000} MPa at z = {1:0.0} mm, tau_glue = {2:0.000} MPa",
                TauWebMax, ZTauWebMax, TauGlue));
            sb.AppendLine(string.Format("F1 = {0:0.00} kN/connector, F3 = {1:0.00} kN/connector", F1 / 1e3, F3 / 1e3));
            foreach (var c in Checks) sb.AppendLine(c.ToString());
            foreach (var n in Notes) sb.AppendLine("Note: " + n);
            return sb.ToString();
        }
    }

    /// <summary>
    /// EN 1995-1-1 Annex B gamma method generalised to arbitrary part shapes:
    /// part centroids/inertias come from the actual polygons, so T, I, box and trough
    /// (inclined web) sections are handled without the "symmetric about own centroid" assumption.
    /// Part 1 = concrete slab (gamma1 &lt; 1), part 2 = webs (gamma2 = 1, reference),
    /// part 3 = bottom flange (gamma3 = 1 if glued, else from its own connector).
    /// </summary>
    public static class TCCGamma
    {
        public static double Gamma(double E, double A, double K, double s, double L)
        {
            if (K <= 0 || s <= 0 || L <= 0 || E <= 0 || A <= 0) return 0;
            return 1.0 / (1.0 + Math.PI * Math.PI * E * A * s / (K * L * L));
        }

        public static TCCResult Analyse(TCCAnalysisInput inp)
        {
            TCCSection sec = inp.Section;
            TCCMaterial mc = inp.Concrete, mw = inp.Web, mf = inp.Flange ?? inp.Web;
            TCCResult r = new TCCResult();

            double psi2 = inp.Psi2;
            bool longTerm = inp.Stage == TCCStage.LongTerm;
            bool construction = inp.Stage == TCCStage.Construction;

            // Stage-dependent moduli and slip moduli (EN 1995-1-1 2.3.2.2)
            double fC = longTerm ? 1.0 / (1.0 + psi2 * mc.Kdef) : 1.0;
            double fW = longTerm ? 1.0 / (1.0 + psi2 * mw.Kdef) : 1.0;
            double fF = longTerm ? 1.0 / (1.0 + psi2 * mf.Kdef) : 1.0;
            double kdefC1 = 2.0 * Math.Sqrt(Math.Max(0, mc.Kdef * mw.Kdef));   // concrete-timber connection
            double kdefC3 = 2.0 * Math.Sqrt(Math.Max(0, mw.Kdef * mf.Kdef));   // web-flange connection
            double K1 = inp.K1 * (longTerm ? 1.0 / (1.0 + psi2 * kdefC1) : 1.0);
            double K3 = inp.K3 * (longTerm ? 1.0 / (1.0 + psi2 * kdefC3) : 1.0);

            double Ec = construction ? 0 : mc.E * fC;
            double Ew = mw.E * fW;
            double Ef = mf.E * fF;

            List<TCCPart> parts = sec.Parts;
            int n = parts.Count;
            double[] E = new double[n], g = new double[n];
            TCCMaterial[] mats = new TCCMaterial[n];
            for (int i = 0; i < n; i++)
            {
                switch (parts[i].Role)
                {
                    case TCCPartRole.Slab:
                        E[i] = Ec; mats[i] = mc;
                        g[i] = construction ? 0 : Gamma(Ec, parts[i].Area, K1, inp.S1, inp.L);
                        break;
                    case TCCPartRole.Web:
                        E[i] = Ew; mats[i] = mw; g[i] = 1.0;
                        break;
                    default:
                        E[i] = Ef; mats[i] = mf;
                        g[i] = inp.K3 <= 0 ? 1.0 : Gamma(Ef, parts[i].Area, K3, inp.S3, inp.L);
                        break;
                }
            }

            // Neutral axis and effective bending stiffness (Annex B, eq. B.1-B.5 generalised)
            double sEA = 0, sEAz = 0;
            for (int i = 0; i < n; i++) { sEA += g[i] * E[i] * parts[i].Area; sEAz += g[i] * E[i] * parts[i].Area * parts[i].Zc; }
            double zNA = sEAz / sEA;
            double EI = 0;
            double[] a = new double[n];
            for (int i = 0; i < n; i++)
            {
                a[i] = parts[i].Zc - zNA;
                EI += E[i] * parts[i].I + g[i] * E[i] * parts[i].Area * a[i] * a[i];
            }
            r.EIeff = EI; r.ZNA = zNA;

            double M = inp.M, V = Math.Abs(inp.V);

            // Normal stresses at the true extreme fibres of every part (tension positive, sagging M > 0)
            for (int i = 0; i < n; i++)
            {
                TCCPart p = parts[i];
                TCCPartResult pr = new TCCPartResult
                {
                    Name = p.Name, E = E[i], Area = p.Area, Zc = p.Zc, I = p.I, Gamma = g[i], A = a[i]
                };
                double k = E[i] * M / EI;
                pr.SigmaTop = -k * (g[i] * a[i] + (p.ZMax - p.Zc));
                pr.SigmaBottom = -k * (g[i] * a[i] + (p.ZMin - p.Zc));
                pr.SigmaAxial = -k * g[i] * a[i];
                pr.SigmaBending = Math.Abs(k) * Math.Max(p.ZMax - p.Zc, p.Zc - p.ZMin);
                pr.MassPerM = p.Area * 1e-6 * mats[i].Rho;
                pr.CarbonPerM = pr.MassPerM * mats[i].Carbon;
                r.Parts.Add(pr);
            }

            // Shear flow q(z) = V/EI * sum_i E_i [gamma_i a_i A_i,b + (z_i,b - z_i) A_i,b] over the part below z
            Func<double, double> q = zc =>
            {
                double s = 0;
                for (int i = 0; i < n; i++)
                {
                    double ab, zb;
                    parts[i].Below(zc, out ab, out zb);
                    if (ab <= 0) continue;
                    s += E[i] * (g[i] * a[i] * ab + (zb - parts[i].Zc) * ab);
                }
                return Math.Abs(V * s / EI);
            };

            double tw = sec.Tw * sec.Nw; // total web thickness normal to the webs
            double z0 = sec.HasFlange ? sec.Tf : 0, z1 = sec.H;
            int nScan = 200;
            double tMax = 0, zMax = z0;
            for (int j = 0; j <= nScan + 1; j++)
            {
                double z = j <= nScan ? z0 + (z1 - z0) * j / nScan : zNA;
                if (z < z0 || z > z1) continue;
                double t = q(z) / tw;
                if (t > tMax) { tMax = t; zMax = z; }
            }
            r.TauWebMax = tMax; r.ZTauWebMax = zMax;

            // Connector forces (EN 1995-1-1 B.5): F_i = gamma_i E_i A_i a_i s_i V / EI
            int iS = parts.FindIndex(p => p.Role == TCCPartRole.Slab);
            int iF = parts.FindIndex(p => p.Role == TCCPartRole.Flange);
            r.ShearFlowInterface = Math.Abs(g[iS] * E[iS] * parts[iS].Area * a[iS] * V / EI);
            r.F1 = r.ShearFlowInterface * inp.S1;
            if (iF >= 0)
            {
                double qF = Math.Abs(g[iF] * E[iF] * parts[iF].Area * a[iF] * V / EI);
                if (inp.K3 <= 0) r.TauGlue = qF / tw;
                else r.F3 = qF * inp.S3;
            }

            // ---------------- Checks ----------------
            TCCPartResult rs = r.Parts[iS];
            if (!construction)
            {
                double comp = Math.Max(0, -Math.Min(rs.SigmaTop, rs.SigmaBottom));
                r.Checks.Add(new TCCCheck("Slab compression", comp, mc.Fc, "MPa"));
                if (mc.Ft > 0)
                {
                    double ten = Math.Max(0, Math.Max(rs.SigmaTop, rs.SigmaBottom));
                    r.Checks.Add(new TCCCheck("Slab tension", ten, mc.Ft, "MPa"));
                }
                if (inp.F1Rd > 0) r.Checks.Add(new TCCCheck("Connector slab-timber", r.F1 / 1e3, inp.F1Rd / 1e3, "kN"));
            }

            for (int i = 0; i < n; i++)
            {
                if (parts[i].Role == TCCPartRole.Slab) continue;
                TCCPartResult pr = r.Parts[i];
                double ten = Math.Max(0, Math.Max(pr.SigmaTop, pr.SigmaBottom));
                double comp = Math.Max(0, -Math.Min(pr.SigmaTop, pr.SigmaBottom));
                if (mats[i].Ft > 0) r.Checks.Add(new TCCCheck(pr.Name + " tension", ten, mats[i].Ft, "MPa"));
                if (mats[i].Fc > 0) r.Checks.Add(new TCCCheck(pr.Name + " compression", comp, mats[i].Fc, "MPa"));
            }

            r.Checks.Add(new TCCCheck("Web shear (tau_max)", r.TauWebMax, mw.Fv, "MPa"));

            // EN 1995-1-1 9.1.1: thin-webbed beams
            double bw = sec.Tw, hw = sec.HwAlong;
            r.Checks.Add(new TCCCheck("Web slenderness h_w <= 70 b_w", hw, 70 * bw, "mm"));
            double hwNet = hw - Math.Max(0, inp.HoleD);
            double hfSum = sec.HasFlange ? sec.Tf : 0; // concrete slab is not a timber flange: top flange taken as 0
            double fac = 1 + 0.5 * hfSum / hwNet;
            double FvwRd = hwNet <= 35 * bw ? bw * hwNet * fac * mw.Fv : 35 * bw * bw * fac * mw.Fv;
            double cos = Math.Cos(sec.ThetaDeg * Math.PI / 180.0);
            double Vweb = V / sec.Nw / cos;
            r.Checks.Add(new TCCCheck("Web shear capacity EC5 9.1.1 (per web)", Vweb / 1e3, FvwRd / 1e3, "kN"));
            if (hwNet > 35 * bw) r.Notes.Add("h_w > 35 b_w: EC5 9.1.1 reduced web shear capacity applies; web buckling should be verified separately.");

            if (iF >= 0 && inp.K3 <= 0)
                r.Checks.Add(new TCCCheck("Glue line, flange rolling shear", r.TauGlue, mf.Fr, "MPa"));

            if (inp.HoleD > 0 && !construction)
            {
                if (inp.HoleD >= inp.S1) r.Notes.Add("Hole diameter >= connector spacing: no ligament left.");
                double lig = Math.Max(1e-9, inp.S1 - inp.HoleD);
                double tauLig = r.ShearFlowInterface * inp.S1 / lig / tw;
                r.Checks.Add(new TCCCheck("Web ligament shear at hole row", tauLig, mw.Fv, "MPa"));
            }

            if (construction) r.Notes.Add("Construction stage: slab carried as load only (E_c = 0, gamma1 = 0).");
            if (longTerm) r.Notes.Add("Long-term: E/(1+psi2*kdef) per material (concrete kdef = phi); connection kdef = 2*sqrt(kdef1*kdef2).");
            foreach (string w in sec.Warnings) r.Notes.Add(w);
            return r;
        }
    }
}
