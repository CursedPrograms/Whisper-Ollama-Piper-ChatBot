#!/usr/bin/env bash
# Builds Jenny as one program: bin/jenny (the C++ twin of main.py)
#   ./build_exe.sh           auto: Whisper on Vulkan (NVIDIA, AMD, Pi 5) when glslc is installed, else CPU
#   ./build_exe.sh vulkan    sudo apt install libvulkan-dev glslc
#   ./build_exe.sh cuda      NVIDIA only (CUDA Toolkit)
#   ./build_exe.sh cpu
set -e
cd "$(dirname "$0")"
GPU="${1:-auto}"
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release -DJENNY_GPU="$GPU"
cmake --build cpp/build --target jenny -j
mkdir -p bin models
cp cpp/build/jenny bin/
GGML="$(python3 scripts/stt.py --ggml)"
[ -f "models/$GGML" ] || curl -L -f -o "models/$GGML" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$GGML"
echo "Built bin/jenny.   bin/jenny --selftest   checks Whisper, Ollama, Piper and the voice."
