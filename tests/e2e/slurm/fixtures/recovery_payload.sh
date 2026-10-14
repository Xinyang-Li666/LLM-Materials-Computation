#!/bin/bash
set -euo pipefail

sleep 10
printf '{"status":"recovered","slurm_job_id":"%s"}\n' \
  "${SLURM_JOB_ID:-missing}" > result.json
