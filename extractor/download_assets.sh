#!/usr/bin/env bash
# Pin + download the PolyTrack physics assets for a given version into assets/game/<ver>/.
# Asset layout was discovered via the physics spike — see
#   docs/superpowers/findings/2026-06-14-physics-spike-findings.md
#
# Usage: extractor/download_assets.sh [version]   (default: 0.6.2)
set -euo pipefail
ver="${1:-0.6.2}"
base="https://app-polytrack.kodub.com/${ver}"
out="assets/game/${ver}"
mkdir -p "$out/lib"

# Physics-relevant assets:
#   polytrack_physics.wasm      - C++ physics compiled to WASM (the simulator core)
#   lib/polytrack_physics.js    - emscripten glue (PolyTrackPhysics factory; accepts {wasmBinary})
#   simulation_worker.bundle.js - worker wrapper: 1 ms fixed-timestep loop, postMessage protocol,
#                                 targetSimulationFrames headless batch mode, deterministic Math wasm
#   main.bundle.js              - game/UI/rendering; kept only for message-protocol reference
curl -sSL -m 60 "$base/polytrack_physics.wasm"      -o "$out/polytrack_physics.wasm"
curl -sSL -m 60 "$base/lib/polytrack_physics.js"    -o "$out/lib/polytrack_physics.js"
curl -sSL -m 60 "$base/simulation_worker.bundle.js" -o "$out/simulation_worker.bundle.js"
curl -sSL -m 60 "$base/main.bundle.js"              -o "$out/main.bundle.js"

echo "=== sha256 (record in findings as the version pin) ==="
shasum -a 256 \
  "$out/polytrack_physics.wasm" \
  "$out/lib/polytrack_physics.js" \
  "$out/simulation_worker.bundle.js" \
  "$out/main.bundle.js"
