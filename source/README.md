# Source of BF42AI.dll, croute_c.dll and Burds_BF42AI_Overhaul.exe

This is the source of the compiled files in the releases. `BF42AI.dll` and `Burds_BF42AI_Overhaul.exe` are the same in 0.2, 0.2.1, 0.2.2 and 0.2.3. `croute_c.dll` is new in 0.2.3.

| File | What it is |
|---|---|
| `bf42ai.c`, `exesig.h` | `BF42AI.dll` |
| `build.ps1` | Builds `BF42AI.dll` |
| `croute.c`, `build_croute.ps1` | `brainlib\croute_c.dll`, the vehicle route search, and its build script. Written by a BattleGroup42 player, adapted for the mod |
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

Run the commands from this folder. The finished files are written here.

```
powershell -ExecutionPolicy Bypass -File .\build.ps1
powershell -ExecutionPolicy Bypass -File .\build_croute.ps1
powershell -ExecutionPolicy Bypass -File .\installer\build_overhaul.ps1
```

To use your own builds, close the game and copy `BF42AI.dll` and `Burds_BF42AI_Overhaul.exe` over the ones in your `Battlefield 1942\BF42AI` folder, and `croute_c.dll` over the one in its `brainlib` folder.

## Comparing with the releases

- `croute_c.dll`: identical to the file in 0.2.3 when built with LLVM 18.1.3.
- `BF42AI.dll`: the same as the released file, except for the build timestamp in the file header.
- `Burds_BF42AI_Overhaul.exe`: not byte-identical. The released one was built with a slightly newer list of game-file checks
  (165, against the 163 in `exesig.h`).

## Licence

The files in this folder are under the MIT licence, see `LICENSE.txt`.
