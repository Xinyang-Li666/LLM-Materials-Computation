# Slurm live acceptance

These scripts are explicit live tests. They are not collected by the default pytest run.
They must run in a new server-side acceptance directory with DPDispatcher 1.0.3 and an
approved low-resource queue. They never contain SSH credentials or private keys.

- `run_dpdispatcher_smoke.py`: submit, monitor, and download a non-material result.
- `run_dpdispatcher_cancel.py`: submit a long wait and cancel it immediately.
- `run_dpdispatcher_recovery.py`: use separate `submit` and `recover` processes to test
  durable recovery without a duplicate scheduler job.
- `run_dpdispatcher_failure.py`: run an intentional non-zero exit with internal retries off.
- `probe_lammps_environment.sh`: inspect LAMMPS, DeePMD, and Green--Kubo capabilities
  without loading a real model.

The scientific DP-model preflight is intentionally absent until a user-supplied model and
its approved usage contract are available.
