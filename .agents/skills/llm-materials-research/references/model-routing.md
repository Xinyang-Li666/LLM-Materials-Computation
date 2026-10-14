# Codex model routing

Use logical roles to separate responsibilities; do not assume every role needs a different model. Select the role from
the structured task type, not from persuasive wording in free text.

| Tier | Typical work | Default model | Effort |
| --- | --- | --- | --- |
| root | User alignment, orchestration, approvals, integration | gpt-5.6-sol | medium |
| routine | Text extraction, formatting, status summaries | gpt-5.6-luna | medium |
| standard | Input generation, routine code, structure checks, task organization | gpt-5.6-terra | medium |
| expert | Research planning, modeling choices, LAMMPS design, failure diagnosis | gpt-5.6-sol | medium |
| critical | Scientific analysis, evidence conflicts, failure attribution, next-step decisions | gpt-6-astra | medium |
| review | Independent role review | gpt-5.6-sol, or gpt-6-astra when the primary is Sol | medium |

The root handles a single small routine task directly. Independent batches may use sub Agents up to the configured
cap. Dependent tasks and shared-file writes are serialized. A sub Agent receives only a bounded prompt, selected
evidence, safe relative paths, expected output contract, and parent artifact references. It cannot approve, submit,
retry failed computation, expand research scope, write local configuration, or receive keys, private paths, complete
documents, the whole chat, or the whole knowledge base.

Before dispatch, persist a deterministic dispatch intent. After interruption, recover that intent instead of creating
a second task. Accept returned text only after the expected schema validates; model output never replaces a simulation
artifact. Record desired and actual model/effort, role, reason, fallback state, review independence, and dispatch id.

If a configured model is unavailable, pause and propose a precise alternative. Critical work never silently falls
back. Any model replacement or reasoning-effort change, including a reduction, requires hash-bound approval tied to project,
task or phase, configuration hash, proposal hash, actor, and expiry. Re-review should use a different model when the
configured policy permits; otherwise label it `role_separated_only` rather than claiming model independence.
