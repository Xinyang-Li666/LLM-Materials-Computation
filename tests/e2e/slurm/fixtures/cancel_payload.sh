#!/bin/bash
set -euo pipefail

sleep 300
printf '{"status":"unexpected-completion"}\n' > should-not-exist.json
