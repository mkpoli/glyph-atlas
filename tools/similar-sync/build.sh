#!/usr/bin/env bash
# Build or test against the PyTorch of a Python environment: tools/similar-sync/build.sh PATH/TO/.venv build|test
set -euo pipefail
venv=$(realpath "$1")
cd "$(dirname "$0")"
torch=$(echo "$venv"/lib/python3*/site-packages/torch)
export TORCH_LIB="$torch/lib" CXX="$PWD/cxx20"
export PATH="$venv/bin:$PATH" LIBTORCH_USE_PYTORCH=1 LIBTORCH_BYPASS_VERSION_CHECK=1 RUSTFLAGS="-C link-arg=-Wl,-rpath,$torch/lib"

cargo "${@:2}" --release
