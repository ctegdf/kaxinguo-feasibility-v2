#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 3 ]]; then
    echo '用法：bash run_local.sh 项目根目录 [运行目录] [回传ZIP]' >&2
    exit 2
fi
kit_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
project_dir="$1"
run_dir="${2:-$PWD/R19_run}"
return_zip="${3:-$PWD/R19_RETURN.zip}"
args=(--project "$project_dir")
if [[ -n "${R19_ENDPOINT:-}" ]]; then args+=(--endpoint "$R19_ENDPOINT"); fi
python3 "$kit_dir/run_experiment.py" verify "${args[@]}"
rc=0
python3 "$kit_dir/run_experiment.py" run "${args[@]}" --run-dir "$run_dir" || rc=$?
if [[ -f "$run_dir/manifest.json" ]]; then
    review_args=()
    if [[ -f "$run_dir/completed_reviews.csv" ]]; then
        review_args+=(--reviews "$run_dir/completed_reviews.csv")
    fi
    python3 "$kit_dir/run_experiment.py" collect "${args[@]}" --run-dir "$run_dir" "${review_args[@]}" --output "$return_zip"
fi
exit "$rc"
