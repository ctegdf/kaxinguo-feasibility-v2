# Contributing

This repository has two very different kinds of content, and they are governed
by different rules. Read the root `README.md` / `README_zh.md` first for the
overall layout; this file only covers process.

## 1. The versioned dataset and protocol (do not edit released versions in place)

Everything under `数据集及参考计划/`, `提示词与接口配置/`, and the pre-existing
scripts in `运行代码与说明/` (`adapters.py`, `protocol.py`,
`observation_render.py`, `generate_schemas.py`, `build_reference_plans.py`,
`build_single_task_suite.py`, `verify_release.py`, and `verification_report.json`) is the **versioned**
release, identified by two separate fields in
`提示词与接口配置/release_config.json`: `protocol_version`
(`kaxinguo_feasibility_v3`) and `dataset_id`
(`home_branch_planning_dataset_v6`). They are independent identifiers, not
two names for the same thing — a fix might need to bump one, the other, or
both, depending on what changed.

- If a released scenario, schema, prompt, or reference plan is wrong, explain
  the defect and publish the fix with a new internally consistent version.
  Do not silently change the meaning of an already released version pair.
- Any accepted fix to frozen content must ship as a **new, internally
  consistent version** — not a single-field edit. In particular,
  `live_runner.py` hard-fails if `release_config.json`'s `protocol_version`
  ever disagrees with the `VERSION` constant hardcoded in `protocol.py`
  (`adapters.py`'s request builder and every schema's `protocol_version`
  `const` make the same assumption). So bumping `protocol_version` means
  cutting a new frozen core: update `protocol.py`'s `VERSION` **and**
  `generate_schemas.py`'s own `VERSION` constant — the two are separate
  hardcoded literals, not one shared import, so updating only `protocol.py`
  and re-running `generate_schemas.py` silently regenerates schemas that
  still embed the old version — then regenerate the schemas
  (`generate_schemas.py`), extension cases (`build_single_task_suite.py`),
  reference plans (`build_reference_plans.py`), and request examples
  (`generate_examples.py`) so their embedded `protocol_version` values
  agree, update every data file that embeds the old value, bump
  `release_config.json`, regenerate `运行代码与说明/release_manifest.json`,
  and add a `CHANGELOG.md` entry describing exactly what changed and why.
  A `dataset_id` bump (new/changed scenarios without a protocol change) is
  narrower but still needs the manifest regenerated and a changelog entry.
  Silent in-place edits to a version that's already been referenced
  elsewhere defeat the point of freezing it — reproducibility requires that
  a given `protocol_version`/`dataset_id` pair always means the same bytes.
- PRs that touch anything under `提示词与接口配置/` or `数据集及参考计划/`
  without going through the coordinated bump above will be asked to do so
  before merge.

The current v3 protocol is still a development contract. Test-design revision 2
changes public defaults and the authored dataset to v6 without redefining the
six skill parameter shapes. Do not equate a test-design revision with a protocol
release. Preserve backups and migration evidence, and regenerate all dependent
artifacts together.

## 2. The tooling (`live_runner.py`, `mock_server.py`, `verify_full_mock.py`, `summarize_results.py`)

This is ordinary, evolvable code, not frozen data. Bug reports, flag
additions, and refactors are welcome as normal PRs.

- Match the existing style: short module docstrings explaining the *why* or
  the one non-obvious invariant, not a comment on every line. Prefer
  self-explanatory names over inline narration. Don't add docstrings/comments
  to every function just to document the obvious.
- Keep stdlib-only by default (`http` transport). If a change needs a new
  third-party dependency, call it out explicitly in the PR description and
  in `requirements.txt` — don't add a silent import.
- Any incompatible change to existing trajectory fields requires a trajectory
  schema bump. Compression of the same JSON content does not change its schema.
  CSV reports are derived artifacts: record column additions in the changelog,
  group by dataset/settings, and use fresh output directories across revisions.

## 3. Reporting issues

For both categories, a good issue includes: what you ran (exact command
line), what you expected, what you got, and whether you were on `--mock` or
a real endpoint. For real-endpoint issues, please don't paste API keys,
endpoint URLs, or raw model responses that might contain either — redact
before posting.

## 4. Documentation

Changes to `README.md` / `README_zh.md` or the stage-output docs
(`运行代码与说明/各阶段预期输出.md` / `STAGE_OUTPUTS.md`) should keep the two
language versions structurally matched (same sections, not a line-by-line
translation). If you add a real command-output excerpt, it must be copied
from an actual run — never hand-authored and labeled as program output.

## 5. Catalog coverage and evaluation

Each claimed rule or branch needs actual case IDs, independent assertions and
run evidence. Keep original regression IDs and source replies, and report any
semantic migration explicitly. Core quotas, fixed extensions, prior extensions,
protocol negatives, mutations and snapshots are distinct counting units.

Do not construct oracle outcomes from expected/reference decisions. Keep
identical public goals on one BT and grouping component; do not split family,
contrast or paraphrase relations across development and heldout. Preserve
legitimate short circuits, independent observation orders and unresolved free
text review rather than enforcing one reference wording. Never infer model
quality from mock or transport completion.
