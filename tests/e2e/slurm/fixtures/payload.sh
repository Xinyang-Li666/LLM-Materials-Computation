#!/bin/bash
set -euo pipefail

printf '{"status":"ok","hostname":"%s","slurm_job_id":"%s"}\n' \
  "$(hostname)" "${SLURM_JOB_ID:-missing}" > result.json
