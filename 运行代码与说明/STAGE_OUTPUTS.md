# V3 stage outputs

> 本文中的 v5 数量和旧 single_/L/R 场景 ID 属历史示例。当前为 dataset v6、S/B/A 三类；规范结果与真实运行证据见 [本轮验收](../TESTSET_COMPLETION_ACCEPTANCE.md)。对外可调用参数仍使用 v3 协议。

This guide describes output contracts, not hand-authored test results.
For actual counts and failures inspect the generated verification report and
fresh mock trajectories. Historical v1 mock files are retained as archives;
do not feed them to the current v3 summarizer.

1. `generate_schemas.py` writes six self-contained schema files from the current
   shared map/capabilities. All protocol constants must be v3. It does not
   test whether a deployed structured-output backend accepts those schemas.
2. `build_single_task_suite.py` builds the R48/S80/L80/A80 suite and keeps the
   previous 33-case extension separate. It writes public inputs, private
   facts/scripts, reference traces, coverage, family/contrast split assignments,
   E01–E14 blueprint mapping and legal STEP snapshots. Audit labels and future
   facts are not planner input.
3. `build_reference_plans.py` writes the compatible one-shot trees. STEP_ONLY
   dynamic repeat tasks are excluded from BT comparison, not silently changed
   into replanning trees.
4. `generate_examples.py` writes HTTP/SDK requests and a completed ASK example
   from validated public context. `skill_completed_examples.json` includes
   concrete requests/results for new queries/resolutions, WAIT, and retained
   FOLLOW/MOVE_RELATIVE variants.
5. `verify_release.py` writes `verification_report.json`. It checks fixture,
   adapter and supported BT replay, independent task constraints, privacy and
   splits. `python3 -m unittest discover -s tests -v` separately reports
   lifecycle, negative and mutation checks.
6. `mock_server.py --bt-test-id single_S09_001 --step-test-id single_L01_001`
   serves one configured fixture per architecture. Responses carry mock_notice;
   STEP requests must contain the matching completed-event prefix. Start the
   server in its own terminal, then run the README's two live_runner commands.
7. `live_runner.py --mock ... --out-dir <fresh-dir>` writes one v3 JSON trajectory
   per episode, including public requests, completed results, metadata,
   counters and independent evaluation. WAIT advances virtual time only;
   the next planner call waits for its result. A correct blocked recipient
   task can have outcome FINISHED and goal_completed=false. An unsupported BT
   architecture has outcome ARCHITECTURE_UNSUPPORTED and zero API calls.
8. `summarize_results.py --runs-dir <fresh-dir> --include-mock` writes the CSVs
   below. The default excludes mocks. Version mismatch fails explicitly.
9. `generate_release_manifest.py --check` confirms current source and generated
   bytes match the release manifest. To freeze authorized changes, first run
   the generator without --check. The manifest excludes itself; the original
   v1 manifest keeps its historical meaning.

| CSV | Meaning |
|---|---|
| scenarios.csv | Per-run metadata, outcome, separate policy/goal judgments, human criteria, counters and diagnostics |
| families.csv | Family counts, judged denominators, policy correctness and feasible goal completion |
| groups.csv | R/S/L/A and extension coverage, family macro rates, pending and BT exclusion counts |
| skills.csv | Six-skill required/matched calls, parameter errors and actual call counts |
| behavior_rates.csv | Clarification, evidence, premature action/finish, refresh and repetition rates with numerators/denominators |
| diagnostics.csv | Raw task-error counts including observation target/scope/query errors |
| contrasts.csv | Explicit one-factor pair coverage from minimal_contrasts.json and joint policy correctness |
| costs.csv | API calls, tokens, latency, ASK user turns and virtual WAIT seconds |

A blank rate means no measured denominator. Pending language judgments are
reported explicitly. A six-criterion human review can confirm or reject a
run; saved annotations are merged only for the same run UUID. Latest runs
enter metrics, but older reviews are retained. Mock rates are synthetic
software checks, never real-model planning accuracy.

The full model run defaults to the development split with `--all`; selecting
`--split heldout` or `--split all` is explicit. Preserve family/split assignment
when deriving snapshots, and do not tune prompts on reserved model results.
