# Structure operations through the existing Codex entry

Query `matgen_capabilities` without a generator for the compact bound catalog. Query again with
`payload.generator` only for the selected generator's input roles and parameter JSON Schema. The
catalog describes available software, not a successful instance. Choose source structures and
parameters from the current approved research plan. Do not invent a prototype builder when MatGen
does not provide one.

Use `prepare_structures` with `payload.structure_operation`. Its `steps` are ordered and limited to
`import`, `collect_mp`, `generate`, `check`, and `export`. `import.source_refs` are existing project-relative
files. `collect_mp.material_ids` are explicitly chosen MP IDs (up to 20); collection uses the private
configured MP API key and occurs only during execution. `generate.request` follows the
`StructureRequest` contract; source refs may point to prior step results as `@step:<step_id>:<zero-based-index>`.
`check` and `export` consume generated structures. Each operation has a stable `operation_id`, step IDs,
seed, per-step and total output bounds, optional required element set, and a full DP `lammps_type_map`
when exporting data. JSON object keys for that map are decimal type numbers as strings.
For surface→adsorption, generate the surface first. The adsorption step must name that prior
`surface_source_step` and a zero-based `surface_candidate_index` in its ordered candidate list;
its first input references the surface step. The service registers the candidates and records a
hash-bound selection through the existing surface gate before invoking adsorption. If the selection
rule is not agreed, pause at that scientific choice rather than guessing a termination.

Preparation records source hashes, current design/plan/start approvals and bound component identity;
it does not generate structures. If the approved plan contains the exact `operation_id` and request
hash, execute proceeds without another review. Otherwise `prepare_structures` returns
`needs_action_approval`: request an explicit `approve` with `stage: "action"` and that exact frozen
manifest version/hash. Never infer approval from a plain continue message.

Invoke `execute_structures` with only the frozen version and hash, or use `run_until_pause` for a
prepared operation at the READY phase. Read `state`, `outputs`, `sources`, `checks`, `exports`,
`errors`, and `next_actions`. Only `completed` means the whole operation succeeded. `partial` and
`failed` are not accepted computing inputs. Repeating the same execution returns its recorded result;
after an interrupted attempt, `needs_reconciliation` means inspect existing artifacts before the user
decides whether to start a new attempt. `status` and `resume` are read-only.

Outputs and component provenance remain in the project's private `structures/<operation_id>/` tree
and immutable artifact store. Pass verified project-relative refs and full type map to LAMMPS input
preparation. Generation does not establish potential applicability or authorize a scheduler submission.
