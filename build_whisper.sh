#!/usr/bin/env bash
# Builds whisper.cpp's whisper-server into bin/ and downloads Jenny's Whisper model into models/.
#   ./build_whisper.sh           auto: Vulkan when glslc is installed, else the processor
#   ./build_whisper.sh vulkan    any GPU: NVIDIA, AMD, Intel, Raspberry Pi 5 (sudo apt install libvulkan-dev glslc)
#   ./build_whisper.sh cuda      NVIDIA only (CUDA Toolkit)
#   ./build_whisper.sh cpu
# On Linux with an AMD card, PyTorch's ROCm build also runs Whisper on the GPU (see the README).
set -e
cd "$(dirname "$0")"
GPU="${1:-auto}"
if [ "$GPU" = auto ]; then
    if command -v glslc >/dev/null 2>&1; then GPU=vulkan; else GPU=cpu; fi
fi
case "$GPU" in
    vulkan) FLAGS="-DGGML_VULKAN=ON" ;;
    cuda)   FLAGS="-DGGML_CUDA=ON" ;;
    cpu)    FLAGS="-DGGML_VULKAN=OFF -DGGML_CUDA=OFF" ;;
    *) echo "Use auto, vulkan, cuda or cpu"; exit 1 ;;
esac
echo "Whisper will run on: $GPU"
[ -f whisper.cpp/CMakeLists.txt ] || git clone --depth 1 --branch v1.9.4 https://github.com/ggml-org/whisper.cpp.git whisper.cpp
cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF \
      -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF $FLAGS
cmake --build whisper.cpp/build --target whisper-server -j
mkdir -p bin models
cp whisper.cpp/build/bin/whisper-server bin/
GGML="$(python3 scripts/stt.py --ggml)"
[ -f "models/$GGML" ] || curl -L -f -o "models/$GGML" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$GGML"
echo "Built bin/whisper-server ($GPU). Jenny uses it with WhisperEngine auto (no GPU PyTorch) or whispercpp."
