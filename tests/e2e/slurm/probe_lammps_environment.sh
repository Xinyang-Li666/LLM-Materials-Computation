#!/bin/bash
set -eo pipefail

module purge
: "${DEEPMD_ENV_SCRIPT:?set DEEPMD_ENV_SCRIPT to the vendor env.sh path}"
: "${DEEPMD_HYHAL_BIND:?set DEEPMD_HYHAL_BIND to the host hyhal directory}"
source "${DEEPMD_ENV_SCRIPT}"

printf 'singularity=%s\n' "$(singularity --version)"
if [[ -z "${WHERE_IS_SIF:-}" ]]; then
  printf 'WHERE_IS_SIF is not defined\n' >&2
  exit 2
fi
printf 'container_configured=yes\n'
singularity exec \
  --bind "${DEEPMD_HYHAL_BIND}:/opt/hyhal" \
  --bind /public/software/apprepo \
  "${WHERE_IS_SIF}" \
  bash -lc 'source /opt/env.sh; lmp_mpi -h | sed -n "1,16p"'
printf '%s\n' '--- required capabilities ---'
singularity exec \
  --bind "${DEEPMD_HYHAL_BIND}:/opt/hyhal" \
  --bind /public/software/apprepo \
  "${WHERE_IS_SIF}" \
  bash -lc \
  'source /opt/env.sh; lmp_mpi -h | grep -E "deepmd|heat/flux|centroid/stress/atom"'

set +e
deepmd_probe="$({
  singularity exec \
    --bind "${DEEPMD_HYHAL_BIND}:/opt/hyhal" \
    --bind /public/software/apprepo \
    "${WHERE_IS_SIF}" \
    bash -lc \
    "source /opt/env.sh; lmp_mpi -log none -in '${PWD}/fixtures/probe_deepmd.in'"
} 2>&1)"
deepmd_status=$?
set -e
printf '%s\n' "${deepmd_probe}" | grep -Ei 'deepmd|pair style|model|unknown|unrecognized' || true
if printf '%s\n' "${deepmd_probe}" | grep -Eqi 'unknown pair|unrecognized.*deepmd'; then
  printf 'deepmd_pair_style=unavailable\n' >&2
  exit 3
fi
printf 'deepmd_pair_style=recognized (expected probe exit=%s)\n' "${deepmd_status}"
