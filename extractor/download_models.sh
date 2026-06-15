#!/usr/bin/env bash
# Download the PolyTrack GLB model assets for a given version.
# These contain the collision meshes needed by the physics engine.
#
# Usage: extractor/download_models.sh [version]   (default: 0.6.2)
#
# Output: assets/game/<ver>/models/{road,road_wide,planes,blocks,pillar,signs,wall_track,car}.glb
# (git-ignored; sha256 hashes are pinned below as the version record)
set -euo pipefail
ver="${1:-0.6.2}"
base="https://app-polytrack.kodub.com/${ver}"
out="assets/game/${ver}/models"
mkdir -p "$out"

MODELS=(
  "models/road.glb"
  "models/road_wide.glb"
  "models/planes.glb"
  "models/blocks.glb"
  "models/pillar.glb"
  "models/signs.glb"
  "models/wall_track.glb"
  "models/car.glb"
)

for m in "${MODELS[@]}"; do
  fname="${m##*/}"
  echo "Downloading $m -> $out/$fname ..."
  curl -sSL -m 120 "$base/$m" -o "$out/$fname"
done

echo ""
echo "=== sha256 (record in findings as the model version pin) ==="
shasum -a 256 "$out"/*.glb
