#!/usr/bin/env bash
# Start the WONBA UI (local only). Extra args go to `wonba serve`.
cd "$(dirname "$0")/.." && exec python3 -m wonba serve "$@"
