# Kaxinguo single-task planning v3

This repository compares one-shot behavior trees (BT) with one concrete decision
per completed event (STEP) for a simulated home robot. The current unfrozen
protocol is `kaxinguo_feasibility_v3`; the dataset is
`home_branch_planning_dataset_v6`, implementing test-design revision 2.
中文说明见 [README_zh.md](README_zh.md).

## R25 console and model results

| Date | Package | Contents |
| --- | --- | --- |
| 2026-12-24 | [Qwen4 vs. Qwen3.6 after full review](releases/kaxinguo_feasibility_v5_qwen4_20261224/对比报告.md) | [Second-review workbook](releases/kaxinguo_feasibility_v5_qwen4_20261224/Qwen_二审对比.xlsx) · [Case-by-case results](releases/kaxinguo_feasibility_v5_qwen4_20261224/二审逐题对照.csv) · [Offline verification](releases/kaxinguo_feasibility_v5_qwen4_20261224/README.md) |
| 2026-12-04 | [Chinese debugging console](releases/kaxinguo_feasibility_v5_console_20261204/README.md) | Stage 03 web and CLI sessions, semantic map, execution feedback, offline scenarios and replay |
| 2026-12-03 | [Observation scope and executor feedback](releases/kaxinguo_feasibility_v5_scope_feedback_20261203/README.md) | Stage 01 full run on 294 cases and separate stage 02 receipt checks |

**The December 24 results follow [Qwen_二审对比.xlsx](releases/kaxinguo_feasibility_v5_qwen4_20261224/Qwen_二审对比.xlsx).**
The second review checked all 1,176 episodes against the user instructions,
public protocol and execution receipts. The archive retains automatic scores
and the earlier review of a subset of pending cases for comparison.

| Thinking | Qwen3.6 correct | Qwen4 correct | Qwen4 net gain |
| --- | ---: | ---: | ---: |
| Off | 183/294 (62.24%) | 237/294 (80.61%) | +54 cases (+18.37 pp) |
| On | 180/294 (61.22%) | 253/294 (86.05%) | +73 cases (+24.83 pp) |

All four runs used the stage 01 snapshot with a 2,048-token output limit per
step. Correct outcomes include goals achieved and correctly blocked cases.
Pending cases, environment failures and truncations remain in the denominator of 294.

## Root v3 test suite

The fixed blueprint contains **288 core scenarios plus 14 fixed extensions**.
The core is S80 (simple skills), B128 (80 new branch/long tasks plus the original
48 regressions), and A80 (ambiguity/boundaries). Each case has exactly one S/B/A
primary group. The preceding 33 FOLLOW/MOVE_RELATIVE scenarios and additional
branch-completion worlds are retained in separate extension slices; their
actual IDs and total counts are in
[catalog_manifest.json](数据集及参考计划/catalog_manifest.json).

## Task and execution contract

The six callable skills are MOVE_TO, MOVE_RELATIVE, FOLLOW, OBSERVE, SAY and
WAIT. ASK and FINISH are control decisions. The public configuration and both
prompts expose D01–D34. A recipient-specific notification needs current matching
presence evidence; a place announcement does not. An unmet recipient or required
information goal ends blocked after the explicitly required independent cleanup.
A successful user-declared alternative branch can end completed.

Multiple requested facts remain bound to their object, scope, query and source
event/time. Reports deliver each requested item; overlapping views are not
silently added. Independent supported subgoals are performed even when another
requirement is unsupported, unless the user required all-or-nothing execution.
Preparation serving only an unsupported goal is omitted. Quotes and observed
card text remain data except for the user's explicit finite content branches.

OBSERVE uses `target={ref, selection}`, `scope={view_id}` and `query_type`.
Capabilities limit queries and target types per view. SINGLE queries distinguish
RESOLVED, NOT_FOUND and AMBIGUOUS; missing and ambiguous values are null.
Empty collections/counts, false presence, and a present blank card are normal
resolved results. Object categories do not provide object counts.

WAIT is a serial downstream action: receipt is not completion, and only the
matching successful result advances execution. The synthetic environment uses
actual elapsed virtual time, including explicitly scripted action durations;
OBSERVE samples at action start before its duration advances the clock.
Finite repetitions use AFTER_PREVIOUS_COMPLETION, with a first wait unless the
user requested an immediate first round. Historical facts remain available;
current facts after WAIT require a fresh observation.

FOLLOW retains duration, arrival, USER_STOP and ANY_OF endings. USER_STOP ends
only the active FOLLOW. MOVE_RELATIVE retains ordered forward/backward and
in-place rotations; full turns are not discarded. Actual location feedback,
including UNLOCALIZED, governs subsequent navigation. Incomplete ASK replies stay
pending and preserve known slots. See the
[execution interface](运行代码与说明/STEP_EXECUTOR_INTERFACE.md).

## Data, architecture and evaluation

Public requests contain only the current task, public configuration, legitimate
state/bindings and completed events. Hidden worlds, future replies, expectations,
reference programs, metadata, family and split labels never enter planner input.
The oracle reads world facts and actual request/time; it does not derive results
from expected actions or reference traces.

The generated audit files make the coverage claims inspectable:

| Artifact | Purpose |
|---|---|
| `test_inputs.json`, `validation_data.json` | Public payloads and separately held worlds, assertions and verified traces |
| `legacy_case_map.json` | One-to-one migration of the original 48 IDs, goals and replies |
| `catalog_manifest.json`, `coverage_matrix.json` | Core/extension counts and D/F/M/C/E obligations mapped to actual cases |
| `branch_manifest.json` | Per-public-goal leaves, condition truth, independent effects and gaps |
| `minimal_contrasts.json`, `dedup_report.json` | Declared contrasts and input/world duplication checks |
| `split_manifest.json`, `split_integrity_report.json` | Connected grouping across families, goals, contrasts and language relations |
| `architecture_manifest.json` | Applicable STEP/BT cases and explicit STEP_ONLY reasons |
| `length_composition_report.json`, `step_snapshots.json` | Verified decision lengths, skill combinations and legal context snapshots |

These files are under `数据集及参考计划/`. The new core targets a grouped 60/40
development/heldout split; actual counts are reported. Construction and protocol
audit inspect the authored scenarios, so heldout labels alone do not establish
unseen model generalization. Original regressions are not generalization data.
No estimate of real household-language coverage is claimed.

STEP covers the full catalog. BT is compared only on its expressible subset,
with one tree per identical public input. Runtime-learned repetition counts,
public-history inputs and unsupported reference operations are explicitly
excluded rather than replaced with replanning or hidden constants.

Independent assertions separate `policy_correct` from `goal_completed` and
predeclare scenario feasibility. Correct blocked behavior can satisfy policy
without achieving the original goal. Legal short circuits, independent query
orders, ANY_OF permutations and faithful reports are not required to copy one
reference trace. Free text that cannot be reliably judged stays pending semantic
review. Wrong-trajectory mutations and valid alternatives are reported separately.

## Run the checks

Python 3.10+ and the existing `jsonschema==4.26.0` dependency are required.
HTTP transport uses the standard library; the OpenAI SDK is optional.

```bash
python3 -m pip install -r requirements.txt
python3 运行代码与说明/generate_schemas.py
python3 运行代码与说明/generate_testset_schema.py
python3 运行代码与说明/build_single_task_suite.py
python3 运行代码与说明/build_reference_plans.py
python3 运行代码与说明/generate_examples.py
python3 运行代码与说明/verify_release.py
python3 -m unittest discover -s tests -v
python3 运行代码与说明/generate_release_manifest.py --check
```

Run the handoff's 24-case smoke subset or the entire catalog through local HTTP:

```bash
python3 运行代码与说明/verify_full_mock.py --smoke
python3 运行代码与说明/verify_full_mock.py --all
```

The full run writes `运行代码与说明/full_mock_verification_report.json` and
compressed JSON trajectories under `运行结果/mock_runs_v6/`. Every raw artifact
has a SHA-256 entry. Use a fresh `--out-dir` for another run; `--report` changes
the report destination. `--compression none` retains plain JSON. Both formats
can be summarized directly:

```bash
python3 运行代码与说明/summarize_results.py --runs-dir 运行结果/mock_runs_v6 --include-mock
```

CSV reports separate S/B/A, core/fixed/prior/additional extensions, B's original
regressions, length bands, families, branches, contrasts, six skills and cost.
Judged and pending counts, feasible denominators, and explicitly named lower
bounds prevent missing semantic reviews from being silently counted as passes.
Mock responses are authored fixtures, not model inference; their rates are
software checks only. CI runs the smoke subset after offline checks.

For an individual HTTP walkthrough:

```bash
python3 运行代码与说明/mock_server.py --bt-test-id S09-02 --step-test-id B01-02
python3 运行代码与说明/live_runner.py --mock --architecture step --test-id B01-02 --model mock-v6 --endpoint http://127.0.0.1:8800 --out-dir /tmp/kaxinguo-v6-demo
```

Real model runs use the same live runner without `--mock`; inspect `--help`
for architecture, transport and split options. Backend structured-output
acceptance must be measured separately from local schema/mock checks.

The requirement-by-requirement completion record is in
[TESTSET_COMPLETION_ACCEPTANCE.md](TESTSET_COMPLETION_ACCEPTANCE.md).

## Versions, backup and limitations

Before this revision, the complete working v3 source and configuration were
archived at `../备份/kaxinguo_before_testset_completion_20261027_152434/`, with a
hash manifest. The preceding prompt backup remains at
`../备份/kaxinguo_before_observe_wait_20261026_165122/`. The protocol was still
unfrozen, so this revision keeps v3 and advances the dataset to v6. The historical
v1 frozen manifest remains unchanged. Regenerate the current release manifest
after authorized edits, then verify it with `--check`.

No real model quality, deployed vLLM schema acceptance, perception, robot control
or real-user stopping result is established by these fixtures. The project does
not implement task queues, generic cancellation/modification, background or
absolute-time scheduling, external event triggers or physical failure recovery.
Synthetic object binding is not evidence of real identity recognition.

## License and citation

Code uses MIT (`LICENSE`); data, prompts, schemas and documentation use CC BY 4.0
(`LICENSE-DATA`). Citation metadata is in `CITATION.cff`.
