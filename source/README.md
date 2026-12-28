# Source of BF42AI.dll and Burds_BF42AI_Overhaul.exe

This is the source of the two compiled files in releases 0.2, 0.2.1 and 0.2.2 (they are the same in all three).

| File | What it is |
|---|---|
| `bf42ai.c`, `exesig.h` | `BF42AI.dll` |
| `build.ps1` | Builds `BF42AI.dll` |
| `installer\overhaul.c`, `installer\overhaul.rc` | The setup tool, `Burds_BF42AI_Overhaul.exe` |
| `installer\dinput8.c` | The small `dinput8.dll` loader, embedded in the setup tool |
| `installer\build_overhaul.ps1` | Builds the loader and the setup tool |
| `*.def` | Lists of the Windows functions used |

## What you need

Windows and LLVM 18.1.3. Visual Studio and the Windows SDK are not needed.

```
winget install LLVM.LLVM --version 18.1.3
```

The scripts expect LLVM in `C:\Program Files\LLVM\bin`. If yours is somewhere else, add `-Llvm "<path to bin>"`.

## Building

Run both commands from this folder. The finished files are written here.

```
powershell -ExecutionPolicy Bypass -File .\build.ps1
powershell -ExecutionPolicy Bypass -File .\installer\build_overhaul.ps1
```

To use your own builds, close the game and copy both files over the ones in your `Battlefield 1942\BF42AI` folder.

## Comparing with releases 0.2, 0.2.1 and 0.2.2

- `BF42AI.dll`: the same as the released file, except for the build timestamp in the file header.
- `Burds_BF42AI_Overhaul.exe`: not byte-identical. The released one was built with a slightly newer list of game-file checks
  (165, against the 163 in `exesig.h`).

## Licence

The files in this folder are under the MIT licence, see `LICENSE.txt`.
