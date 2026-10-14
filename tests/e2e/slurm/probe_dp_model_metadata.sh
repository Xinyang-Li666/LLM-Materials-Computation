#!/bin/bash
set -eo pipefail

: "${DEEPMD_ENV_SCRIPT:?set DEEPMD_ENV_SCRIPT to the vendor env.sh path}"
: "${DEEPMD_HYHAL_BIND:?set DEEPMD_HYHAL_BIND to the host hyhal directory}"
: "${MODEL_PATH:?set MODEL_PATH to the approved .pb model path}"
source "${DEEPMD_ENV_SCRIPT}"

singularity exec \
  --bind "${DEEPMD_HYHAL_BIND}:/opt/hyhal" \
  --bind /public/software/apprepo \
  "${WHERE_IS_SIF}" \
  env DP_MODEL_PATH="${MODEL_PATH}" \
  bash -lc 'source /opt/env.sh; dp show "$DP_MODEL_PATH" type-map'
