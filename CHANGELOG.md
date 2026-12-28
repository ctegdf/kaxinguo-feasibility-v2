# Changelog

All notable changes to this **repository's packaging** are recorded here.

This changelog tracks the packaging/release of the public repo itself — a
separate version axis from the two identifiers frozen inside the dataset,
prompt, schema, and config files themselves: `protocol_version`
(`kaxinguo_feasibility_v3`) and `dataset_id`
(`home_branch_planning_dataset_v6`), both set in
`提示词与接口配置/release_config.json`. These are two distinct strings, not
aliases of each other. Packaging releases (below) can happen without either
frozen identifier changing, and vice versa: see `CONTRIBUTING.md` for when
the frozen identifiers themselves must be bumped.

## [R25 debugging console and paired Qwen runs] - 2026-12-28

### Corrected
- Based the [December 24 results](releases/kaxinguo_feasibility_v5_qwen4_20261224/对比报告.md)
  on the [full second review](releases/kaxinguo_feasibility_v5_qwen4_20261224/Qwen_二审对比.xlsx)
  of all 1,176 episodes. The report and both READMEs now use those verdicts for
  the model comparison. The two new CSVs mirror the workbook's paired cases and
  review evidence. Original scores, supplemental reviews and traces are unchanged.
- Recomputed the comparison with thinking on. Qwen4 gained 73 correct cases
  overall, including 26 among the 222 cases where neither model truncated.

### Added
- Published the [stage 03 console](releases/kaxinguo_feasibility_v5_console_20261204/README.md)
  with the December 4 changes to observation and follow handling, its semantic
  map, the CLI, and selected browser and CLI acceptance sessions.
- Published the [December 24 Qwen4 and Qwen3.6 experiment](releases/kaxinguo_feasibility_v5_qwen4_20261224/README.md)
  with per-case requests, responses, receipts, summaries, paired comparisons,
  anonymized reviews, and the workbook. The four runs share the December 3
  stage 01 harness at source commit `0961d90`.
- Replaced deployment hosts with loopback addresses in the new packages.
  The original capture scripts and compressed episodes retain their recorded
  hashes. Repeat runs use the published directory layout.

### Verification
- Replayed all 1,176 episodes with 4,866 unique responses. All 294 initial
  inputs matched across the four runs after removing model and thinking settings.
  The comparison JSON and four CSV files were reproduced byte for byte.
- Checked 32 manual receipt cases, 13 observation examples, the feedback
  matrix, 294 reference replays and nine fixed Firefox scenarios. All 47
  archived sessions replayed faithfully, including an unfinished Qwen3.6
  run that requested an extra move after speaking. Publication checks used
  recorded responses and local fixtures.

## [R25 scope and executor-feedback follow-up] - 2026-12-03

### Added
- Added a versioned R25 package with stage 01 observation-coverage changes,
  stage 02 execution-feedback handling, and separate evidence for each stage.
- Preserved the complete 294-case Qwen3.6 full-run records, replay verification,
  summary, logs, and run scripts under the package's `full_test_20261203/`.
- Linked the follow-up package from both repository README files. The debugging
  stage 03 manual console is excluded from this package.

### Verification
- The full run uses the stage 01 snapshot and records 294/294 episodes, with
  122 goal completions, 4 correct blocked outcomes, 105 model errors, and 63
  cases pending semantic review. Stage 02 validation is reported separately.

## [Unreleased: protocol v3 / dataset v6 / test design 2] - 2026-10-27

### Changed
- Preserved the working v3 baseline before edits; retained the unfrozen skill
  protocol while versioning the revised catalog as dataset v6.
- Added public D25–D34 for multiple facts, source/time attribution, partial
  completion, dependencies, pre-execution corrections and quoted data.
- Replaced R/S/L/A counting with S/B/A: core S80/B128/A80, plus 14 fixed
  extensions. The original 48 IDs are B00 regressions; prior extensions and
  explicit branch-completion worlds are separately counted in the manifest.
- Added per-goal branch evidence, source migration, content deduplication,
  connected split grouping, architecture exclusions and length/composition audits.
- Added full-catalog local HTTP mock verification, compressed raw trajectories
  with hashes, and reporting slices for core/extensions/legacy/length/branches.
- Model accuracy, deployed schema acceptance and real robot capabilities remain
  unmeasured by these synthetic checks.

## [Previous implementation: protocol v3 / dataset v5] - 2026-10-26

### Changed
- Backed up the preceding v2 prompts/configuration and uncommitted workspace
  before replacing the OBSERVE interface. Versioned the breaking contract as
  `kaxinguo_feasibility_v3` and trajectories as `live_run_trajectory_v3`.
- Added public D01–D24 defaults, recipient evidence, typed target/scope/query
  observations, normal NOT_FOUND/AMBIGUOUS results, and serial WAIT.
- Extended bounded ASK collection and finite repeats; runtime-learned repeat
  counts remain STEP_ONLY. Retained FOLLOW/MOVE_RELATIVE behavior.
- Introduced R48/S80/L80/A80 coverage, family-safe splits, legal snapshots,
  explicit old extension regression, and independent policy/goal constraints.
- Updated the runner, mock server, examples, CI and CSV summaries for six
  skills, actual clarification turns, virtual waits, architecture exclusions,
  manual review, grouped metrics, and version separation.
- This release supplies reproducible synthetic checks. No real-model,
  deployed structured-schema backend, perception or robot result is claimed.

## [Previous implementation: protocol v2 / dataset v4] - 2026-10-26

### Changed
- Built a new protocol/dataset pair for one-target FOLLOW with location,
  duration, user-stop, and ANY_OF completion, plus MOVE_RELATIVE translation
  and in-place rotation. The v1 release stays traceable through Git history
  and `原始release_manifest_frozen.json`.
- Migrated the original 48 scenario IDs without changing their task wording;
  added 33 scenarios across 25 public goals for follow, motion, and
  clarification. BT and STEP share the new feedback contract.
- Added pending multi-turn ASK and active FOLLOW event handling, strict
  attribution, UNLOCALIZED state, v2 trajectories, and version-aware CSV
  summaries. Updated prompts, schemas, examples, CI, and bilingual docs.
- Verified synthetic fixtures and mock flows only. No real model or robot was
  used to evaluate the v2 extension.

## [1.0.1] - 2026-10-15

### Changed
- Filled in the attribution placeholders left open in 1.0.0:
  `CITATION.cff`'s `authors` (recorded as a CFF `entity` — `name: ctegdf` —
  rather than a parsed `person`, since it's a chosen public handle, not a
  real name split into given/family names) and `date-released`
  (`2026-10-15`), and the copyright/attribution line in `LICENSE` and
  `LICENSE-DATA` (`ctegdf`). `README.md`/`README_zh.md`'s citation section
  updated to match; no other content changed.

## [1.0.0] - 2026-10-15

Initial public packaging release.

### Added
- Bilingual root `README.md` / `README_zh.md` replacing the previous
  internal packaging notes as the primary entry point. The former
  `运行代码与说明/README_zh.md` is now a short navigation stub pointing here
  and at the new per-topic docs.
- `运行代码与说明/各阶段预期输出.md` and `STAGE_OUTPUTS.md`: an 8-stage,
  bilingual walkthrough of expected output at each step, from environment
  setup through `summarize_results.py`, quoting real excerpts from the
  committed `运行结果/mock_runs/` example trajectories and CSVs.
- `live_runner.py`, `mock_server.py`, `summarize_results.py`: new tooling
  for actually running an evaluation against a reader's own model endpoint
  (or the committed mock fixtures) and summarizing results into CSV. These
  are **not** part of the frozen `kaxinguo_feasibility_v1` protocol/dataset
  — they are evaluation harness code that operates on top of it, and can
  evolve independently (see `CONTRIBUTING.md` §2).
- `LICENSE` (MIT, code) and `LICENSE-DATA` (CC BY 4.0, dataset/prompts/
  schemas/docs) as two separate license files, since a single root
  `LICENSE` would misleadingly imply one license covers everything.
- `CITATION.cff` for citing this release (author/affiliation fields are
  placeholders pending the maintainer's decision).
- `运行代码与说明/release_manifest.json`, regenerated to cover the current
  state of the entire packaged repository (sha256 per file), distinct from
  the original internal `kaxinguo_feasibility_v1` release manifest.
- `.github/workflows/ci.yml`: runs the offline protocol regression
  (`verify_release.py`) plus a full mock-server walkthrough
  (`mock_server.py` + `live_runner.py --mock` + `summarize_results.py`) on
  every push/PR, with no secrets and no real model required.

### Unchanged
- The dataset, prompt, and config files under `数据集及参考计划/` and
  `提示词与接口配置/`, and the seven original scripts in
  `运行代码与说明/` (`adapters.py`, `protocol.py`, `observation_render.py`,
  `generate_schemas.py`, `build_reference_plans.py`, `verify_release.py`)
  plus `verification_report.json`, are byte-identical to the internal
  `kaxinguo_feasibility_v1` frozen release. See
  `运行代码与说明/原始release_manifest_frozen.json` for that release's
  original per-file SHA-256 hashes (33 files).
- The frozen identifiers themselves — `protocol_version:
  "kaxinguo_feasibility_v1"` and `dataset_id:
  "home_branch_planning_dataset_v3"` — are unchanged by this packaging
  release.

[1.0.1]: #101---2026-10-15
[1.0.0]: #100---2026-10-15
