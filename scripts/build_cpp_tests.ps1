# Build and run the nvlcore C++ unit tests with CTest (Windows, MSVC via the CMake bundled with
# Visual Studio Build Tools). On Linux/macOS run the same three cmake/ctest commands as CI.
$ErrorActionPreference = "Stop"
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
$env:PATH = (Join-Path $vs "Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin") + ";$env:PATH"
$root = Split-Path $PSScriptRoot -Parent
cmake -S "$root" -B "$root\build\cpp-tests" -DNVLCORE_BUILD_TESTS=ON
cmake --build "$root\build\cpp-tests" --config Release
ctest --test-dir "$root\build\cpp-tests" -C Release --output-on-failure
