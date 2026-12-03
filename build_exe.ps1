# Builds bin\jenny.exe (see build_exe.bat): auto, vulkan, cuda or cpu
param([string]$Gpu = "auto")
& "$PSScriptRoot\build_exe.bat" $Gpu
exit $LASTEXITCODE
