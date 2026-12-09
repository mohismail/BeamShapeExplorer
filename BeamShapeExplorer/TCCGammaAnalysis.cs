using System;
using System.Collections.Generic;

using Grasshopper.Kernel;
using BeamShapeExplorer.DataTypes;

namespace BeamShapeExplorer
{
    /// <summary>
    /// EN 1995-1-1 Annex B (gamma method) analysis of a thin-walled plywood TCC section.
    /// Replaces the native Expression components (gamma, EIeff, stresses) of the TCC script.
    /// </summary>
    public class TCCGammaAnalysis : GH_Component
    {
        public TCCGammaAnalysis()
          : base("TCC Gamma Analysis", "TCC-γ",
              "EN 1995-1-1 Annex B gamma method for a TCC thin-walled section: gamma, EI_eff, extreme-fibre stresses, web and glue-line shear, " +
              "connector force, EC5 9.1.1 thin-web checks and normalised constraints ((R-E)/R·100 %, positive = satisfied) for Radical/DSE. " +
              "One section per call: feed lists of sections / M / V to analyse all stations.",
              "Beam Shape Explorer", "TCC")
        {
        }

        protected override void RegisterInputParams(GH_Component.GH_InputParamManager pManager)
        {
            pManager.AddGenericParameter("TCC Section", "TSect", "Section from TCC Thin-Walled Section", GH_ParamAccess.item);                     // 0
            pManager.AddGenericParameter("Concrete", "TMatC", "Slab material (TCC Concrete)", GH_ParamAccess.item);                                   // 1
            pManager.AddGenericParameter("Web material", "TMatW", "Web material (TCC Timber Panel)", GH_ParamAccess.item);                            // 2
            pManager.AddGenericParameter("Flange material", "TMatF", "Bottom flange material (TCC Timber Panel); default = web material", GH_ParamAccess.item); // 3
            pManager.AddNumberParameter("Slip modulus K (kN/mm)", "K", "Slab-timber connector slip modulus per connector (kN/mm). Continuous connector: stiffness per s length, e.g. per m with s = 1", GH_ParamAccess.item, 300); // 4
            pManager.AddNumberParameter("Connector spacing (m)", "s", "Slab-timber connector spacing (m)", GH_ParamAccess.item, 1.0); // 5
            pManager.AddNumberParameter("Connector capacity (kN)", "FRd", "Design capacity of one slab-timber connector (kN); 0 = not checked", GH_ParamAccess.item, 0); // 6
            pManager.AddNumberParameter("Flange slip modulus (kN/mm)", "K3", "Web-flange connector slip modulus (kN/mm); 0 = glued (gamma3 = 1)", GH_ParamAccess.item, 0); // 7
            pManager.AddNumberParameter("Flange connector spacing (m)", "s3", "Web-flange connector spacing (m), if not glued", GH_ParamAccess.item, 0.1); // 8
            pManager.AddNumberParameter("Hole diameter (m)", "dh", "Hole diameter of the web connector row, one hole per connector spacing (perforated-web connector); 0 = none", GH_ParamAccess.item, 0); // 9
            pManager.AddNumberParameter("Span (m)", "L", "Span used in the gamma factor (m)", GH_ParamAccess.item, 6.0); // 10
            pManager.AddNumberParameter("Moment (kN-m)", "M", "Bending moment at the section (kN-m), sagging positive", GH_ParamAccess.item, 0); // 11
            pManager.AddNumberParameter("Shear (kN)", "V", "Shear force at the section (kN)", GH_ParamAccess.item, 0); // 12
            pManager.AddIntegerParameter("Stage", "Stg", "0 = short-term composite, 1 = construction (timber only, wet concrete as load), 2 = long-term composite (E/(1+ψ2·kdef))", GH_ParamAccess.item, 0); // 13
            pManager.AddNumberParameter("ψ2", "ψ2", "Quasi-permanent combination factor for the long-term stage", GH_ParamAccess.item, 0.3); // 14
            pManager[3].Optional = true;
        }

        protected override void RegisterOutputParams(GH_Component.GH_OutputParamManager pManager)
        {
            pManager.AddNumberParameter("EI_eff (kN-m2)", "EIeff", "Effective bending stiffness (kN-m2); feed to the deflection script", GH_ParamAccess.item); // 0
            pManager.AddNumberParameter("Gamma", "γ", "Gamma factors of slab, webs, flange", GH_ParamAccess.list);   // 1
            pManager.AddNumberParameter("a (mm)", "a", "Distance part centroid -> neutral axis (mm, + above) for slab, webs, flange", GH_ParamAccess.list); // 2
            pManager.AddNumberParameter("Neutral axis (mm)", "zNA", "Height of the neutral axis above the timber underside (mm)", GH_ParamAccess.item); // 3
            pManager.AddNumberParameter("Top fibre stress (MPa)", "σtop", "Normal stress at the top fibre of slab, webs, flange (MPa, tension +)", GH_ParamAccess.list); // 4
            pManager.AddNumberParameter("Bottom fibre stress (MPa)", "σbot", "Normal stress at the bottom fibre of slab, webs, flange (MPa, tension +)", GH_ParamAccess.list); // 5
            pManager.AddNumberParameter("Max web shear (MPa)", "τw", "Maximum shear stress in the webs (MPa)", GH_ParamAccess.item); // 6
            pManager.AddNumberParameter("Glue-line shear (MPa)", "τg", "Shear stress in the web-flange glue line (MPa); 0 if no glued flange", GH_ParamAccess.item); // 7
            pManager.AddNumberParameter("Connector force (kN)", "F", "Force per slab-timber connector (kN), EC5 B.5", GH_ParamAccess.item); // 8
            pManager.AddTextParameter("Check names", "Chk", "Names of the checks", GH_ParamAccess.list); // 9
            pManager.AddNumberParameter("Utilisation", "u", "Utilisation E/R of each check", GH_ParamAccess.list); // 10
            pManager.AddNumberParameter("Constraints (%)", "c", "Normalised constraints (R-E)/R·100, positive = satisfied", GH_ParamAccess.list); // 11
            pManager.AddNumberParameter("Governing constraint (%)", "cMin", "Smallest constraint value (%)", GH_ParamAccess.item); // 12
            pManager.AddNumberParameter("Mass (kg/m)", "m", "Mass per metre of slab, webs, flange", GH_ParamAccess.list); // 13
            pManager.AddNumberParameter("Embodied carbon (kgCO2e/m)", "CO2", "Embodied carbon per metre (total)", GH_ParamAccess.item); // 14
            pManager.AddNumberParameter("Self-weight (kN/m)", "g", "Self-weight per metre (kN/m)", GH_ParamAccess.item); // 15
            pManager.AddTextParameter("Report", "Rep", "Text report", GH_ParamAccess.item); // 16
        }

        protected override void SolveInstance(IGH_DataAccess DA)
        {
            TCCSection sec = null;
            TCCMaterial mc = null, mw = null, mf = null;
            double K = 0, s = 0, FRd = 0, K3 = 0, s3 = 0, dh = 0, L = 0, M = 0, V = 0, psi2 = 0;
            int stage = 0;

            if (!DA.GetData(0, ref sec)) return;
            if (!DA.GetData(1, ref mc)) return;
            if (!DA.GetData(2, ref mw)) return;
            DA.GetData(3, ref mf);
            if (!DA.GetData(4, ref K)) return;
            if (!DA.GetData(5, ref s)) return;
            if (!DA.GetData(6, ref FRd)) return;
            if (!DA.GetData(7, ref K3)) return;
            if (!DA.GetData(8, ref s3)) return;
            if (!DA.GetData(9, ref dh)) return;
            if (!DA.GetData(10, ref L)) return;
            if (!DA.GetData(11, ref M)) return;
            if (!DA.GetData(12, ref V)) return;
            if (!DA.GetData(13, ref stage)) return;
            if (!DA.GetData(14, ref psi2)) return;

            if (sec == null || mc == null || mw == null)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Section and materials must be TCC objects (TCC Thin-Walled Section, TCC Concrete, TCC Timber Panel)");
                return;
            }
            if (!mc.IsConcrete) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Slab material is not a TCC Concrete material");
            if (mw.IsConcrete || (mf != null && mf.IsConcrete)) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Web/flange material is a concrete material");
            if (L <= 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Span must be > 0"); return; }
            if (s <= 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Connector spacing must be > 0"); return; }
            if (stage < 0 || stage > 2) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Stage must be 0, 1 or 2"); return; }
            if (K3 > 0 && s3 <= 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Flange connector spacing must be > 0"); return; }

            // kN, m -> N, mm
            TCCAnalysisInput inp = new TCCAnalysisInput
            {
                Section = sec, Concrete = mc, Web = mw, Flange = mf,
                K1 = K * 1e3, S1 = s * 1e3, F1Rd = FRd * 1e3,
                K3 = K3 * 1e3, S3 = s3 * 1e3, HoleD = dh * 1e3,
                L = L * 1e3, M = M * 1e6, V = V * 1e3,
                Stage = (TCCStage)stage, Psi2 = psi2
            };

            TCCResult r = TCCGamma.Analyse(inp);

            List<double> g = new List<double>(), a = new List<double>(), st = new List<double>(), sb = new List<double>(), mass = new List<double>();
            foreach (TCCPartResult p in r.Parts)
            {
                g.Add(p.Gamma); a.Add(p.A); st.Add(p.SigmaTop); sb.Add(p.SigmaBottom); mass.Add(p.MassPerM);
            }
            List<string> names = new List<string>();
            List<double> u = new List<double>(), c = new List<double>();
            double cMin = double.MaxValue;
            foreach (TCCCheck chk in r.Checks)
            {
                names.Add(chk.Name); u.Add(chk.Utilisation); c.Add(chk.Constraint);
                cMin = Math.Min(cMin, chk.Constraint);
            }
            foreach (string n in r.Notes) AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, n);
            if (cMin < 0) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "At least one check is not satisfied (negative constraint)");

            DA.SetData(0, r.EIeff / 1e9);
            DA.SetDataList(1, g);
            DA.SetDataList(2, a);
            DA.SetData(3, r.ZNA);
            DA.SetDataList(4, st);
            DA.SetDataList(5, sb);
            DA.SetData(6, r.TauWebMax);
            DA.SetData(7, r.TauGlue);
            DA.SetData(8, r.F1 / 1e3);
            DA.SetDataList(9, names);
            DA.SetDataList(10, u);
            DA.SetDataList(11, c);
            DA.SetData(12, cMin);
            DA.SetDataList(13, mass);
            DA.SetData(14, r.CarbonPerM);
            DA.SetData(15, r.MassPerM * 9.81 / 1e3);
            DA.SetData(16, r.Report());
        }

        protected override System.Drawing.Bitmap Icon
        {
            get { return BeamShapeExplorer.Properties.Resources.flex; }
        }

        public override Guid ComponentGuid
        {
            get { return new Guid("8f8f67a6-9e32-47e4-ab0b-78c08bdd10b7"); }
        }
    }
}
