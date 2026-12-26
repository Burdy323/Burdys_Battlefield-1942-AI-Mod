# Burdy's Battlefield 1942 AI Mod
A complete overhaul of AI on DICE's Refractor Engine.

**WHAT THIS MOD IS**

Unlike a traditional Battlefield 1942 mod which relies on modifying the games code to achieve a desired effect, this mod takes a completely different route. What I have done here, is built a project which takes a DLL, injects it into your BF1942.exe, and then loops that into a python script that runs alongside your BF1942.exe which in turn runs the in-game AI. Think of the DLL as taking over the bot's nervous system, whilst the python script runs the brain. As a result, you now have complete control of the AI and I have been able to build a new AI for BF1942 from the ground up.

**DISCLAIMER**

Claude was used heavily in development. Simply put - a project of this magnitude would not be possible without Claude, as a lot of it hinged on decompiling the BF1942 source code to allow the new AI brain access to the game in order to run the new AI system. The mod is in early development as well, so expect bugs. The mod is compatible with any BF1942 mod, but was tested the most extensively on the base game - so expect the base game to be the most bug-free experience. Tested mods include: BF1918, Forgotten Hope 0.7, and Eve of Destruction.

**VIDEOS**

Videos of the project can be found on my YouTube channel (https://www.youtube.com/@CatnipClipart)

**FEATURES**

- Bots now work as a team. Each side has a commander that sends squads to attack, defend and flank. Squads advance in bounds from cover to cover and call for reinforcements, tanks, planes and artillery by radio.
- Bots fight like soldiers. They use cover, strafe, jump, throw grenades and flank positions. How careful they are depends on how deadly the weapons of the mod are.
- Bots pick useful kits based on the maps situation. Medics heal, engineers repair, lay and clear mines, and anti-tank men turn up when there is armor.
- Bots use the whole map. They walk through buildings, up stairs and ladders, and around ship decks.
- Bots utilize all vehicles. Tanks, jeeps, APCs, submarines, warships, planes and helicopters (that they now can land), plus fixed guns and flak. Land vehicles prefer roads, and planes taxi around obstacles to take off.
- Bots learn. They remember, per map, where they got stuck, which attacks worked and how human players moved. They then use data to re-iterate upon themselves - meaning that the more rounds you play, the better the bots behave.
- This mod has been designed to work with any mod you throw at it. Thus far, BF1918, Eve of Destruction, and Forgotten Hope have been tested in limited degrees.

Honestly, there are too many features to list. If a player does something in multiplayer that was once impossible for the bots, such as picking up kits, deploying their chutes low to the ground, jumping, landing helicopters, blowing up objects on the map, taking cover, the bots now do it.

**WHAT YOU NEED**

- Windows, 64-bit
- Battlefield 1942 with the 1.61 community master-patch BF1942.exe. Tweaked copies of it, such as ones patched for higher resolutions, are fine as long as the code the AI uses is unchanged. The setup tool checks this for you.
- Nothing else to install: the mod brings its own Python. A Python you installed yourself is not needed and is not changed.
- Free disk space: about 40 MB for each map you play (up to 150 MB for the largest), on top of the mod itself

**INSTALL**

- Copy the BF42AI folder into your game folder, next to BF1942.exe.
- Close the game, then run BF42AI\Burds_BF42AI_Overhaul.exe. It asks for administrator rights because the game is usually under Program Files.
- Check that it shows the right BF1942.exe and that "Game build" says supported or compatible.
- Click Enable.
- **OPTIONAL** There are 3 .RFA files in the folder "OPTIONAL LEVELS" - Guadalcanal, Midway, and Omaha Charlie Sector. These RFA files add submarines to Guadalcanal + Midway, and make FH 0.7's Charlie Sector map COOP compatible. If you want to use these map files, simply drag them from the OPTIONAL LEVELS folder and place them in your respective \Battlefield 1942\Mods\bf1942\Archives\bf1942\levels, \Battlefield 1942\Mods\FH\Archives\bf1942\levels folders. 

Start the game as usual and play a single-player round. The AI starts by itself when the round begins.

If another mod already uses a dinput8.dll, Enable renames it to dinput8_original.dll and keeps it working.

**UPDATING FROM AN OLDER VERSION**

Close the game and copy the new BF42AI folder over the old one. This replaces switches.txt, so note any settings you changed first. The first round on each map then builds its map data again.

**DEDICATED SERVERS**

Windows servers (EA's version 1.61) can run the bots too. Players who join need nothing.

- Copy the BF42AI folder into the server's game folder, next to BF1942_w32ded.exe. The setup tool is not needed on a server.
- Download BF42AI_server_files_....zip and copy its _server_ folder into the BF42AI folder.
- Double-click BF42AI\server\Start_Server.bat. The README.txt in that folder has the rest.

Server support is new and has had little testing with real players. There are no Linux server files.

**THE FIRST ROUND ON A NEW MAP**

**I strongly suggest setting the game start delay to 30-40s (COOP) so the AI brain has time to load before a match begins. I also suggest resetting the round after the brain loads for the first time on a newly generated map.**

The AI needs its own map of each level and builds it the first time you play there. The chat shows _"AI brain: building map data for ...."_

- Walking and driving data comes first. It usually takes a minute or two, then the new AI takes over in the same round. Until then the game's own AI plays. On objective maps the bots wait instead.
- Building interiors, cover spots and the rest are built in the background afterwards. This usually takes 1 to 5 minutes, longer on very large maps or a PC with few processor cores. You can keep playing or close the game meanwhile.

The first start with a new mod takes longer, because the AI reads the mod's levels, vehicles and weapons once. The game's own AI plays while you wait.

You can follow the progress in _BF42AI\Maps\<map>\build.log_. If the map or its archives change later, the data is rebuilt automatically.

**GIVING ORDERS**

Use the normal radio menus. Bots on your team usually answer "Roger" if they can do it and "Negative" if they can't.

- _Follow me / Stick together_ - Up to 8 men near you follow you for 3 minutes
- _Hold position_ - The men following you stay where they are for 2 minutes
- _Go_ - They go back to their own jobs, and halted men near you move on. If you sit in a waiting helicopter, it takes off.
- _Take cover_ - Men near you take cover from the nearest known enemy
- _Request reinforcements_ - The nearest free squad comes to you
- _Request pickup_ - A transport helicopter lands near you if your team has one. Otherwise a jeep or APC with a free seat drives to you.
- _Request helicopter support_ (Eve of Destruction) - The nearest friendly gunship comes and attacks the known enemies near you
- _Request air or artillery support_ - Planes or artillery attack the known enemies near you
- _Request APC or anti-tank support_ - The nearest friendly tank comes to you
- _Need repairs_ - The nearest free engineer comes to repair the vehicle you are in
- _Medic_ - The nearest free medic comes and heals you, if you are on foot
- _Get in_ - Men near you get into your vehicle. If you are on foot, they get into an empty one near you and leave you the driver's seat.
- _Bail out / Abandon ship_ - The bots get out of your vehicle

In a landing craft driven by a bot, press 1 to take the wheel. The bot moves to a free seat.

**SETTINGS**

All settings are in _BF42AI\switches.txt_, one per line: _name = value   # what it does_. Open it in Notepad, change the value and save. Most changes count from the next map or round; the _autobrain_ lines count from the next game start.

These are the ones most players may want to change:

- _brainteam_	both	Which side uses the new AI: both, allies, axis or none. The other side uses the game's own AI.
- _cmdchat_	1	Show your team's squad orders in the chat
- _radio_	1	Bots use the radio and react to yours
- _kitsel_	1	Bots choose their kit by the situation
- _grenades_	1	Bots throw grenades
- _seatswap_	1	Press 1 to take over a landing craft
- _inf_air_	0	Soldiers on foot react to enemy planes
- _humanstrat_	1	Commanders learn from how you play
- _anonplayers_	1	Store players as P1, P2, ... and never by name

The many other switches are mainly for testing. 1 is on and 0 is off.

**TROUBLESHOOTING**

- _The bots play as before_	- Open BF42AI\brain_status.txt. It says what the AI is doing, or why it is not running.
-  _brain_status.txt is old or missing_ -	Open BF42AI\BF42AI.log and search for AUTOBRAIN. If there are only failed lines and no started, check that BF42AI\python\python.exe is there. If it is not, copy the BF42AI folder from the download again. If autobrain_python = in switches.txt names a python.exe that no longer exists, empty the value after the =.
- _There is no BF42AI.log_ - The mod is not enabled. Run the setup tool and click Enable.
- _BF42AI.log says EXECHECK FAILED_	- This BF1942.exe is a different version. The game runs normally, without the new AI.
- _A map never gets the new AI_	- Look at the end of BF42AI\Maps\<map>\build.log
- _Bots get stuck somewhere_ -	The AI tries to solve this itself over several rounds. BF42AI\Maps\<map>\audit_report.txt lists the spots.

When you report a problem, send BF42AI.log and bf42brain.log from the BF42AI folder, the map and mod, and roughly when it happened. Copy them before you start the game again, because both files are overwritten.

**DISABLING THE MOD**

Close the game, run Burds_BF42AI_Overhaul.exe and click Disable. The game then runs without the mod, and another mod's dinput8.dll is put back. To remove BF42AI completely, delete the BF42AI folder afterwards. This also deletes everything the bots have learned.

**GOOD TO KNOW**

- Turn the mod off before you play on internet servers. It changes the running game in memory, which server operators or anti-cheat tools may treat as cheating.
- Hosting a match for friends: only the host needs BF42AI. Choose Co-op, because the base game has no bots in multiplayer Conquest. The bots see and fight everyone who joins. Friends should turn BF42AI off before they join.
- Windows or your antivirus may warn about the setup tool, because it loads a DLL into another program. Only use a copy from a source you trust.
- Everything runs on your own PC. The AI needs no internet connection.

**FOR DEVELOPERS**

The mod has two parts. _BF42AI.dll_ (C) hooks the game and passes on what happens in it. The "brain" (_bf42brain.py_ and brainlib\) is a separate Python program that decides what every bot does. They talk over UDP on this PC only. As this mod was built with Claude, I have given the mod repository enough tools that Claude can utilize so anybody running Claude can troubleshoot any problems that may arise. For example, if you notice that bots aren't using a certain vehicle right in Forgotten Hope, you can tell Claude to analyze the round you just played containing said vehicle, and tell Claude to fix said behaviors using the tools I have provided within the mod's repository. This will allow modders to take my mod and expand upon it in order to maximize compatibility across many other mods that I simply have not yet gotten to due to time constraints (i.e Interstate 82). Also, the mod is capable of reading replays from bfstats.io if you want the bots to learn from human players in a quicker manner. To do this, simply download a replay, drop it into the BF42AI folder, and ask Claude to analyze it.

- _bf42brain.py, brainlib_ -	The brain and its modules
- _switches.txt_ -	Every setting, with a note on what it does
- _tools_ -	Map and mod data builders, log and replay analysis
- _Maps_ -	Built map data and what the bots learned there (made on your PC when you play a map)

**THIRD-PARTY SOFTWARE**

The python folder contains Python (Python Software Foundation License, python\LICENSE.txt). pylib contains NumPy and SciPy. Their licenses are in the dist-info folders there. Battlefield 1942 is a trademark of Electronic Arts. BF42AI is a fan project and is not connected with or endorsed by EA.
