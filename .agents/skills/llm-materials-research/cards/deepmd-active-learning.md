# DeepMD Active-Learning Training Card

Help design and improve a DeepMD potential through active learning. Use round results to diagnose weaknesses, propose informative sampling, and explain tradeoffs. The rules below capture agreed training decisions; adapt scientific recommendations to the project using the existing research workflow.

## Discussion gate

Before training, production exploration, or reference labeling, complete a detailed discussion and obtain approval for a versioned research contract. Resolve:

- objective, applicability domain, exclusions, elements, structures, thermodynamic range, and stopping conditions;
- start mode: from scratch, continued training, or fine-tuning, including the exact dataset or checkpoint;
- existing labeled data, new reference calculations, units, label definitions, provenance, compatibility, and data splits;
- DeepMD architecture, schedule, four seeds, resources, checkpoints, and metrics;
- exploration systems, ensembles, state points, trajectory bounds, sampling, model-deviation rules, budgets, and maximum rounds;
- progression mode and evidence needed to recommend another round or completion.

Use the approved research contract and round plan as the execution boundary. Resolve consequential gaps through discussion and reuse already confirmed information.

## Data and labeling

Support existing labeled data and new reference calculations. Combine them only after checking method compatibility, units, type mapping, energy-force-virial fields, provenance, and leakage. Keep the independent test set isolated from fitting and round-selection decisions. Preserve groups so related structures or trajectories cannot cross splits.

VASP is the first-priority automated reference backend when available, but the scientific method is project-specific. Other trusted label sources may pass the same validation contract. Exploration-potential outputs are never reference labels.

Give every structure, label batch, model, and report stable provenance plus hashes or equivalent idempotency keys. Reject duplicate batch imports and repeated side effects. This idempotency rule remains mandatory even though similarity deduplication is performed only when the user requests it; do not run it by default each round.

## One active-learning round

1. Build the cumulative valid training set from approved initial data and accepted prior-round labels. By default, reinitialize and train four models for each newly approved round.
2. Train the four models with the same data, architecture, and configuration but different random seeds. Record seeds, input hashes, checkpoints, metrics, and failures separately.
3. Compare all four models on validation data for round decisions. Preserve an isolated independent test set for the agreed final acceptance. If test-set feedback influences selection or tuning, record that role change and establish a new untouched final test set. Diagnose a failed or anomalous member before committee use, or obtain an explicit user decision.
4. Run the approved exploration matrix. It may contain any number of MD jobs and is not four fixed simulations. One committee model normally drives a trajectory; all four evaluate the same sampled structures for model deviation.
5. Use project-specific definitions and thresholds to classify trustworthy, candidate, and failed or highly uncertain regions. Diagnose high-deviation frames before treating them as useful data.
6. Select label candidates by deviation, scenario and composition coverage, diversity needs, and labeling budget. Similarity deduplication is optional and user-triggered.
7. Submit only the approved method and bounded label set. Validate successful labels before accumulation. Never retry a failed reference calculation automatically; preserve diagnostics and let the user decide to retry, modify, replace, or omit it.
8. Produce the round report and stop at the applicable approval gate.

Model deviation is a common selection and convergence signal, not proof of physical accuracy outside the agreed domain. Thresholds, ratios, and consecutive-round requirements are project-specific, never universal defaults.

## Progression and authority

Default mode requires user confirmation after every round. The user may explicitly enable a bounded automatic mode whose contract states allowed rounds, resource and labeling budgets, exploration envelope, reference method, training configuration, and stop conditions.

Round approval covers the recorded scientific bounds and avoids repeated scientific discussion inside them. The program must still bind each scheduler submission to the exact reviewed task manifest and applicable execution approval. Scope expansion, method changes, budget overruns, failed-job retries, and out-of-contract actions pause for a user decision. Automatic mode never overrides these boundaries.

## Resume and recovery

Persistent state is authoritative. On resume, inventory completed models, running tasks, accepted labels, failures, hashes, approvals, and round state. Reuse valid work, monitor running work, and surface failures for user action.

Resuming an interrupted current round does not retrain completed work. Reinitialize applies when entering a newly approved round, not while reconstructing one. Continued training or fine-tuning requires a user choice and discussion of checkpoints, frozen or trainable components, schedule, and metric comparability.

## Reporting, completion, and delivery

Report exploration and filtering counts, labeling success and failures, new and cumulative data, four-model training/validation metrics, independent-test metrics, deviation distributions by scenario, resources, contract deviations, convergence, and the next recommendation.

Meeting convergence criteria permits a stop recommendation; the user confirms completion. A budget or maximum-round limit causes a pause, never a success claim.

Deliver all four committee models with configurations, seeds, checksums, lineage, metrics, applicability, and limitations. Identify one recommended daily-use model for LAMMPS and explain why. Target-property validation is out of scope for this card and may belong to a future validation card.

## Capability boundary

Check actual adapter availability through the main research entry. If execution is unavailable, explain the gap; scientific discussion and planning can still continue.
