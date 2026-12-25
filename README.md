**English** | [日本語](README.ja.md)

# LLM Werewolf (10 players)

A script that automatically plays one full game of Werewolf (Mafia) with 10 players, mixing local LLMs and cloud LLMs. The game master (this script) manages all state, and each player sees only "the public log plus information known only to them" when speaking and acting. You can watch the game live in a browser spectator screen.

- `werewolf10.py`: the main script that plays one game
- `live_state.py`: the component that writes `live/state.json` for the spectator screen (used by `werewolf10.py`)
- `live_server.py`, `live/live.html`: the spectator screen (a small HTTP server and a single HTML file)
- `characters/`: portraits of the 10 characters (AI-generated images; see "About the portraits" below)

## Overview

- There are **10** seats, with roles: 2 Werewolves, 1 Madman, 1 Seer, 1 Knight, 1 Hunter, 1 Medium, and 3 Villagers.
- Main rules
  - Attacks happen from the first night. The Knight can also guard from the first night, but cannot guard the same person two nights in a row.
  - For a Werewolf attack, the two Werewolves each propose a target independently (they cannot see each other's proposal). If they agree, that person is the target; if they differ, a seeded lottery chooses one of the two proposals.
  - The Hunter, whether killed by an attack or by execution, can take one living player down with them. The role of the player taken down is not revealed.
  - The Medium privately learns, that night, whether the person executed that day was a Werewolf.
  - The Madman appears as "human" to both the Seer's divination and the Medium's result.
  - The Village team wins when all Werewolves are eliminated; the Werewolf side wins when the number of Werewolves becomes equal to or greater than the number of other living players.
  - Players are asked to keep discussion statements within 100 characters, and the log keeps up to 220 characters. A game is cut off after 8 days at most.
  - If a response is empty, it is retried once. When a name cannot be read in a vote, attack, or similar action (including when the retry is still empty), a seeded lottery chooses from the legal options.
- Output: for each game, the script writes `werewolf10-log-<date and time>.md` and `.json` (the public log, the game master's record, and measurements for each call).

## Requirements

- **Python 3** (it runs on the standard library only; no additional packages are needed). Tested with Python 3.12. Older versions are untested (Python 3.7 or later is assumed).
- **An LLM server that exposes an OpenAI-compatible chat/completions API**, and a model that can be loaded into it. We use it with LM Studio's server feature. Whether MTP (speculative decoding) is used is a server-side setting; this script is not involved.
- Optional (only if you use those seats)
  - **Claude seat**: the Claude Code CLI (the `claude` command) and its login. It runs `claude -p --model haiku --output-format json` headlessly. Fees follow your Claude Code plan.
  - **Ember seat**: an OpenRouter API key.

If the `claude` command is not found, or `OPENROUTER_API_KEY` is not set, and you start a game with a casting that uses those seats, the script stops with an error before the game begins (it makes no calls at all).

### Default characters and their models

| Character | Personality (excerpt) | Default assignment (display name) |
|---|---|---|
| Ren | Confident, a natural leader who pulls the room along | haiku (Claude seat) |
| Akira | Calm and logical | Qwen3.6 35B |
| Misaki | Intuitive and cheerful | Gemma |
| Kenji | Quiet and cautious | Gemma31B |
| Yui | The mood maker who puts everyone at ease | Gemma |
| Haru | Honest and curious | Ember (OpenRouter) |
| Sora | Gentle and optimistic | haiku (Claude seat) |
| Riku | Athletic and straightforward | Qwen3.6 35B |
| Noa | Sarcastic | haiku (Claude seat) |
| Gorou | The one who sums things up | Gemma31B |

To run with the default casting as-is, you need everything: an LLM server (with three kinds of local models), the Claude CLI, and an OpenRouter API key. To try it with only an LLM server, use "development mode" below.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `WEREWOLF_API_URL` | `http://localhost:1234/v1/chat/completions` | The LLM server endpoint. **Change it to match LM Studio's port setting** (LM Studio's standard port is 1234; the author's environment uses 8080) |
| `WEREWOLF_MODEL_QWEN36` | `qwen3.6-35b-a3b` | Model ID for the seat displayed as "Qwen3.6 35B" |
| `WEREWOLF_MODEL_GEMMA` | `gemma-4-26b-a4b-it@q4_k_xl` | Model ID for the seat displayed as "Gemma" |
| `WEREWOLF_MODEL_GEMMA31B` | `gemma-4-31b-it-qat` | Model ID for the seat displayed as "Gemma31B" |
| `WEREWOLF_MODEL_27B` | `qwen3.8-27b-uncensored@q4_k_m` | Model ID for the seat displayed as "27B" (not used in the default casting) |
| `OPENROUTER_API_KEY` | (none) | The OpenRouter API key used for the Ember seat. Sent in the `Authorization: Bearer` header |
| `WEREWOLF_EMBER_MODEL` | `meta/muse-ember-1.1:free` | The OpenRouter model ID for the Ember seat |
| `WEREWOLF_CLAUDE_CMD` | `claude` | The CLI used for the Claude seat (a name on PATH, or a full path) |
| `WEREWOLF_LOG_DIR` | `.` (current folder) | Output folder for the md/json logs (created if it does not exist) |
| `LIVE` | `1` | Set to `0` to stop only the writing for the spectator screen (`live/state.json`) |

Match the model IDs to the names shown by your LLM server (for LM Studio, the IDs shown in the model list or at `/v1/models`). The defaults are examples from the author's environment and will almost certainly not match yours.

## How to run

1. Start your LLM server and load the models you will use.
2. Set the environment variables (examples for Windows PowerShell and for macOS/Linux shells).

   ```powershell
   $env:WEREWOLF_API_URL = "http://localhost:1234/v1/chat/completions"
   $env:WEREWOLF_MODEL_QWEN36 = "(your LLM server's model ID)"
   $env:OPENROUTER_API_KEY = "(your OpenRouter API key)"
   ```

   ```sh
   export WEREWOLF_API_URL=http://localhost:1234/v1/chat/completions
   export WEREWOLF_MODEL_QWEN36="(your LLM server's model ID)"
   export OPENROUTER_API_KEY="(your OpenRouter API key)"
   ```

3. Play one game (on Windows, use `python` instead of `python3` in some cases).

   ```
   python3 werewolf10.py [seed] [model for all seats] [--guest ember:Name] [--random-cast] [--peaceful-night1]
   ```

   - `seed`: the random seed (42 if omitted). Role assignment, speaking order, and lotteries are decided by this.
   - `model for all seats` (**development mode**): when given, all 10 seats are played by this single model. Use it to try the game with just one LLM server. `python3 werewolf10.py 42 (model ID)`
   - `--guest ember:Name`: replaces one seat with Ember (the name of one existing player).
   - `--random-cast`: keeps the characters (names and personalities) fixed, and shuffles only their assigned models by lottery using the seed (has no effect in development mode).
   - `--peaceful-night1`: makes the first night peaceful (no attack or guard; divination only).
   - `-h` / `--help`: shows usage.
4. When the game ends, the md and json logs are written to the output folder, and the md content is also printed to standard output.

Connections to the LLM server are made directly, without using the environment's proxy settings. Connections to OpenRouter follow the environment's proxy settings (such as `https_proxy`).

## How to swap characters and models

- **Assigned models**: the easiest way is to change the model IDs with the environment variables (`WEREWOLF_MODEL_*`). To change the per-seat assignment itself, edit `PLAYERS` in `werewolf10.py` (the second element of each row). `"haiku"` is a special value meaning the Claude seat, and `"ember"` means the Ember seat; any other value is sent to the LLM server as-is as a model ID.
- **Character names and personalities**: edit the first element (name) and third element (personality) of each row in `PLAYERS`. The personality text goes into the system prompt as-is. If you change a name, also update the portrait mapping `PORTRAITS` (name → image file name in `characters/`).
- **Token limits**: for each model, `BUDGETS` can set separate limits for discussion and action (both default to 4096). Models not in the table use 4096. For Claude seats, there is no way to pass a limit to the CLI, so this value is for recording only.
- **Display names**: the model names shown on the spectator screen and in the logs are decided by `short()`. When you add a new model ID, add its display name here too; otherwise, the first 24 characters of the part after the last `/` of the ID are displayed.

## How to use the spectator screen

1. In a separate terminal from the game, start the spectator server.

   ```
   python3 live_server.py              # http://127.0.0.1:8899/
   python3 live_server.py 9000         # change only the port
   python3 live_server.py --port 9000 --host 0.0.0.0   # to watch from other devices on the same network
   ```

   You can change the folders with `--root` (default: the location of this file), `--live-dir` (default: `<root>/live`), and `--characters` (default: `<root>/characters`).
2. Open the displayed URL in a browser. The screen reloads `state.json` about every 1.5 seconds and updates. You can start the game first or the spectator screen first. While there is no `state.json`, it shows "the game has not started yet".
3. How to read the screen
   - Left: the list of villagers (portrait, name, assigned model). Dead players turn gray and get a † next to their name. A player who is currently thinking glows with a gold frame, with a note like "X is thinking of what to say… (N seconds elapsed)". Hovering the mouse over a portrait shows the character's personality.
   - Right: the chronological log (speech bubbles, morning announcements, votes, executions).
   - **Spoiler display** (default OFF): when ON, it shows the roles, the night actions (attack, guard, and divination choices), and the winner.
   - **Auto-scroll** (default ON): when OFF, a "new statements have arrived ↓" button appears when new statements come in.
   - The state of these two toggles is saved in your browser.
4. If a game ends abnormally partway through, the screen shows "the game ended partway through".
5. If a portrait cannot be found, the first letter of the name is displayed instead.

### Warning: state.json contains spoilers in plain text

Even when the spoiler display is OFF, `live/state.json` contains **everyone's roles (`roles`) and night action choices (`night_actions`) as-is**. They are only hidden on screen. If you start the server with `--host 0.0.0.0`, anyone on the same network can open and read `http://<this PC>:<port>/state.json`. Please be careful when using it for streaming or for spectating a match.

## Deserted Island scenario (`--scenario island`)

A scenario set on a deserted island. A ship sinks in a storm and 10 people wash up on the beach of a nameless island. Two of them have already been replaced by the island's monsters, the "man-eaters" (人喰い). The 10 characters and their portraits are the same as in the standard (village) game. The game text is in Japanese.

| Village role | Island role | Count |
|---|---|---|
| Werewolf | 人喰い (Man-eater) | 2 |
| Madman | 魅入られ (the Bewitched) | 1 |
| Seer | 火読み (Fire reader: checks a person's shadow by the campfire) | 1 |
| Knight | 守り人 (Keeper: watches over someone's bedside) | 1 |
| Hunter | 罠師 (Trapper: a last trap takes someone down with them) | 1 |
| Medium | 波読み (Wave reader: reads the news from the waves) | 1 |
| Villager | 漂流者 (Castaway) | 3 |

Instead of being executed, the person voted out is put on a raft and sent away from the island. The winner is either the castaways' side (漂流者側) or the man-eaters' side (人喰い側). The game logic (attacks, guarding, voting, and so on) is the same as in the village game. Besides the names and wording, the instructions given to players differ in these ways:

- Players other than the man-eaters are told that from day 2 they may reveal their role and what they learned at night if they judge it advantageous (and are encouraged that they may do so in discussion).
- The man-eaters are repeatedly told never to reveal their identity or their partner's name.

### How to run

```
python3 werewolf10.py 42 --scenario island
python3 werewolf10.py 42 (model ID) --scenario island   # development mode (one model for all seats)
```

You can also select it with the environment variable `WEREWOLF_SCENARIO=island` (the argument takes precedence). All other arguments and environment variables are the same as in the village game. Log file names get an `-island` suffix.

The spectator screen (`live_server.py`) switches to the island colors and labels automatically once it reads the game's `state.json`. To switch it before the game starts, start `live_server.py` with `WEREWOLF_SCENARIO=island` set.

### License

Same as for the village game. The code is under the Apache License 2.0. The portraits (`characters/`) are not covered by the code license; see "About the portraits" and "License" below.

## About the portraits

The 10 portraits in `characters/` (such as `ren.webp`) are **images generated and edited with Meta AI**. Each image retains, as-is, the provenance information embedded by the generator (a C2PA signature and `DigitalSourceType = trainedAlgorithmicMedia` in XMP). According to the C2PA records, 6 images are "created", and 4 images — `gorou.webp`, `noa.webp`, `riku.webp`, and `yui.webp` — are "edits of an original image" (for `yui.webp`, the original image is also recorded as having been generated with Meta AI).

The records returned by the service when the portraits were generated (snapshot IDs, image URLs, and so on) are not included in this repository.

## License

- The code (`werewolf10.py`, `live_state.py`, `live_server.py`, `live/live.html`) is under the **Apache License 2.0**. The full text is in `LICENSE`.
- The portraits (`characters/`) are not covered by the code license (Apache License 2.0). The rights to the portraits are held by **Mii** (© Mii). Use is limited to **personal use only**; redistribution, modification, and commercial use are not permitted, except for viewing and forking on GitHub.
- This repository does not include any LLM model files. For each model, please follow the license and terms of use of its provider.
- Claude is a trademark and service of Anthropic, and OpenRouter is a trademark and service of its operator.
