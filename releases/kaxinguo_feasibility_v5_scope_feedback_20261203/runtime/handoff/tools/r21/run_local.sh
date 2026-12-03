#!/usr/bin/env bash
set -euo pipefail
kit_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project="${1:?用法: bash r21/run_local.sh 项目根目录 [运行目录] [回传zip]}"
run_dir="${2:-R21_run}"
return_zip="${3:-R21_RETURN.zip}"
python_bin="${R21_PYTHON:-python3}"
export PYTHONDONTWRITEBYTECODE=1
extra=()
if [[ -n "${R21_ENDPOINT_QWEN36:-}" ]]; then extra+=(--endpoint-qwen36 "$R21_ENDPOINT_QWEN36"); fi
if [[ -n "${R21_ENDPOINT_QWEN35:-}" ]]; then extra+=(--endpoint-qwen35 "$R21_ENDPOINT_QWEN35"); fi
"$python_bin" "$kit_dir/run_r21.py" verify --project "$project" "${extra[@]}"
set +e
"$python_bin" "$kit_dir/run_r21.py" run --project "$project" --run-dir "$run_dir" --models "${R21_MODELS:-both}" "${extra[@]}"
run_status=$?
set -e
reviews=()
if [[ -f "$run_dir/completed_reviews.csv" ]]; then reviews=(--reviews "$run_dir/completed_reviews.csv"); fi
"$python_bin" "$kit_dir/run_r21.py" collect --project "$project" --run-dir "$run_dir" --output "$return_zip" "${reviews[@]}" "${extra[@]}"
exit "$run_status"
