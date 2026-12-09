using System;
using System.Collections.Generic;

namespace BeamShapeExplorer.DataTypes
{
    /// <summary>
    /// Closed polygon in the section plane. x = horizontal (mm), z = vertical, up positive (mm),
    /// z = 0 at the underside of the timber section.
    /// </summary>
    public class TCCPolygon
    {
        public List<double> X = new List<double>();
        public List<double> Z = new List<double>();

        public TCCPolygon() { }

        public TCCPolygon(double[] x, double[] z)
        {
            X.AddRange(x); Z.AddRange(z);
        }

        public static TCCPolygon Rectangle(double xMin, double xMax, double zMin, double zMax)
        {
            return new TCCPolygon(new[] { xMin, xMax, xMax, xMin }, new[] { zMin, zMin, zMax, zMax });
        }

        public int Count { get { return X.Count; } }

        /// <summary>Area, centroid height and second moment of area about the horizontal axis through the centroid.</summary>
        public void Properties(out double area, out double zc, out double ic)
        {
            double a = 0, sz = 0, szz = 0;
            int n = X.Count;
            for (int i = 0; i < n; i++)
            {
                int j = (i + 1) % n;
                double cr = X[i] * Z[j] - X[j] * Z[i];
                a += cr;
                sz += (Z[i] + Z[j]) * cr;
                szz += (Z[i] * Z[i] + Z[i] * Z[j] + Z[j] * Z[j]) * cr;
            }
            a *= 0.5; sz /= 6.0; szz /= 12.0;
            if (a < 0) { a = -a; sz = -sz; szz = -szz; }
            area = a;
            if (a <= 0) { zc = 0; ic = 0; return; }
            zc = sz / a;
            ic = szz - a * zc * zc;
        }

        public double ZMin { get { double m = double.MaxValue; foreach (double z in Z) m = Math.Min(m, z); return m; } }
        public double ZMax { get { double m = double.MinValue; foreach (double z in Z) m = Math.Max(m, z); return m; } }

        /// <summary>Part of the polygon with z &lt;= zCut (Sutherland-Hodgman against one half-plane).</summary>
        public TCCPolygon ClipBelow(double zCut)
        {
            TCCPolygon r = new TCCPolygon();
            int n = X.Count;
            for (int i = 0; i < n; i++)
            {
                int j = (i + 1) % n;
                bool inI = Z[i] <= zCut, inJ = Z[j] <= zCut;
                if (inI) { r.X.Add(X[i]); r.Z.Add(Z[i]); }
                if (inI != inJ)
                {
                    double t = (zCut - Z[i]) / (Z[j] - Z[i]);
                    r.X.Add(X[i] + t * (X[j] - X[i])); r.Z.Add(zCut);
                }
            }
            return r;
        }
    }

    public enum TCCPartRole { Slab = 0, Web = 1, Flange = 2 }

    /// <summary>One part of the Annex B composite section (slab, webs, or bottom flange).</summary>
    public class TCCPart
    {
        public string Name;
        public TCCPartRole Role;
        public List<TCCPolygon> Polygons = new List<TCCPolygon>();

        public double Area, Zc, I, ZMin, ZMax;

        public TCCPart(string name, TCCPartRole role) { Name = name; Role = role; }

        public void Update()
        {
            double a = 0, s = 0;
            List<double[]> props = new List<double[]>();
            ZMin = double.MaxValue; ZMax = double.MinValue;
            foreach (TCCPolygon p in Polygons)
            {
                double ai, zi, ii;
                p.Properties(out ai, out zi, out ii);
                props.Add(new[] { ai, zi, ii });
                a += ai; s += ai * zi;
                ZMin = Math.Min(ZMin, p.ZMin); ZMax = Math.Max(ZMax, p.ZMax);
            }
            Area = a;
            Zc = a > 0 ? s / a : 0;
            double I0 = 0;
            foreach (double[] pr in props) I0 += pr[2] + pr[0] * (pr[1] - Zc) * (pr[1] - Zc);
            I = I0;
            if (Polygons.Count == 0) { ZMin = 0; ZMax = 0; }
        }

        /// <summary>Area and centroid height of the portion of this part lying below zCut.</summary>
        public void Below(double zCut, out double area, out double zc)
        {
            double a = 0, s = 0;
            foreach (TCCPolygon p in Polygons)
            {
                TCCPolygon c = p.ClipBelow(zCut);
                if (c.Count < 3) continue;
                double ai, zi, ii;
                c.Properties(out ai, out zi, out ii);
                a += ai; s += ai * zi;
            }
            area = a; zc = a > 0 ? s / a : 0;
        }
    }

    /// <summary>
    /// Thin-walled plywood TCC section: concrete slab on top, n plywood webs (vertical or inclined),
    /// optional bottom flange glued under the webs. All dimensions in mm, z = 0 at timber underside.
    /// </summary>
    public class TCCSection
    {
        // Input geometry (mm, degrees)
        public double H;       // timber depth: underside of flange to top of webs
        public double Hc;      // slab thickness
        public double Bc;      // slab (effective) width
        public double D;       // interlayer / gap between web tops and slab underside (no stiffness)
        public double Tw;      // web thickness, measured normal to the web
        public int Nw;         // number of webs
        public double Sw;      // web spacing c/c measured at the flange (bottom of webs)
        public double ThetaDeg;// web slope from vertical; webs at x > 0 lean outwards (trough)
        public double Bf;      // bottom flange width
        public double Tf;      // bottom flange thickness

        public TCCPart Slab, Webs, Flange; // Flange null when Bf or Tf is 0
        public List<string> Warnings = new List<string>();

        public double Hw { get { return H - (HasFlange ? Tf : 0); } }        // vertical web height
        public double HwAlong { get { return Hw / Math.Cos(ThetaDeg * Math.PI / 180.0); } } // web depth along the web
        public bool HasFlange { get { return Flange != null; } }
        public double ZTimberTop { get { return H; } }
        public double ZSlabBottom { get { return H + D; } }
        public double ZTop { get { return H + D + Hc; } }

        public TCCSection(double h, double hc, double bc, double d, double tw, int nw, double sw,
            double thetaDeg, double bf, double tf)
        {
            H = h; Hc = hc; Bc = bc; D = Math.Max(0, d); Tw = tw; Nw = nw; Sw = sw;
            ThetaDeg = thetaDeg; Bf = bf; Tf = tf;
            Build();
        }

        public static string Validate(double h, double hc, double bc, double tw, int nw, double tf)
        {
            if (h <= 0) return "Timber depth h must be > 0";
            if (hc <= 0 || bc <= 0) return "Slab thickness and width must be > 0";
            if (tw <= 0) return "Web thickness must be > 0";
            if (nw < 1) return "Number of webs must be >= 1";
            if (tf >= h) return "Flange thickness must be smaller than the timber depth";
            return null;
        }

        void Build()
        {
            bool flange = Bf > 0 && Tf > 0;
            double z0 = flange ? Tf : 0;    // web bottom
            double z1 = H;                  // web top
            double th = ThetaDeg * Math.PI / 180.0;
            double tH = Tw / Math.Cos(th);  // horizontal thickness of an inclined web
            double dx = (z1 - z0) * Math.Tan(th);

            Slab = new TCCPart("Slab", TCCPartRole.Slab);
            Slab.Polygons.Add(TCCPolygon.Rectangle(-Bc / 2, Bc / 2, ZSlabBottom, ZTop));
            Slab.Update();

            Webs = new TCCPart("Webs", TCCPartRole.Web);
            for (int j = 0; j < Nw; j++)
            {
                double xb = (j - (Nw - 1) / 2.0) * Sw;          // web centre at bottom
                double sgn = Math.Abs(xb) < 1e-9 ? 0 : Math.Sign(xb);
                double xt = xb + sgn * dx;                       // web centre at top
                Webs.Polygons.Add(new TCCPolygon(
                    new[] { xb - tH / 2, xb + tH / 2, xt + tH / 2, xt - tH / 2 },
                    new[] { z0, z0, z1, z1 }));
            }
            Webs.Update();

            if (flange)
            {
                Flange = new TCCPart("Flange", TCCPartRole.Flange);
                Flange.Polygons.Add(TCCPolygon.Rectangle(-Bf / 2, Bf / 2, 0, Tf));
                Flange.Update();
            }

            // Geometric sanity checks (warnings only)
            if (Nw > 1 && Sw < tH) Warnings.Add("Webs overlap at the flange: increase web spacing");
            if (Nw > 1 && ThetaDeg < 0 && Sw - 2 * Math.Abs(dx) < tH) Warnings.Add("Inclined webs cross: reduce |slope|");
            double xOutB = (Nw - 1) / 2.0 * Sw + tH / 2;
            double xOutT = xOutB + (Nw > 1 ? dx : 0);
            if (flange && xOutB > Bf / 2 + 1e-6) Warnings.Add("Outer webs extend beyond the bottom flange width");
            if (Math.Max(xOutB, xOutT) > Bc / 2 + 1e-6) Warnings.Add("Webs extend beyond the slab width");
        }

        public List<TCCPart> Parts
        {
            get
            {
                List<TCCPart> l = new List<TCCPart> { Slab, Webs };
                if (Flange != null) l.Add(Flange);
                return l;
            }
        }

        public override string ToString()
        {
            return "TCC thin-walled section: h = " + H + " mm, slab " + Bc + " x " + Hc + " mm, gap " + D +
                " mm, " + Nw + " web(s) t = " + Tw + " mm @ " + Sw + " mm, slope " + ThetaDeg + " deg" +
                (HasFlange ? ", flange " + Bf + " x " + Tf + " mm" : ", no flange");
        }
    }
}
