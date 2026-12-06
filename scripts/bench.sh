#!/usr/bin/env bash
# Real measurements (risk analyzer, audit log, memory search, terminal spawn, local model latency).
cd "$(dirname "$0")/.." && exec python3 scripts/bench.py "$@"
