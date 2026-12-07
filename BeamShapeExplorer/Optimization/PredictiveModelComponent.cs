using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

using Grasshopper.Kernel;
using Grasshopper.Kernel.Data;
using Grasshopper.Kernel.Special;
using Grasshopper.Kernel.Types;

namespace BeamShapeExplorer.Optimization
{
    /// <summary>
    /// Predicts the optimized geometric variables for given Sample Parameters with a model trained by
    /// BSE-Opt/train_surrogate.py, and optionally sets the variable sliders to the prediction.
    /// </summary>
    public class PredictiveModelComponent : GH_Component
    {
        private const int InModel = 0;
        private const int InParameters = 1;
        private const int InSliders = 2;
        private const int InApply = 3;

        private PredictiveModel _model;
        private string _modelKey;
        private bool _previousApply;

        public PredictiveModelComponent()
          : base("Predictive Model", "Predict",
              "Predicts the optimized geometric variables (and the cost and feasibility) for the given Sample Parameters, " +
              "using a predictive model trained on Optimization Sampler results with BSE-Opt/train_surrogate.py. " +
              "Optionally sets the variable sliders to the prediction, e.g. as the start of a short optimization.",
              "Beam Shape Explorer", "Optimization")
        {
        }

        public override GH_Exposure Exposure => GH_Exposure.primary;

        protected override void RegisterInputParams(GH_Component.GH_InputParamManager pManager)
        {
            pManager.AddTextParameter("Model File", "Model",
                "The .bsemodel.json file written by train_surrogate.py. A relative path is resolved from the folder of this .gh file.",
                GH_ParamAccess.item);
            pManager.AddNumberParameter("Sample Parameters", "P",
                "Values of the model's Sample Parameters, in the order shown by Parameter Names (e.g. span, width, depth, f'c, " +
                "LL, SIDL). Connect the same sliders or numbers used as Sample Parameters in the optimization study.",
                GH_ParamAccess.tree);
            pManager.AddNumberParameter("Variable Sliders", "V",
                "(Optional) The variable sliders of the definition (the Optimization Sampler's Variables). With Apply they are " +
                "set to the prediction. They are matched by slider name when the names match the model's variables, " +
                "otherwise in wire order.", GH_ParamAccess.tree);
            pManager.AddBooleanParameter("Apply", "Apply",
                "Set the Variable Sliders to the predicted values (use a Button). Values are clamped to each slider's Min/Max.",
                GH_ParamAccess.item, false);
            pManager[InSliders].Optional = true;
        }

        protected override void RegisterOutputParams(GH_Component.GH_OutputParamManager pManager)
        {
            pManager.AddNumberParameter("Variables", "X", "Predicted optimized variables, in the order of Variable Names.", GH_ParamAccess.list);
            pManager.AddTextParameter("Variable Names", "XN", "Names of the predicted variables.", GH_ParamAccess.list);
            pManager.AddNumberParameter("Uncertainty", "dX",
                "Spread (standard deviation) of the ensemble's predictions for each variable, in the variable's units. A large " +
                "value means the model is unsure, for example where the training data is sparse or the optimum is flat.",
                GH_ParamAccess.list);
            pManager.AddNumberParameter("Feasibility", "Pf",
                "Predicted probability (0 to 1) that a feasible design exists for these parameters.", GH_ParamAccess.item);
            pManager.AddNumberParameter("Predicted Cost", "F", "Predicted optimized objective (total cost).", GH_ParamAccess.item);
            pManager.AddTextParameter("Parameter Names", "PN", "The model's Sample Parameters, in the order expected by P.", GH_ParamAccess.list);
            pManager.AddTextParameter("Status", "S", "Model information, accuracy and warnings.", GH_ParamAccess.list);
        }

        protected override void SolveInstance(IGH_DataAccess DA)
        {
            string file = null;
            bool apply = false;
            if (!DA.GetData(InModel, ref file) || string.IsNullOrWhiteSpace(file)) return;
            DA.GetData(InApply, ref apply);
            bool applyNow = apply && !_previousApply; // act once per press, never in a loop
            _previousApply = apply;

            // ---- load (cached until the file changes)
            string path = GhUtil.ResolvePath(file, OnPingDocument(), out string remark);
            if (path == null) { AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "Model File contains invalid characters."); return; }
            if (remark != null) AddRuntimeMessage(GH_RuntimeMessageLevel.Remark, remark);
            try
            {
                string key = path + "|" + (File.Exists(path) ? File.GetLastWriteTimeUtc(path).Ticks.ToString(CultureInfo.InvariantCulture) : "missing");
                if (key != _modelKey)
                {
                    _model = PredictiveModel.Load(path);
                    _modelKey = key;
                }
            }
            catch (Exception ex) when (ex is IOException || ex is InvalidDataException || ex is FormatException || ex is InvalidCastException || ex is KeyNotFoundException)
            {
                _model = null; _modelKey = null;
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
                return;
            }
            PredictiveModel model = _model;

            var status = new List<string>
            {
                "Model: " + model.ParameterNames.Count + " parameter(s) -> " + model.VariableNames.Count + " variable(s); " +
                    model.EnsembleSize + " network(s); trained on " + model.TrainingRuns + " feasible run(s)" +
                    (string.IsNullOrEmpty(model.Created) ? "" : " (" + model.Created + ")"),
                "Parameters (in order): " + string.Join(", ", model.ParameterNames),
            };
            if (model.VariableR2.Count > 0)
                status.Add("Cross-validated R2: " + string.Join(", ", model.VariableNames.Where(n => model.VariableR2.ContainsKey(n))
                    .Select(n => n + " " + model.VariableR2[n].ToString("0.00", CultureInfo.InvariantCulture))));
            if (model.ObjectiveR2.HasValue) status.Add("Cost model R2 (log cost): " + model.ObjectiveR2.Value.ToString("0.00", CultureInfo.InvariantCulture));
            if (model.FeasibilityAuc.HasValue) status.Add("Feasibility model AUC: " + model.FeasibilityAuc.Value.ToString("0.000", CultureInfo.InvariantCulture));

            DA.SetDataList(1, model.VariableNames);
            DA.SetDataList(5, model.ParameterNames);

            // ---- predict
            var parameters = new List<double>();
            if (DA.GetDataTree(InParameters, out GH_Structure<GH_Number> tree) && tree != null)
                foreach (List<GH_Number> branch in tree.Branches)
                    foreach (GH_Number n in branch) parameters.Add(n == null ? double.NaN : n.Value);
            if (parameters.Count == 0)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Connect the Sample Parameters (" + string.Join(", ", model.ParameterNames) + ").");
                DA.SetDataList(6, status);
                return;
            }

            PredictiveModel.Prediction prediction;
            try { prediction = model.Predict(parameters); }
            catch (ArgumentException ex)
            {
                AddRuntimeMessage(GH_RuntimeMessageLevel.Error, ex.Message);
                DA.SetDataList(6, status);
                return;
            }
            foreach (string w in prediction.Warnings) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, w);
            if (model.HasFeasibility && prediction.Feasibility < 0.5)
                AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "The model predicts that no feasible design is likely for these parameters (probability " +
                                  prediction.Feasibility.ToString("0.00", CultureInfo.InvariantCulture) + ").");
            status.AddRange(prediction.Warnings.Select(w => "Warning: " + w));

            // ---- set the variable sliders (scheduled, so slider values never change during a solution)
            if (applyNow)
            {
                var warnings = new List<string>();
                List<GH_NumberSlider> sliders = GhUtil.GetSliders(Params.Input[InSliders], warnings);
                foreach (string w in warnings) AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, w);
                if (sliders.Count == 0)
                    AddRuntimeMessage(GH_RuntimeMessageLevel.Warning, "Connect the variable sliders to Variable Sliders to apply the prediction.");
                else
                {
                    var targets = MatchSliders(sliders, model.VariableNames, out string how);
                    if (targets == null)
                        AddRuntimeMessage(GH_RuntimeMessageLevel.Error, "There are " + sliders.Count + " slider(s) but the model has " +
                            model.VariableNames.Count + " variable(s), and their names do not match: " + string.Join(", ", model.VariableNames) + ".");
                    else
                    {
                        double[] values = (double[])prediction.Variables.Clone();
                        OnPingDocument()?.ScheduleSolution(5, doc =>
                        {
                            foreach (var t in targets)
                            {
                                GH_NumberSlider s = t.Key;
                                decimal v;
                                try { v = (decimal)values[t.Value]; } catch (OverflowException) { continue; }
                                v = Math.Max(s.Slider.Minimum, Math.Min(s.Slider.Maximum, v));
                                s.Slider.RaiseEvents = false;
                                try { s.SetSliderValue(v); } finally { s.Slider.RaiseEvents = true; }
                                s.ExpireSolution(false);
                            }
                        });
                        status.Add("Applied the prediction to " + targets.Count + " slider(s) (matched " + how + ").");
                    }
                }
            }

            Message = model.HasFeasibility ? "feasible " + (100 * prediction.Feasibility).ToString("0", CultureInfo.InvariantCulture) + "%" : "";
            DA.SetDataList(0, prediction.Variables);
            DA.SetDataList(2, prediction.Uncertainty);
            if (model.HasFeasibility) DA.SetData(3, prediction.Feasibility);
            if (model.HasObjective) DA.SetData(4, prediction.Objective);
            DA.SetDataList(6, status);
        }

        /// <summary>Slider -> variable index, by name when every slider name is a model variable, else by wire order.</summary>
        private static List<KeyValuePair<GH_NumberSlider, int>> MatchSliders(List<GH_NumberSlider> sliders, List<string> names, out string how)
        {
            var unique = GhUtil.UniqueNames(sliders.Select(s => s.NickName).ToList(), "x");
            if (unique.All(n => names.Contains(n)))
            {
                how = "by name";
                return sliders.Select((s, i) => new KeyValuePair<GH_NumberSlider, int>(s, names.IndexOf(unique[i]))).ToList();
            }
            how = "in wire order";
            if (sliders.Count != names.Count) return null;
            return sliders.Select((s, i) => new KeyValuePair<GH_NumberSlider, int>(s, i)).ToList();
        }

        protected override System.Drawing.Bitmap Icon => Properties.Resources.predict;

        public override Guid ComponentGuid => new Guid("c3dcf7ac-52fa-4f50-8a19-512694c893b3");
    }
}
