@echo off
REM ============================================================
REM  Builds whisper.cpp's whisper-server into bin\ and downloads Jenny's Whisper model into models\.
REM  Whisper on the GPU for NVIDIA and AMD (WhisperEngine in config.json):
REM    build_whisper.bat           auto: Vulkan when the Vulkan SDK is installed, else the processor
REM    build_whisper.bat vulkan    any GPU: NVIDIA, AMD, Intel (needs the Vulkan SDK)
REM    build_whisper.bat cuda      NVIDIA only (needs the CUDA Toolkit)
REM    build_whisper.bat cpu
REM  Needs Git, CMake and Visual Studio (C++). Vulkan SDK:
REM    winget install --id KhronosGroup.VulkanSDK --interactive   (then open a NEW terminal)
REM ============================================================
cd /d "%~dp0"
set "GPU=%~1"
if "%GPU%"=="" set "GPU=auto"
if /i "%GPU%"=="auto" (
    if defined VULKAN_SDK (set "GPU=vulkan") else (set "GPU=cpu")
)
set "FLAGS=-DGGML_VULKAN=OFF -DGGML_CUDA=OFF"
if /i "%GPU%"=="vulkan" set "FLAGS=-DGGML_VULKAN=ON"
if /i "%GPU%"=="cuda" set "FLAGS=-DGGML_CUDA=ON"
echo Whisper will run on: %GPU%

where git   >nul 2>&1 || (echo Git is missing. & exit /b 1)
where cmake >nul 2>&1 || (echo CMake is missing. & exit /b 1)
if not exist whisper.cpp\CMakeLists.txt (
    git clone --depth 1 --branch v1.9.4 https://github.com/ggml-org/whisper.cpp.git whisper.cpp || goto :fail
)
cmake -S whisper.cpp -B whisper.cpp\build -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON -DWHISPER_BUILD_SERVER=ON -DWHISPER_SDL2=OFF %FLAGS% || goto :fail
cmake --build whisper.cpp\build --config Release --target whisper-server -j || goto :fail
if not exist bin mkdir bin
copy /y whisper.cpp\build\bin\Release\whisper-server.exe bin\ >nul || goto :fail

REM the model config.json picks (WhisperModel)
for /f "delims=" %%G in ('python scripts\stt.py --ggml') do set "GGML=%%G"
if not exist models mkdir models
if not exist "models\%GGML%" (
    echo Downloading %GGML% ...
    curl -L -f -o "models\%GGML%" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/%GGML%" || goto :fail
)
echo.
echo Built bin\whisper-server.exe (%GPU%). Jenny uses it with WhisperEngine auto (no CUDA PyTorch) or whispercpp.
exit /b 0

:fail
echo.
echo Build failed - see the messages above.
exit /b 1
