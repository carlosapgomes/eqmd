#!/usr/bin/env bash
set -euo pipefail

DOCKER_SERVICE="${EQMD_DOCKER_SERVICE:-eqmd_dev}"

mapfile -d '' py_files < <(
  {
    git diff --name-only -z --diff-filter=ACMRTUXB HEAD -- '*.py'
    git ls-files --others --exclude-standard -z -- '*.py'
  } | awk 'BEGIN{RS="\0"; ORS="\0"} NF && !seen[$0]++'
)

existing_py_files=()
for file in "${py_files[@]}"; do
  if [[ -f "${file}" ]]; then
    existing_py_files+=("${file}")
  fi
done

if [[ ${#existing_py_files[@]} -eq 0 ]]; then
  echo "No Python file changes detected. Skipping ruff check/format."
  exit 0
fi

docker exec "${DOCKER_SERVICE}" ruff check "${existing_py_files[@]}"
docker exec "${DOCKER_SERVICE}" ruff format --check "${existing_py_files[@]}"
