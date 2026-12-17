# Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request using `ubuntu-22.04`.

## What CI verifies

- Python syntax for `system_layer/`, `experiments/`, and `tools/`;
- all offline tests under `system_layer/tests/` and `experiments/tests/`;
- Bash syntax for both cgroup scripts and a non-mutating `setup_groups.sh --dry-run`;
- JSON policy/manifest parsing and the six-column CSV template schema;
- PDF signatures and the 12-slide PPTX package shape.

## What CI intentionally does not verify

- no `sudo`, sysfs writes, PID migration, or `SCHED_FIFO` application;
- no ROS 2 Humble runtime, Cyclone DDS, Nav2, RViz, or Go2 hardware;
- no claim that AMCL/controller callback TIDs were found;
- no experimental result or cgroup contention measurement.

Those remain target-host steps documented in `system_layer/README.md` and `experiments/README.md`.
