# Windows build of BF42AI.dll - the same steps and flags as build.sh (clang 18 + lld-link + llvm-dlltool). See ARCHITECTURE.md section 5.
# 2026-11-22: LLVM 18.1.3 installed with winget (C:\Program Files\LLVM) - the version of the chat sandbox builds (REFERENCE.md). A rebuild of the
# unchanged v105d source equals the installed DLL except the 4-byte PE time stamp [V] (18.1.8 gave the same bytes as 18.1.3 here).
# usage (from the BF42AI folder):  powershell -ExecutionPolicy Bypass -File .\build.ps1 [-Out <dll path>] [-Dev]
# v105q (2026-12-05): the default is the RELEASE build (no debug keys F4-F11, no hardware watch, no calibration key reads - bf42ai.c v105q note).
# -Dev defines BF42AI_DEV and builds the developer tools; its map goes to BF42AI_dev.map so BF42AI.map stays the release map (bf42audit W4).
param([string]$Out = "BF42AI.dll", [string]$Llvm = "C:\Program Files\LLVM\bin", [switch]$Dev)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
foreach ($t in "clang.exe", "lld-link.exe", "llvm-dlltool.exe") { if (-not (Test-Path (Join-Path $Llvm $t))) { throw "missing $t in $Llvm" } }
Write-Host ("using " + (& (Join-Path $Llvm "clang.exe") --version | Select-Object -First 1))
function Invoke-Tool([string]$exe, [string[]]$argv) { & (Join-Path $Llvm $exe) @argv; if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE)" } }
Invoke-Tool "llvm-dlltool.exe" @("-m", "i386", "-k", "-d", "kernel32.def", "-l", "kernel32.lib")
Invoke-Tool "llvm-dlltool.exe" @("-m", "i386", "-k", "-d", "user32.def", "-l", "user32.lib")
# -target-feature -nopl: single-byte NOP padding as the chat-sandbox (Linux) builds have [V 2026-11-22: without it the Windows build differs from the
# installed v105d DLL only in 1530 alignment-padding runs (0f 1f .. vs 90 90 ..), with it the two are identical except the PE time stamp]
$F = @("--target=i686-pc-windows-msvc", "-O2", "-msse2", "-fno-math-errno", "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-mno-stack-arg-probe",
       "-Wall", "-Wno-unused-variable", "-Wno-unused-function", "-Xclang", "-target-feature", "-Xclang", "-nopl")
$Map = "BF42AI.map"
if ($Dev) { $F += "-DBF42AI_DEV"; $Map = "BF42AI_dev.map" }
Invoke-Tool "clang.exe" ($F + @("-c", "bf42ai.c", "-o", "bf42ai.obj"))
Invoke-Tool "llvm-dlltool.exe" @("-m", "i386", "-k", "-d", "ws2_32.def", "-l", "ws2_32.lib")
Invoke-Tool "lld-link.exe" @("/dll", "/nodefaultlib", "/entry:_DllMainCRTStartup", "/machine:x86", "/safeseh:no", "/map:$Map", "/out:$Out", "bf42ai.obj", "kernel32.lib", "user32.lib", "ws2_32.lib")
Write-Host ("built " + $(if ($Dev) { "DEV" } else { "RELEASE" }) + " " + (Resolve-Path $Out) + " (" + (Get-Item $Out).Length + " bytes, map " + $Map + ")")
