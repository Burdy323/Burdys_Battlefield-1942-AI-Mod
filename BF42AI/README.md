# BF42AI: Burd's bot AI overhaul for Battlefield 1942

BF42AI replaces the bots' AI in single player. It does not change the game's files: a small loader starts the
new AI with the game, and one click turns it off again.

## What the bots do

- **Work as a team.** Each side has a commander that sends squads to attack, defend and flank. Squads advance in
  bounds from cover to cover and call for reinforcements, tanks, planes and artillery by radio.
- **Fight like soldiers.** They use cover, crouch, go prone, strafe, throw grenades and flank guns. How careful
  they are depends on how deadly the weapons of the mod are.
- **Pick useful kits.** Medics heal, engineers repair, lay and clear mines, and anti-tank men turn up when there is armour.
- **Use the whole map.** They walk through buildings, up stairs and ladders, and around ship decks.
- **Drive, sail and fly.** Tanks, jeeps, APCs, landing craft, warships, planes and helicopters, plus fixed guns and
  flak. Land vehicles prefer roads, and planes taxi around obstacles to take off.
- **Learn.** They remember, per map, where they got stuck, which attacks worked and how human players moved.

It works with the base game and with mods. It has been played with:

- Battlefield 1942, The Road to Rome and Secret Weapons of WWII
- Forgotten Hope (FH)
- Eve of Destruction (EoD)
- Battlefield 1918

Other mods and custom maps are prepared automatically the first time you load them, but have had less testing or none.

## What you need

- Windows, 64-bit
- Battlefield 1942 with the **1.61 community master-patch** `BF1942.exe`. Tweaked copies of it, such as ones patched
  for higher resolutions, are fine as long as the code the AI uses is unchanged. The setup tool checks this for you.
- **Python 3.14, 64-bit**, from [python.org](https://www.python.org/downloads/). The number libraries in the `pylib`
  folder are built for exactly this version.
- Free disk space: about 150 MB for each map you play, on top of the mod itself

## Install

1. Install Python 3.14 (64-bit).
2. Copy the `BF42AI` folder into your game folder, next to `BF1942.exe`.
3. Close the game, then run `BF42AI\Burds_BF42AI_Overhaul.exe`. It asks for administrator rights because the game is
   usually under Program Files.
4. Check that it shows the right `BF1942.exe` and that "Game build" says supported or compatible.
5. Click **Enable**.

Start the game as usual and play a single-player round. The AI starts by itself when the round begins.

If another mod already uses a `dinput8.dll`, Enable renames it to `dinput8_original.dll` and keeps it working.

## The first round on a new map

The AI needs its own map of each level and builds it the first time you play there. The chat shows
`AI brain: building map data for ...`.

- **Walking and driving data** comes first. It usually takes a minute or two, then the new AI takes over in the same
  round. Until then the game's own AI plays. On objective maps the bots wait instead.
- **Building interiors, cover spots and the rest** are built in the background afterwards. This often takes 10 to 60
  minutes, and a few very large maps have taken hours. You can keep playing or close the game meanwhile.

You can follow the progress in `BF42AI\Maps\<map>\build.log`. If the map or its archives change later, the data is
rebuilt automatically.

## Giving orders

Use the normal radio menus. Bots on your team usually answer "Roger" if they can do it and "Negative" if they can't.

| Radio message | What happens |
|---|---|
| Follow me / Stick together | Up to 8 men near you follow you for 3 minutes |
| Hold position | The men following you stay where they are for 2 minutes |
| Go | They go back to their own jobs, and halted men near you move on |
| Take cover | Men near you take cover from the nearest known enemy |
| Request reinforcements | The nearest free squad comes to you |
| Request pickup | A jeep or APC with a free seat drives to you. In Eve of Destruction a helicopter may land for you. |
| Request air or artillery support | Planes or artillery attack the known enemies near you |
| Request APC or anti-tank support | The nearest friendly tank comes to you |
| Need repairs | The nearest free engineer comes to repair the vehicle you are in |
| Medic | The nearest free medic comes and heals you, if you are on foot |
| Get in | Men near you get into your vehicle. If you are on foot, they get into an empty one near you and leave you the driver's seat. |
| Bail out / Abandon ship | The bots get out of your vehicle |

In a landing craft driven by a bot, press **1** (or F1) to take the wheel. The bot moves to a free seat.

## Settings

All settings are in `BF42AI\switches.txt`, one per line: `name = value   # what it does`. Open it in Notepad, change the
value and save. Most changes count from the next map or round; the `autobrain` lines count from the next game start.

These are the ones most players may want to change:

| Setting | Default | Meaning |
|---|---|---|
| `brainteam` | `both` | Which side uses the new AI: `both`, `allies`, `axis` or `none`. The other side uses the game's own AI. |
| `cmdchat` | `1` | Show your team's squad orders in the chat |
| `radio` | `1` | Bots use the radio and react to yours |
| `kitsel` | `1` | Bots choose their kit by the situation |
| `grenades` | `1` | Bots throw grenades |
| `seatswap` | `1` | Press 1 to take over a landing craft |
| `inf_air` | `0` | Soldiers on foot react to enemy planes |
| `humanstrat` | `1` | Commanders learn from how you play |
| `anonplayers` | `1` | Store players as P1, P2, ... and never by name |

The many other switches are mainly for testing. `1` is on and `0` is off.

## If something goes wrong

| Problem | What to check |
|---|---|
| The bots play as before | Open `BF42AI\brain_status.txt`. It says what the AI is doing, or why it is not running. |
| `brain_status.txt` is old or missing | Open `BF42AI\BF42AI.log` and search for `AUTOBRAIN`. If there are only `failed` lines and no `started`, Python was not found: install Python 3.14. If you have several Python versions, put the full path of the 3.14 `python.exe` after `autobrain_python =` in `switches.txt`. |
| There is no `BF42AI.log` | The mod is not enabled. Run the setup tool and click Enable. |
| `BF42AI.log` says `EXECHECK FAILED` | This `BF1942.exe` is a different version. The game runs normally, without the new AI. |
| A map never gets the new AI | Look at the end of `BF42AI\Maps\<map>\build.log` |
| Bots get stuck somewhere | The AI tries to solve this itself over several rounds. `BF42AI\Maps\<map>\audit_report.txt` lists the spots. |

When you report a problem, send `BF42AI.log` and `bf42brain.log` from the `BF42AI` folder, the map and mod, and roughly
when it happened. Copy them before you start the game again, because both files are overwritten.

## Turning it off

Close the game, run `Burds_BF42AI_Overhaul.exe` and click **Disable**. The game then runs without the mod, and another
mod's `dinput8.dll` is put back. To remove BF42AI completely, delete the `BF42AI` folder afterwards. This also
deletes everything the bots have learned.

## Good to know

- **Turn it off before you play on internet servers.** The mod changes the running game in memory, which server
  operators or anti-cheat tools may treat as cheating.
- The dedicated server program is not supported.
- Windows or your antivirus may warn about the setup tool, because it loads a DLL into another program. Only use a copy
  from a source you trust.
- Everything runs on your own PC. The internet is needed only if the libraries in `pylib` are missing or do not match
  your Python; they are then downloaded once with pip.

## Third-party software

`pylib` contains [NumPy](https://numpy.org) and [SciPy](https://scipy.org). Their licences are in the `dist-info` folders
there. Battlefield 1942 is a trademark of Electronic Arts. BF42AI is a fan project and is not connected with or
endorsed by EA.
