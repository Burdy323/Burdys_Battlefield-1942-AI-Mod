# Builds brainlib\croute_c.dll (64 bit, for the brain's Python) from croute.c - s8t513. No libraries are linked.
# usage (from the BF42AI folder):  powershell -ExecutionPolicy Bypass -File .\build_croute.ps1 [-Out <dll path>]
# -ffp-contract=off: no fused multiply-add - every sum must be rounded as Python rounds it. /noimplib /Brepro: the same source gives the same file.
param([string]$Out = "", [string]$Llvm = "C:\Program Files\LLVM\bin")
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
if (-not $Out) { $Out = if (Test-Path brainlib) { "brainlib\croute_c.dll" } else { "croute_c.dll" } }   # beside the source in the public repo
& (Join-Path $Llvm "clang.exe") --target=x86_64-pc-windows-msvc -O2 -ffp-contract=off -fno-builtin -fno-stack-protector -mno-stack-arg-probe -Wall -Wno-unused-parameter -c croute.c -o croute.obj
if ($LASTEXITCODE -ne 0) { throw "clang failed ($LASTEXITCODE)" }
& (Join-Path $Llvm "lld-link.exe") /dll /nodefaultlib /entry:DllMain /machine:x64 /noimplib /Brepro "/out:$Out" croute.obj
if ($LASTEXITCODE -ne 0) { throw "lld-link failed ($LASTEXITCODE)" }
Remove-Item croute.obj -Confirm:$false
Write-Host ("built " + (Resolve-Path $Out) + " (" + (Get-Item $Out).Length + " bytes)")
