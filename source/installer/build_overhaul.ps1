# Windows build of Burds_BF42AI_Overhaul.exe + the dinput8.dll loader inside it - the same steps and flags as build_overhaul.sh (2026-12-12).
# Needs LLVM (clang, lld-link, llvm-dlltool, llvm-rc) as ..\build.ps1. The exe check list is ..\exesig.h: run gen_exesig.py first when the DLL or
# the brain uses new exe addresses. Nothing is written outside this folder except the finished exe.
# usage (from anywhere):  powershell -ExecutionPolicy Bypass -File .\build_overhaul.ps1 [-Out <exe path>]
param([string]$Out = "..\Burds_BF42AI_Overhaul.exe", [string]$Llvm = "C:\Program Files\LLVM\bin")
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
foreach ($t in "clang.exe", "lld-link.exe", "llvm-dlltool.exe", "llvm-rc.exe") { if (-not (Test-Path (Join-Path $Llvm $t))) { throw "missing $t in $Llvm" } }
function Invoke-Tool([string]$exe, [string[]]$argv) { & (Join-Path $Llvm $exe) @argv; if ($LASTEXITCODE -ne 0) { throw "$exe failed ($LASTEXITCODE)" } }
foreach ($d in "kernel32", "user32", "gdi32", "comdlg32", "shell32") { Invoke-Tool "llvm-dlltool.exe" @("-m", "i386", "-k", "-d", "$d.def", "-l", "$d.lib") }
$F = @("--target=i686-pc-windows-msvc", "-O2", "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-mno-stack-arg-probe", "-Wall")
Invoke-Tool "clang.exe" ($F + @("-c", "dinput8.c", "-o", "dinput8.obj"))
Invoke-Tool "lld-link.exe" @("/dll", "/nodefaultlib", "/entry:_DllMainCRTStartup", "/machine:x86", "/safeseh:no", "/export:DirectInput8Create=_DirectInput8Create@20",
                             "/out:dinput8.dll", "dinput8.obj", "kernel32.lib")
Invoke-Tool "llvm-rc.exe" @("-no-preprocess", "/fo", "overhaul.res", "overhaul.rc")
Invoke-Tool "clang.exe" ($F + @("-c", "overhaul.c", "-o", "overhaul.obj"))
# the manifest is a file here (lld-link's /manifestuac and /manifestdependency values hold quotes that Windows PowerShell does not pass on intact)
$man = @'
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="requireAdministrator" uiAccess="false"/>
  </requestedPrivileges></security></trustInfo>
  <dependency><dependentAssembly>
    <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
  </dependentAssembly></dependency>
</assembly>
'@
[IO.File]::WriteAllText((Join-Path $PSScriptRoot "overhaul.manifest"), $man)
[IO.File]::WriteAllText((Join-Path $PSScriptRoot "manifest.rc"), "1 24 `"overhaul.manifest`"`n")
Invoke-Tool "llvm-rc.exe" @("-no-preprocess", "/fo", "manifest.res", "manifest.rc")
Invoke-Tool "lld-link.exe" @("/nodefaultlib", "/entry:start", "/subsystem:windows,5.01", "/machine:x86", "/safeseh:no", "/manifest:no", "/out:$Out",
                             "overhaul.obj", "overhaul.res", "manifest.res", "kernel32.lib", "user32.lib", "gdi32.lib", "comdlg32.lib", "shell32.lib")
Remove-Item *.obj, *.lib, *.exp, *.res, dinput8.dll, overhaul.manifest, manifest.rc -ErrorAction SilentlyContinue -Confirm:$false
Write-Host ("built " + (Resolve-Path $Out) + " (" + (Get-Item $Out).Length + " bytes)")
