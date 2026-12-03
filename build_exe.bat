@echo off
REM ============================================================
REM  Builds Jenny as one program:  bin\jenny.exe  (the C++ twin of main.py)
REM    build_exe.bat           auto: Whisper on Vulkan (NVIDIA and AMD) when the Vulkan SDK is installed, else CPU
REM    build_exe.bat vulkan    any GPU: NVIDIA, AMD, Intel (needs the Vulkan SDK)
REM    build_exe.bat cuda      NVIDIA only (needs the CUDA Toolkit)
REM    build_exe.bat cpu
REM  Needs Git, CMake and Visual Studio (C++). First build: several minutes (it fetches whisper.cpp).
REM  Also gets the Whisper model (models\) if it's missing. Piper: pip install piper-tts, or PiperPath in config.json.
REM ============================================================
cd /d "%~dp0"
set "GPU=%~1"
if "%GPU%"=="" set "GPU=auto"
where git   >nul 2>&1 || (echo Git is missing. & exit /b 1)
where cmake >nul 2>&1 || (echo CMake is missing. & exit /b 1)
cmake -S cpp -B cpp\build -DJENNY_GPU=%GPU% || goto :fail
cmake --build cpp\build --config Release --target jenny -j || goto :fail
if not exist bin mkdir bin
copy /y cpp\build\Release\jenny.exe bin\ >nul 2>&1 || copy /y cpp\build\jenny.exe bin\ >nul || goto :fail

for /f "delims=" %%G in ('python scripts\stt.py --ggml') do set "GGML=%%G"
if not exist models mkdir models
if not exist "models\%GGML%" (
    echo Downloading %GGML% ...
    curl -L -f -o "models\%GGML%" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/%GGML%" || goto :fail
)
echo.
echo Built bin\jenny.exe.   bin\jenny.exe --selftest   checks Whisper, Ollama, Piper and the voice.
exit /b 0

:fail
echo.
echo Build failed - see the messages above.
exit /b 1
