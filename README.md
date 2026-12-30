# Star Wars: Rebellion Discord game bot

This bot creates Discord spaces and stores a lightweight game state. It
supports the setup, turn handoff, rapid-action, objective-scoring, and card
draw flows described below; it does not enforce all Star Wars: Rebellion rules.

## Setup

1. Install Python 3.11 or newer.
2. In this folder, run `python -m pip install -r requirements.txt`.
3. Create a Discord application and bot at <https://discord.com/developers/applications>.
4. Enable the **Server Members Intent** under the bot's privileged gateway intents.
5. Invite the bot with the `bot` and `applications.commands` scopes and these
   permissions: Manage Channels, Manage Threads, Send Messages, Embed Links,
   Attach Files, View Channels, and Read Message History.
6. Create an existing server category named exactly `gamez`. New game
   channels are placed under this category.
7. Keep the existing `.env` file containing `DISCORD_TOKEN=...`.
8. Run `python bot.py`.

The bot writes `games.json` next to `bot.py`. It is intentionally ignored by
git because it contains server and player IDs. Each new game also gets a
dedicated `gamedata/pbd0001-game-name.json` file containing the players,
Discord channel/thread IDs, public and private status sections, combat-card
hands/discards, the current map-state system entries, and the requested
tracking counters.

## Commands

- `/start-game opponent game_name` creates a channel named
  `pbd0001-game-name` (then `pbd0002-...`, etc.) and creates public, Rebel,
  and Empire threads inside it. The public thread has Rebel and Empire
  buttons plus a Random button. Either player can select a side, or ask the
  bot to choose randomly; the other player is then assigned the opposite side
  and both are added to the matching private threads.
- `/game-state show` posts the current shared state.
- `/game-state set field value` updates any free-form field, for example
  `/game-state set turn 3` or `/game-state set notes Leia moved to Hoth`.
- `/map` posts the rendered `Game Board.png` with current loyalty and
  subjugation markers.
- `/refresh` replaces the current public map and notifies both players in their
  private threads. It can be used in the game channel or any game thread.

The first player is assigned Rebel simply to make the initial setup
deterministic; this bot does not validate moves, cards, units, or any other
rules. The JSON files in `assets/` and workbook are preserved as source data
for future state fields or display commands.

When a side is selected, the bot initializes the 31-card probe deck from
`assets/systems.json`, assigns three Rebel systems, assigns three Imperial
systems, subjugates two more Imperial systems, and removes those five
Imperial systems from the probe deck. `/map` renders the current map with the
appropriate loyalty or subjugation markers.

After setup, the Empire private thread provides buttons for the six eligible
deployment systems. The Empire player can deploy each base-game unit while
supplies remain, change systems, reset deployment, or complete deployment.
Completing deployment saves the units in the game JSON and posts a map with
unit images at each system's board position.

After Imperial deployment is complete, the Rebel private thread receives its
initial deployment controls. Rebel deployment is organized by North Galaxy,
South Galaxy, Utapau, and Rebel Base; systems containing Imperial units are
disabled, and each deployment/reset/completion updates the game JSON and map.

After setup, the Rebel private thread receives the Main Menu and the Empire
private thread is told to wait. The menu implements showing the player's hand,
passing the active turn, and the end-of-round flow (including either Rebel
rapid action and objective scoring). Other menu actions currently report that
they are not implemented. The public thread's **Draw probes/obj/missions**
button is usable by either player, draws the available cards privately, and
increments the turn.
