using System;

using Grasshopper.Kernel;
using BeamShapeExplorer.DataTypes;

namespace BeamShapeExplorer
{
    /// <summary>Concrete slab material for the TCC gamma analysis.</summary>
    public class TCCConcreteMaterial : GH_Component
    {
        public TCCConcreteMaterial()
          : base("TCC Concrete", "TCC-C",
              "Concrete slab material for timber-concrete composite analysis. Strengths are used as entered: give design values for design checks.",
              "Beam Shape Explorer", "TCC")
        {
        }

        protected override void RegisterInputParams(GH_Component.GH_InputParamManager pManager)
        {
            pManager.AddTextParameter("Name", "Name", "Material name", GH_ParamAccess.item, "Concrete C30/37");
            pManager.AddNumberParameter("E-modulus (MPa)", "Ec", "Mean modulus of elasticity of concrete (MPa)", GH_ParamAccess.item, 33000);
            pManager.AddNumberParameter("Compressive strength (MPa)", "fc", "Compressive strength limit for the slab (MPa, positive)", GH_ParamAccess.item, 30);
            pManager.AddNumberParameter("Tensile strength (MPa)", "fct", "Tensile strength limit for the slab (MPa); 0 = slab tension not checked", GH_ParamAccess.item, 2.9);
            pManager.AddNumberParameter("Density (kg/m3)", "ρ", "Density (kg/m3)", GH_ParamAccess.item, 2400);
            pManager.AddNumberParameter("Creep coefficient", "φ", "Creep coefficient, used as kdef of concrete in the long-term stage: Ec,fin = Ec/(1+ψ2·φ)", GH_ParamAccess.item, 2.5);
            pManager.AddNumberParameter("Embodied carbon (kgCO2e/kg)", "CO2", "Embodied carbon factor (kgCO2e/kg)", GH_ParamAccess.item, 0.129);
        }

        protected override void RegisterOutputParams(GH_Component.GH_OutputParamManager pManager)
        {
            pManager.AddGenericParameter("TCC Material", "TMat", "TCC concrete material", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess DA)
        {
            string name = ""; double E = 0, fc = 0, ft = 0, rho = 0, phi = 0, co2 = 0;
            DA.GetData(0, ref name);
            if (!DA.GetData(1, ref E)) return;
            if (!DA.GetData(2, ref fc)) return;
            if (!DA.GetData(3, ref ft)) return;
            if (!DA.GetData(4, ref rho)) return;
            if (!DA.GetData(5, ref phi)) return;
            if (!DA.GetData(6, ref co2)) return;
            if (E <= 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Ec must be > 0"); return; }
            DA.SetData(0, new TCCMaterial(name, true, E, ft, fc, 0, 0, rho, phi, co2));
        }

        protected override System.Drawing.Bitmap Icon
        {
            get { return BeamShapeExplorer.Properties.Resources.mpcomp; }
        }

        public override Guid ComponentGuid
        {
            get { return new Guid("5a2f4396-db26-4be7-84c6-ff257f9f6fcf"); }
        }
    }

    /// <summary>Plywood / LVL panel material for TCC webs and flanges.</summary>
    public class TCCPanelMaterial : GH_Component
    {
        public TCCPanelMaterial()
          : base("TCC Timber Panel", "TCC-P",
              "Plywood / LVL material for TCC webs and bottom flange. DEFAULT VALUES ARE PLACEHOLDERS: replace them with declared values " +
              "(e.g. EN 12369-2 or manufacturer data) for the panel layup and orientation used. Webs act edgewise, parallel to face grain. " +
              "Strengths are used as entered: give design values (kmod·fk/γM) for design checks.",
              "Beam Shape Explorer", "TCC")
        {
        }

        protected override void RegisterInputParams(GH_Component.GH_InputParamManager pManager)
        {
            pManager.AddTextParameter("Name", "Name", "Material name", GH_ParamAccess.item, "Plywood (placeholder values)");
            pManager.AddNumberParameter("E-modulus (MPa)", "E", "Mean modulus of elasticity, in-plane (edgewise), parallel to face grain (MPa)", GH_ParamAccess.item, 10000);
            pManager.AddNumberParameter("Tensile strength (MPa)", "ft", "Tensile strength for normal stress at the extreme fibre (webs: in-plane bending-related, EC5 9.1.1(7)) (MPa)", GH_ParamAccess.item, 20);
            pManager.AddNumberParameter("Compressive strength (MPa)", "fc", "Compressive strength for normal stress at the extreme fibre (MPa, positive)", GH_ParamAccess.item, 20);
            pManager.AddNumberParameter("Panel shear strength (MPa)", "fv", "In-plane (edgewise / panel) shear strength (MPa)", GH_ParamAccess.item, 7);
            pManager.AddNumberParameter("Rolling shear strength (MPa)", "fr", "Rolling / planar shear strength (MPa), used for the web-flange glue line on the flange face", GH_ParamAccess.item, 1.0);
            pManager.AddNumberParameter("Density (kg/m3)", "ρ", "Density (kg/m3)", GH_ParamAccess.item, 600);
            pManager.AddNumberParameter("kdef", "kdef", "Creep factor (EC5 Table 3.2; plywood service class 1 = 0.8)", GH_ParamAccess.item, 0.8);
            pManager.AddNumberParameter("Embodied carbon (kgCO2e/kg)", "CO2", "Embodied carbon factor (kgCO2e/kg), e.g. from the product EPD. 0 = not set", GH_ParamAccess.item, 0);
        }

        protected override void RegisterOutputParams(GH_Component.GH_OutputParamManager pManager)
        {
            pManager.AddGenericParameter("TCC Material", "TMat", "TCC timber panel material", GH_ParamAccess.item);
        }

        protected override void SolveInstance(IGH_DataAccess DA)
        {
            string name = ""; double E = 0, ft = 0, fc = 0, fv = 0, fr = 0, rho = 0, kdef = 0, co2 = 0;
            DA.GetData(0, ref name);
            if (!DA.GetData(1, ref E)) return;
            if (!DA.GetData(2, ref ft)) return;
            if (!DA.GetData(3, ref fc)) return;
            if (!DA.GetData(4, ref fv)) return;
            if (!DA.GetData(5, ref fr)) return;
            if (!DA.GetData(6, ref rho)) return;
            if (!DA.GetData(7, ref kdef)) return;
            if (!DA.GetData(8, ref co2)) return;
            if (E <= 0) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "E must be > 0"); return; }
            if (co2 <= 0) AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, "Embodied carbon factor not set (0): carbon output will be 0 for this material");
            DA.SetData(0, new TCCMaterial(name, false, E, ft, fc, fv, fr, rho, kdef, co2));
        }

        protected override System.Drawing.Bitmap Icon
        {
            get { return BeamShapeExplorer.Properties.Resources.mpcomp; }
        }

        public override Guid ComponentGuid
        {
            get { return new Guid("e4bb7949-c8e5-4468-a5e3-15733c08f980"); }
        }
    }
}
