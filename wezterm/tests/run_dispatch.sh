#!/usr/bin/env bash

run_omp_selector() {
  local selector=$1 here=$2
  case $selector in
    --omp-ux-contract) python3 -B -I "$here/../omp/e2e_test.py" --contract ;;
    --omp-interaction-contract) python3 -B -I "$here/../omp/e2e_test.py" --interaction ;;
    --omp-tui-e2e) python3 -B -I "$here/../omp/e2e_test.py" --tui ;;
    --omp-e2e) python3 -B -I "$here/../omp/e2e_test.py" --response ;;
    --omp-search-live) python3 -B -I "$here/../omp/search_live_test.py" ;;
    *) echo "unknown test selector: $selector" >&2; return 2 ;;
  esac
}
