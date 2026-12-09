using System;

namespace BeamShapeExplorer.DataTypes
{
    /// <summary>
    /// Material for timber-concrete composite (TCC) analysis.
    /// Units: stresses and moduli in MPa (N/mm2), density in kg/m3, carbon in kgCO2e/kg.
    /// Strengths are used as given: enter design values (e.g. kmod * fk / gammaM) if the
    /// constraints are meant to be design checks.
    /// </summary>
    public class TCCMaterial
    {
        public string Name;
        public bool IsConcrete;

        /// <summary>Mean modulus of elasticity (MPa). For plywood webs: edgewise, parallel to face grain.</summary>
        public double E;
        /// <summary>Tensile strength (MPa). Concrete: fct (cracking check of slab bottom fibre).
        /// Plywood webs: in-plane (edgewise) bending-related tensile strength, per EC5 9.1.1(7).</summary>
        public double Ft;
        /// <summary>Compressive strength (MPa), entered as a positive number.</summary>
        public double Fc;
        /// <summary>Panel (in-plane / edgewise) shear strength (MPa). Timber only.</summary>
        public double Fv;
        /// <summary>Rolling / planar shear strength (MPa). Timber only.</summary>
        public double Fr;
        /// <summary>Density (kg/m3).</summary>
        public double Rho;
        /// <summary>Creep factor: kdef for timber (EC5 Table 3.2), creep coefficient phi for concrete.</summary>
        public double Kdef;
        /// <summary>Embodied carbon (kgCO2e/kg).</summary>
        public double Carbon;

        public TCCMaterial(string name, bool isConcrete, double e, double ft, double fc,
            double fv, double fr, double rho, double kdef, double carbon)
        {
            Name = name; IsConcrete = isConcrete; E = e; Ft = ft; Fc = Math.Abs(fc);
            Fv = fv; Fr = fr; Rho = rho; Kdef = kdef; Carbon = carbon;
        }

        public TCCMaterial Copy()
        {
            return new TCCMaterial(Name, IsConcrete, E, Ft, Fc, Fv, Fr, Rho, Kdef, Carbon);
        }

        public override string ToString()
        {
            if (IsConcrete)
                return "TCC concrete '" + Name + "': E = " + E + " MPa, fc = " + Fc + " MPa, fct = " + Ft +
                    " MPa, rho = " + Rho + " kg/m3, phi = " + Kdef + ", carbon = " + Carbon + " kgCO2e/kg";
            return "TCC timber '" + Name + "': E = " + E + " MPa, ft = " + Ft + ", fc = " + Fc + ", fv = " + Fv + ", fr = " + Fr + " MPa, rho = " + Rho + " kg/m3, kdef = " + Kdef +
                ", carbon = " + Carbon + " kgCO2e/kg";
        }
    }
}
