# Builds whisper.cpp's whisper-server into bin\ (see build_whisper.bat): auto, vulkan, cuda or cpu
param([string]$Gpu = "auto")
& "$PSScriptRoot\build_whisper.bat" $Gpu
exit $LASTEXITCODE
