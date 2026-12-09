// Stand-alone checks of the TCC gamma engine against hand calculations (EN 1995-1-1 Annex B).
// Run from the repo root (Mono):
//   mcs -out:tcc_tests.exe BeamShapeExplorer/DataTypes/TCCMaterial.cs BeamShapeExplorer/DataTypes/TCCSection.cs BeamShapeExplorer/DataTypes/TCCGamma.cs tests/TCCGammaTests.cs && mono tcc_tests.exe
using System; using BeamShapeExplorer.DataTypes;
class T {
  static int fails=0;
  static void Eq(string n,double a,double b,double tol=1e-6){ double rel=Math.Abs(a-b)/Math.Max(1e-12,Math.Abs(b)); bool ok=rel<tol; if(!ok)fails++; Console.WriteLine((ok?"ok  ":"FAIL")+" "+n+": "+a+" vs "+b); }
  static TCCMaterial C(){return new TCCMaterial("C",true,30000,2.9,20,0,0,2400,2.5,0.129);}
  static TCCMaterial W(){return new TCCMaterial("W",false,11000,14,18,3.5,1.2,450,0.8,0.2);}
  static void Main(){
    // 1) Two-part textbook: slab 600x80, timber 120x240 rectangle, gap 20
    double b1=600,h1=80,b2=120,h2=240,d=20,E1=30000,E2=11000,K=20000,s=150,L=6000,M=40e6,V=25e3;
    var sec=new TCCSection(h2,h1,b1,d,b2,1,0,0,0,0);
    var inp=new TCCAnalysisInput{Section=sec,Concrete=C(),Web=W(),K1=K,S1=s,L=L,M=M,V=V};
    var r=TCCGamma.Analyse(inp);
    double A1=b1*h1,A2=b2*h2,I1=b1*h1*h1*h1/12,I2=b2*h2*h2*h2/12;
    double g1=1/(1+Math.PI*Math.PI*E1*A1*s/(K*L*L));
    double hb=h1/2+d+h2/2; double a2=g1*E1*A1*hb/(g1*E1*A1+E2*A2), a1=hb-a2;
    double EI=E1*I1+E2*I2+g1*E1*A1*a1*a1+E2*A2*a2*a2;
    Eq("gamma1",r.Parts[0].Gamma,g1); Eq("a2",-r.Parts[1].A,a2); Eq("EIeff",r.EIeff,EI);
    Eq("sigma_c top", r.Parts[0].SigmaTop, -(g1*E1*a1*M/EI+0.5*E1*h1*M/EI));
    Eq("sigma_t bot", r.Parts[1].SigmaBottom, (E2*a2*M/EI+0.5*E2*h2*M/EI));
    double h=a2+h2/2; Eq("tau2max (B.9)", r.TauWebMax, 0.5*E2*b2*h*h*V/(b2*EI), 1e-3);
    Eq("F1 (B.10)", r.F1, g1*E1*A1*a1*s*V/EI);
    // 2) No connection -> EI = sum EI ; rigid -> transformed section
    inp.K1=0; r=TCCGamma.Analyse(inp); Eq("no conn EI", r.EIeff, E1*I1+E2*I2);
    inp.K1=1e15; r=TCCGamma.Analyse(inp); Eq("rigid EI", r.EIeff, E1*I1+E2*I2+E1*A1*E2*A2/(E1*A1+E2*A2)*hb*hb,1e-6);
    // 3) glued I: web 27x300 on flange 200x40; compare with whole-timber transformed section (same E)
    var s3=new TCCSection(340,80,600,0,27,1,0,0,200,40);
    var i3=new TCCAnalysisInput{Section=s3,Concrete=C(),Web=W(),K1=0,S1=150,L=6000,M=10e6,V=10e3};
    var r3=TCCGamma.Analyse(i3);
    double Aw=27*300,zw=40+150,Af=200*40,zf=20; double zt=(Aw*zw+Af*zf)/(Aw+Af);
    double It=27*Math.Pow(300,3)/12+Aw*Math.Pow(zw-zt,2)+200*Math.Pow(40,3)/12+Af*Math.Pow(zf-zt,2);
    Eq("glued I EI", r3.EIeff, E1*600*80*80*80/12+E2*It);
    Eq("glued I NA", r3.ZNA, zt);
    // shear at NA for plain timber section: V*Q/(I b)
    double EIt=E1*600*80*80*80/12+E2*It; double Qna = 200*40*(zt-20) + 27*(zt-40)*(zt-40)/2; Eq("tau at NA", r3.TauWebMax, 10e3*E2*Qna/(EIt*27),1e-3);
    Eq("glue tau", r3.TauGlue, 10e3*E2*Af*(zt-zf)/(EIt*27));
    Eq("sigma flange bottom", r3.Parts[2].SigmaBottom, 10e6*E2*zt/EIt);
    // 4) trough with 2 inclined webs: area check
    var s4=new TCCSection(300,80,1200,0,18,2,400,10,600,27);
    Eq("trough web area", s4.Webs.Area, 2*18/Math.Cos(10*Math.PI/180)*(300-27));
    var r4=TCCGamma.Analyse(new TCCAnalysisInput{Section=s4,Concrete=C(),Web=W(),K1=300000,S1=1000,L=8000,M=60e6,V=30e3,HoleD=40});
    Console.WriteLine(r4.Report());
    var r5=TCCGamma.Analyse(new TCCAnalysisInput{Section=s4,Concrete=C(),Web=W(),K1=300000,S1=1000,L=8000,M=60e6,V=30e3,Stage=TCCStage.LongTerm});
    Console.WriteLine("LT EI="+r5.EIeff/1e9+"  ST EI="+r4.EIeff/1e9);
    var r6=TCCGamma.Analyse(new TCCAnalysisInput{Section=s4,Concrete=C(),Web=W(),K1=300000,S1=1000,L=8000,M=20e6,V=10e3,Stage=TCCStage.Construction});
    Console.WriteLine(r6.Report());
    Console.WriteLine(fails==0?"ALL PASS":fails+" FAILURES");
    Environment.Exit(fails==0?0:1);
  }
}
