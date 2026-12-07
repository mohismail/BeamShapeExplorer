using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace BeamShapeExplorer.Optimization
{
    /// <summary>
    /// A predictive (surrogate) model trained with BSE-Opt/train_surrogate.py and saved as a .bsemodel.json file.
    /// It maps Sample Parameters to the optimized variables (an ensemble of neural networks, whose spread is the
    /// uncertainty), the total cost, and the probability that a feasible design exists.
    /// </summary>
    public class PredictiveModel
    {
        public sealed class Prediction
        {
            public double[] Variables;     // ensemble mean, in variable units
            public double[] Uncertainty;   // ensemble standard deviation, in variable units
            public double Objective = double.NaN;
            public double Feasibility = double.NaN;
            public List<string> Warnings = new List<string>();
        }

        private sealed class Layer
        {
            public double[,] W;            // [inputs, units]
            public double[] B;
            public string Activation;
        }

        public List<string> ParameterNames = new List<string>();
        public List<string> VariableNames = new List<string>();
        public double[] TrainMin, TrainMax;
        public Dictionary<string, double> VariableR2 = new Dictionary<string, double>();
        public double? ObjectiveR2, FeasibilityAuc;
        public int TrainingRuns;
        public string Created = "";
        public int EnsembleSize => _ensemble.Count;
        public bool HasObjective => _objective != null;
        public bool HasFeasibility => _feasibility != null;

        private double[] _mean, _scale;
        private bool[] _log;
        private double[] _lo, _hi;
        private readonly List<List<Layer>> _ensemble = new List<List<Layer>>();
        private List<Layer> _objective, _feasibility;
        private double _objMean, _objScale = 1;
        private bool _objLog = true;

        public static PredictiveModel Load(string path)
        {
            if (!File.Exists(path)) throw new FileNotFoundException("Model file not found: " + path);
            var root = MiniJson.Parse(File.ReadAllText(path)) as Dictionary<string, object>;
            if (root == null || Str(root, "format") != "bse-surrogate")
                throw new InvalidDataException("Not a BSE predictive model file (expected a .bsemodel.json from train_surrogate.py).");
            if (Num(root, "version") > 1) throw new InvalidDataException("This model file was made by a newer version of train_surrogate.py.");

            var m = new PredictiveModel { Created = Str(root, "created"), TrainingRuns = (int)Num(root, "training_runs") };
            var pars = List(root, "parameters").Cast<Dictionary<string, object>>().ToList();
            m.ParameterNames = pars.Select(p => Str(p, "name")).ToList();
            m._mean = pars.Select(p => Num(p, "mean")).ToArray();
            m._scale = pars.Select(p => Num(p, "scale")).ToArray();
            m.TrainMin = pars.Select(p => Num(p, "train_min")).ToArray();
            m.TrainMax = pars.Select(p => Num(p, "train_max")).ToArray();

            var vars = List(root, "variables").Cast<Dictionary<string, object>>().ToList();
            m.VariableNames = vars.Select(v => Str(v, "name")).ToList();
            m._log = vars.Select(v => v.TryGetValue("log", out object l) && l is bool b && b).ToArray();
            m._lo = vars.Select(v => Num(v, "lo")).ToArray();
            m._hi = vars.Select(v => Num(v, "hi")).ToArray();
            if (root.TryGetValue("variable_cv_r2", out object cv) && cv is Dictionary<string, object> cvd)
                foreach (var kv in cvd) if (kv.Value != null) m.VariableR2[kv.Key] = MiniJson.ToDouble(kv.Value);

            foreach (object member in List(root, "ensemble")) m._ensemble.Add(Network(member));
            if (m._ensemble.Count == 0) throw new InvalidDataException("The model file has no networks.");
            foreach (var net in m._ensemble)
            {
                if (net[0].W.GetLength(0) != m.ParameterNames.Count || net[net.Count - 1].W.GetLength(1) != m.VariableNames.Count)
                    throw new InvalidDataException("The model's networks do not match its parameters and variables.");
            }

            if (root.TryGetValue("objective", out object obj) && obj is Dictionary<string, object> od)
            {
                m._objective = Network(od["network"]);
                m._objMean = Num(od, "mean");
                m._objScale = Num(od, "scale");
                m._objLog = !od.TryGetValue("log", out object lg) || !(lg is bool b) || b;
                if (od.TryGetValue("cv_r2", out object r) && r != null) m.ObjectiveR2 = MiniJson.ToDouble(r);
            }
            if (root.TryGetValue("feasibility", out object fe) && fe is Dictionary<string, object> fd)
            {
                m._feasibility = Network(fd["network"]);
                if (fd.TryGetValue("cv_auc", out object a) && a != null) m.FeasibilityAuc = MiniJson.ToDouble(a);
            }
            return m;
        }

        public Prediction Predict(IList<double> parameters)
        {
            if (parameters.Count != ParameterNames.Count)
                throw new ArgumentException("The model needs " + ParameterNames.Count + " parameter value(s) (" +
                                            string.Join(", ", ParameterNames) + "); got " + parameters.Count + ".");
            var result = new Prediction();
            int np = ParameterNames.Count, nv = VariableNames.Count;
            var x = new double[np];
            for (int i = 0; i < np; i++)
            {
                double p = parameters[i];
                if (double.IsNaN(p) || double.IsInfinity(p)) throw new ArgumentException("Parameter " + ParameterNames[i] + " is not a number.");
                double span = TrainMax[i] - TrainMin[i];
                if (p < TrainMin[i] - 1e-9 * Math.Max(1, Math.Abs(span)) || p > TrainMax[i] + 1e-9 * Math.Max(1, Math.Abs(span)))
                    result.Warnings.Add(ParameterNames[i] + " = " + p.ToString("G5") + " is outside the training range (" +
                                        TrainMin[i].ToString("G5") + " to " + TrainMax[i].ToString("G5") + "); the prediction is an extrapolation.");
                x[i] = (p - _mean[i]) / _scale[i];
            }

            var members = _ensemble.Select(net => Forward(net, x)).Select(z => Inverse(z)).ToList();
            result.Variables = new double[nv];
            result.Uncertainty = new double[nv];
            for (int j = 0; j < nv; j++)
            {
                double mean = members.Average(v => v[j]);
                result.Variables[j] = mean;
                result.Uncertainty[j] = members.Count > 1 ? Math.Sqrt(members.Sum(v => (v[j] - mean) * (v[j] - mean)) / members.Count) : 0;
            }
            if (_objective != null)
            {
                double y = Forward(_objective, x)[0] * _objScale + _objMean;
                result.Objective = _objLog ? Math.Exp(y) : y;
            }
            if (_feasibility != null) result.Feasibility = Forward(_feasibility, x)[0];
            return result;
        }

        private double[] Inverse(double[] z)
        {
            var v = new double[z.Length];
            for (int j = 0; j < z.Length; j++)
            {
                double t = _lo[j] + Math.Max(0, Math.Min(1, z[j])) * (_hi[j] - _lo[j]);
                v[j] = _log[j] ? Math.Exp(t) : t;
            }
            return v;
        }

        private static double[] Forward(List<Layer> net, double[] input)
        {
            double[] a = input;
            foreach (Layer layer in net)
            {
                int nin = layer.W.GetLength(0), nout = layer.W.GetLength(1);
                var o = (double[])layer.B.Clone();
                for (int i = 0; i < nin; i++)
                {
                    double ai = a[i];
                    if (ai == 0) continue;
                    for (int j = 0; j < nout; j++) o[j] += ai * layer.W[i, j];
                }
                switch (layer.Activation)
                {
                    case "relu": for (int j = 0; j < nout; j++) if (o[j] < 0) o[j] = 0; break;
                    case "tanh": for (int j = 0; j < nout; j++) o[j] = Math.Tanh(o[j]); break;
                    case "logistic": for (int j = 0; j < nout; j++) o[j] = 1 / (1 + Math.Exp(-o[j])); break;
                    case "identity": break;
                    default: throw new InvalidDataException("Unsupported activation \"" + layer.Activation + "\".");
                }
                a = o;
            }
            return a;
        }

        private static List<Layer> Network(object o)
        {
            var d = o as Dictionary<string, object> ?? throw new InvalidDataException("Invalid network in the model file.");
            var layers = new List<Layer>();
            foreach (var l in List(d, "layers").Cast<Dictionary<string, object>>())
            {
                var rows = List(l, "weights");
                int nin = rows.Count, nout = (rows[0] as IList<object>).Count;
                var w = new double[nin, nout];
                for (int i = 0; i < nin; i++)
                {
                    var row = (IList<object>)rows[i];
                    for (int j = 0; j < nout; j++) w[i, j] = MiniJson.ToDouble(row[j]);
                }
                var b = MiniJson.ToDoubleList(l["biases"]).ToArray();
                if (b.Length != nout) throw new InvalidDataException("A network layer has mismatched weights and biases.");
                layers.Add(new Layer { W = w, B = b, Activation = Str(l, "activation") });
            }
            if (layers.Count == 0) throw new InvalidDataException("A network in the model file has no layers.");
            return layers;
        }

        private static string Str(Dictionary<string, object> d, string key) =>
            d.TryGetValue(key, out object v) && v != null ? Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture) : "";

        private static double Num(Dictionary<string, object> d, string key) =>
            d.TryGetValue(key, out object v) && v != null ? MiniJson.ToDouble(v) : double.NaN;

        private static IList<object> List(Dictionary<string, object> d, string key) =>
            d.TryGetValue(key, out object v) && v is IList<object> l ? l : throw new InvalidDataException("The model file has no \"" + key + "\".");
    }
}
