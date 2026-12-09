using System;
using System.Collections.Generic;

using Grasshopper.Kernel;
using Rhino.Geometry;
using BeamShapeExplorer.DataTypes;

namespace BeamShapeExplorer
{
    /// <summary>
    /// Builds a thin-walled plywood TCC cross-section (slab + webs + bottom flange).
    /// Replaces Section Builder -> Surface Split -> Area Moments in the TCC script.
    /// </summary>
    public class TCCSectionComponent : GH_Component
    {
        public TCCSectionComponent()
          : base("TCC Thin-Walled Section", "TCC-Sect",
              "Thin-walled plywood timber section (T / I / box / trough) with a concrete slab on top. " +
              "Dimensions in m. One section per call: feed lists (e.g. depth along the span) to get one section per analysis station.",
              "Beam Shape Explorer", "TCC")
        {
        }

        protected override void RegisterInputParams(GH_Component.GH_InputParamManager pManager)
        {
            pManager.AddNumberParameter("Timber depth (m)", "h", "Depth of the timber section: underside of bottom flange to top of webs (m)", GH_ParamAccess.item, 0.30);
            pManager.AddNumberParameter("Slab thickness (m)", "hc", "Concrete slab thickness (m)", GH_ParamAccess.item, 0.08);
            pManager.AddNumberParameter("Slab width (m)", "bc", "Concrete slab (effective) width (m)", GH_ParamAccess.item, 0.60);
            pManager.AddNumberParameter("Interlayer (m)", "d", "Gap / interlayer between web tops and slab underside, e.g. formwork board (m); no stiffness", GH_ParamAccess.item, 0.0);
            pManager.AddNumberParameter("Web thickness (m)", "tw", "Plywood web thickness, normal to the web (m)", GH_ParamAccess.item, 0.018);
            pManager.AddIntegerParameter("Number of webs", "nw", "Number of webs (1 = T/I, 2 = box/trough, ...)", GH_ParamAccess.item, 2);
            pManager.AddNumberParameter("Web spacing (m)", "sw", "Centre-to-centre web spacing at the bottom of the webs (m); ignored for 1 web", GH_ParamAccess.item, 0.30);
            pManager.AddNumberParameter("Web slope (deg)", "θ", "Web inclination from vertical (deg). Positive = outer webs lean outwards (trough); 0 = vertical", GH_ParamAccess.item, 0.0);
            pManager.AddNumberParameter("Flange width (m)", "bf", "Bottom flange width (m); 0 = no flange", GH_ParamAccess.item, 0.40);
            pManager.AddNumberParameter("Flange thickness (m)", "tf", "Bottom flange thickness (m); 0 = no flange", GH_ParamAccess.item, 0.027);
            pManager.AddPlaneParameter("Section plane", "Pln", "Plane for the section preview; origin = top of slab, plane Y down = section depth (default World YZ, as Section Builder)", GH_ParamAccess.item, Plane.WorldYZ);
        }

        protected override void RegisterOutputParams(GH_Component.GH_OutputParamManager pManager)
        {
            pManager.AddGenericParameter("TCC Section", "TSect", "TCC thin-walled section object", GH_ParamAccess.item);
            pManager.AddCurveParameter("Slab", "Slab", "Slab outline", GH_ParamAccess.item);
            pManager.AddCurveParameter("Webs", "Webs", "Web outlines", GH_ParamAccess.list);
            pManager.AddCurveParameter("Flange", "Flange", "Bottom flange outline (empty if none)", GH_ParamAccess.item);
            pManager.AddBrepParameter("Regions", "Reg", "Planar regions of all parts: slab, webs, flange", GH_ParamAccess.list);
            pManager.AddNumberParameter("Areas (m2)", "A", "Areas of slab, webs (total) and flange (m2)", GH_ParamAccess.list);
            ((IGH_PreviewObject)pManager[4]).Hidden = true;
        }

        protected override void SolveInstance(IGH_DataAccess DA)
        {
            double h = 0, hc = 0, bc = 0, d = 0, tw = 0, sw = 0, th = 0, bf = 0, tf = 0;
            int nw = 0;
            Plane pln = Plane.WorldYZ;

            if (!DA.GetData(0, ref h)) return;
            if (!DA.GetData(1, ref hc)) return;
            if (!DA.GetData(2, ref bc)) return;
            if (!DA.GetData(3, ref d)) return;
            if (!DA.GetData(4, ref tw)) return;
            if (!DA.GetData(5, ref nw)) return;
            if (!DA.GetData(6, ref sw)) return;
            if (!DA.GetData(7, ref th)) return;
            if (!DA.GetData(8, ref bf)) return;
            if (!DA.GetData(9, ref tf)) return;
            DA.GetData(10, ref pln);

            string err = TCCSection.Validate(h, hc, bc, tw, nw, Math.Max(0, tf));
            if (err != null) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, err); return; }
            if (Math.Abs(th) >= 60) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Web slope must be within ±60°"); return; }

            // m -> mm
            TCCSection sec = new TCCSection(h * 1e3, hc * 1e3, bc * 1e3, d * 1e3, tw * 1e3, nw, sw * 1e3, th,
                Math.Max(0, bf) * 1e3, Math.Max(0, tf) * 1e3);
            foreach (string w in sec.Warnings) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, w);

            double zTop = sec.ZTop;
            Func<TCCPolygon, Curve> toCurve = p =>
            {
                List<Point3d> pts = new List<Point3d>();
                for (int i = 0; i < p.Count; i++) pts.Add(pln.PointAt(p.X[i] / 1e3, (p.Z[i] - zTop) / 1e3));
                pts.Add(pts[0]);
                return new PolylineCurve(pts);
            };

            Curve slab = toCurve(sec.Slab.Polygons[0]);
            List<Curve> webs = new List<Curve>();
            foreach (TCCPolygon p in sec.Webs.Polygons) webs.Add(toCurve(p));
            Curve flange = sec.HasFlange ? toCurve(sec.Flange.Polygons[0]) : null;

            List<Curve> all = new List<Curve> { slab };
            all.AddRange(webs);
            if (flange != null) all.Add(flange);
            List<Brep> regions = new List<Brep>();
            foreach (Curve c in all)
            {
                Brep[] b = Brep.CreatePlanarBreps(c, 1e-6);
                if (b != null) regions.AddRange(b);
            }

            List<double> areas = new List<double> { sec.Slab.Area / 1e6, sec.Webs.Area / 1e6, sec.HasFlange ? sec.Flange.Area / 1e6 : 0 };

            DA.SetData(0, sec);
            DA.SetData(1, slab);
            DA.SetDataList(2, webs);
            if (flange != null) DA.SetData(3, flange);
            DA.SetDataList(4, regions);
            DA.SetDataList(5, areas);
        }

        protected override System.Drawing.Bitmap Icon
        {
            get { return BeamShapeExplorer.Properties.Resources.sctbld; }
        }

        public override Guid ComponentGuid
        {
            get { return new Guid("b95fd18d-f45d-40e8-aa0e-00ebfb14da6f"); }
        }
    }
}
