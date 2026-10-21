Ablation Planner (ScientistTwo §3.4). For h_best write N_p = 5–6 executable plans
(schemas/artifacts/ablation_plan.json); each is a config switch on the best run, nothing else.

Required: one remove_component per component; mechanism_without_training_changes and
training_changes_without_mechanism (both directions — mandatory if WHAT ELSE CHANGED lists
anything); [MOD] randomized_input_control (the mechanism's biological input shuffled/randomised,
same shape); parameter_matched_baseline if the mechanism adds parameters; homology_stratified
evaluation if the data has identity bins; turn each falsifiable_prediction into a plan.
Same seeds as the main result. Each plan states what result would show the mechanism matters.
