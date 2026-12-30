"""Discord helper bot for tracking a Star Wars: Rebellion game.

This bot deliberately does not implement game rules. It creates the Discord
spaces for a game and stores/display updates made by the players.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import secrets
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "games.json"
MAP_FILE = ROOT / "Game Board.png"
LEGACY_MAP_FILE = ROOT / "Game Board - 150 DPI.png"
SYSTEMS_FILE = ROOT / "assets" / "systems.json"
EMPIRE_MARKER_FILE = ROOT / "MarkerLoyaltyEmpire.png"
REBEL_MARKER_FILE = ROOT / "MarkerLoyaltyRebel.png"
SUBJUGATED_MARKER_FILE = ROOT / "MarkerLoyaltySubjugated.png"
UNITS_DIR = ROOT / "images" / "units"
OBJECTIVES_DIR = ROOT / "images" / "objectives"
ACTIONS_DIR = ROOT / "images" / "action cards"
TOKEN_NAME = "DISCORD_TOKEN"
MAX_NAME_LENGTH = 90
GAMEDATA_DIR = ROOT / "gamedata"

PUBLIC_STATUS_DEFAULTS = {
    "turn_number": 1,
    "reputation": 14,
    "current_rebel_loyalty": 0,
    "probe_card_deck": [],
    "objective_card_deck": [],
    "scored_objectives": [],
    "rebel_mission_card_deck": [],
    "imperial_mission_card_deck": [],
    "imperial_project_card_deck": [],
    "empire_action_card_deck": [],
    "rebel leaders": {
        "Princess Leia": [],
        "Mon Mothma": [],
        "Jan Dodonna": [],
        "General Rieekan": [],
    },
    "assigned rebel leaders": {},
    "empire leaders": {
        "Darth Vader": [],
        "Emperor Palpatine": [],
        "General Tagge": [],
        "Grand Moff Tarkin": [],
    },
    "assigned empire leaders": {},
    "used action cards": [],
}
PRIVATE_STATUS_DEFAULTS = {
    "private-imperial": {
        "imperial_mission_hand": [],
        "imperial_mission_assigned": [],
        "empire_mission_discard": [],
        "imperial_probe_hand": [],
        "imperial_action_hand": [],
        "imperial_combatcard_hand": [],
        "imperial_combatcard_discard": [],
    },
    "private-rebel": {
        "rebel_mission_hand": [],
        "rebel_mission_assigned": [],
        "rebel_mission_discard": [],
        "rebel_objective_hand": [],
        "rebel_action_hand": [],
        "rebel_base_probe": None,
        "rebel_combatcard_hand": [],
        "rebel_combatcard_discard": [],
    },
    "private-shared": {
        "probe_deck": [],
        "unpicked_action_cards": [],
    },
}
TRACKING_DEFAULTS = {
    "TOTALREBSPACE": 0,
    "TOTALREBGROUND": 0,
    "TOTALREBSTRUCT": 0,
    "TOTALIMPSPACE": 0,
    "TOTALIMPGROUND": 0,
    "TOTALSAB": 0,
    "REBBLOCKADES": 0,
    "IMPBLOCKADES": 0,
    "REBMISSIONATTEMPTS": 0,
    "REBMISSIONFAILS": 0,
    "REBMISSIONSUCCESS": 0,
    "REBPROBESSEARCHED": 0,
    "IMPMISSIONATTEMPTS": 0,
    "IMPMISSIONFAILS": 0,
    "IMPMISSIONSUCCESS": 0,
    "IMPPROBESCOLLECTED": 0,
    "number_of_base_moves": 0,
    "current_imperial_loyalty": 0,
}
INITIAL_DEPLOYMENT = {
    "Death Star": 1,
    "Star Destroyer": 3,
    "Assault Carrier": 3,
    "TIE Fighter": 12,
    "Storm Trooper": 12,
    "AT-ST": 5,
    "AT-AT": 1,
}
REBEL_INITIAL_DEPLOYMENT = {
    "Corellian Corvette": 1,
    "Rebel Transport": 1,
    "X-Wing": 2,
    "Y-Wing": 2,
    "Rebel Trooper": 6,
    "Airspeeder": 2,
}
REBEL_UNIT_IMAGE_FILES = {
    "Corellian Corvette": "UnitCorellianCorvette.png",
    "Rebel Transport": "UnitRebelTransport.png",
    "X-Wing": "UnitXWing.png",
    "Y-Wing": "UnitYWing.png",
    "Rebel Trooper": "UnitRebelTrooper.png",
    "Airspeeder": "UnitAirspeeder.png",
    "Vanguard": "UnitRebelVanguard.png",
    "U-Wing": "UnitUWing.png",
    "Nebulon-B Frigate": "UnitNebulonB.png",
    "Mon Calamari Cruiser": "UnitMonCalamari.png",
    "Golan Turret": "UnitGolanTurret.png",
    "Shield Generator": "UnitShieldGenerator.png",
    "Ion Cannon": "UnitIonCannon.png",
}
UNIT_IMAGE_FILES = {
    "Death Star": "UnitDeath Star.png",
    "Star Destroyer": "UnitStar Destroyer.png",
    "Assault Carrier": "UnitAssault Carrier.png",
    "TIE Fighter": "UnitTIE FIGHTER.png",
    "Storm Trooper": "UnitStorm trooper.png",
    "AT-ST": "UnitATST.png",
    "AT-AT": "UnitATAT.png",
    "TIE Striker": "UnitTIEStriker.png",
    "Super Star Destroyer": "UnitSuperStarDestroyer.png",
    "Interdictor": "UnitInterdictor.png",
    "Death Star Under Construction": "UnitDeathStarUC.png",
    "Assault Tank": "UnitAssaultTank.png",
    "Shield Bunker": "UnitShieldBunker.png",
}
IMPERIAL_GROUND_LANES_CM = {
    "Storm Trooper": -0.5,
    "AT-ST": -1.4,
    "AT-AT": -2.3,
    "Assault Tank": -3.1,
    "Shield Bunker": 1.0,
}
REBEL_GROUND_LANES_CM = {
    "Rebel Trooper": 0.5,
    "Airspeeder": 1.5,
    "Vanguard": 2.5,
    "Golan Turret": -0.6,
    "Shield Generator": -1.5,
    "Ion Cannon": -2.4,
}
# Physical size, in cm, of the on-canvas ground-unit stacking cascade (see
# ground_unit_offset below) and the baseline row position below the system
# center where ground units start, ahead of the space-unit row above it.
# Rebel ground units use a bigger, mostly-vertical cascade (larger step/max,
# with x scaled down via x_scale) than Empire, so overlapping same-type
# stacks are easier to count while the extra vertical room (the box has
# plenty of unused headroom on the y axis) leaves x-axis budget free to
# space the different Rebel unit-type lanes further apart. Still stays
# within the system's 7.5cm x 7.5cm box (worst-case x edge ~3.62cm of the
# 3.75cm half-box limit).
GROUND_STACK_STEP_CM = 0.15
GROUND_STACK_MAX_CM = 0.9
GROUND_STACK_PARAMS_CM = {
    "empire": (GROUND_STACK_STEP_CM, GROUND_STACK_MAX_CM, 1.0),
    "rebel": (0.28, 1.4, 0.5),
}
GROUND_BASE_Y_CM = 1.0
# 1 inch == 96px at the DPI these unit images/positions are authored for;
# used to convert a physical centimeter distance into pixels/board units.
PX_PER_CM = 96 / 2.54

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("swreb-bot")


def load_env_file(path: Path) -> None:
    """Load basic KEY=VALUE entries from a local .env file."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def load_games() -> dict[str, Any]:
    if not STATE_FILE.exists():
        return {"next_number": 1, "games": {}}
    try:
        with STATE_FILE.open(encoding="utf-8") as file:
            data = json.load(file)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{STATE_FILE} is not valid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("games"), dict):
        raise RuntimeError(f"{STATE_FILE} must contain a games object")
    data.setdefault("next_number", max([int(k) for k in data["games"] if k.isdigit()] or [0]) + 1)
    return data


games = load_games()


def save_games() -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(games, file, indent=2)
        file.write("\n")
    temporary.replace(STATE_FILE)


def game_data_path(game: dict[str, Any]) -> Path:
    return GAMEDATA_DIR / f"{game['prefix']}-{game['name']}.json"


def save_game_data(game: dict[str, Any]) -> None:
    GAMEDATA_DIR.mkdir(exist_ok=True)
    game.get("public_game_status", {}).pop("imperial_action_card_deck", None)
    path = game_data_path(game)
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(game, file, indent=2)
        file.write("\n")
    temporary.replace(path)


def load_systems() -> list[dict[str, Any]]:
    with SYSTEMS_FILE.open(encoding="utf-8") as file:
        data = json.load(file)
    return data["systems"]


def load_cards(filename: str, key: str) -> list[dict[str, Any]]:
    with (ROOT / "assets" / filename).open(encoding="utf-8") as file:
        return json.load(file)[key]


def objective_image_path(objective: dict[str, Any]) -> Path:
    name_image = OBJECTIVES_DIR / f"{objective['name']}.png"
    if name_image.exists():
        return name_image
    return OBJECTIVES_DIR / objective.get("image", "")


def mission_image_path(mission: dict[str, Any]) -> Path:
    name_image = ROOT / "images" / "missions" / f"{mission['name']}.png"
    if name_image.exists():
        return name_image
    return ROOT / "images" / "missions" / mission.get("image", "")


def probe_cards() -> list[dict[str, Any]]:
    return load_cards("probes.json", "probes")


def probe_id_for_system(system_id: str) -> str:
    probe = next(
        (card for card in probe_cards() if card.get("systemId") == system_id),
        None,
    )
    if probe is None:
        raise ValueError(f"No probe card exists for system {system_id!r}")
    return probe["id"]


def probe_system_id(probe_id: str) -> str:
    probe = next(
        (card for card in probe_cards() if card["id"] == probe_id),
        None,
    )
    if probe is None:
        # Earlier saved games stored system IDs directly in probe fields.
        if any(system["id"] == probe_id for system in load_systems()):
            return probe_id
        raise ValueError(f"Unknown probe card ID {probe_id!r}")
    return probe["systemId"]


def normalize_probe_id(value: str) -> str:
    system_id = probe_system_id(value)
    return probe_id_for_system(system_id)


def normalize_probe_deck(deck: list[str]) -> list[str]:
    normalized: list[str] = []
    for value in deck:
        if value in {"rebel-base", "coruscant"}:
            continue
        normalized.append(normalize_probe_id(value))
    return normalized


def system_image_path(system_id: str) -> Path:
    system = next(item for item in load_systems() if item["id"] == system_id)
    image_name = re.sub(r"[^a-zA-Z0-9]", "", system["name"])
    return ROOT / "images" / "systems" / f"System{image_name}.png"


def setup_rebel_objectives(game: dict[str, Any]) -> dict[str, Any]:
    objectives = load_cards("objectives.json", "objectives")
    stage_one = random.sample([card for card in objectives if card["stage"] == 1], 5)
    stage_two = random.sample([card for card in objectives if card["stage"] == 2], 5)
    stage_three = random.sample([card for card in objectives if card["stage"] == 3], 5)
    hand = stage_one[0]
    deck = stage_one[1:] + stage_two + stage_three
    game["private_game_status"]["private-rebel"]["rebel_objective_hand"] = [hand["id"]]
    game["public_game_status"]["objective_card_deck"] = [card["id"] for card in deck]
    return hand


def mission_is_allowed(mission: dict[str, Any]) -> bool:
    return mission.get("set") != "rote" or mission.get("leaderPortrait") is not None


def setup_missions(game: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    missions = load_cards("missions.json", "missions")
    rebel_starting = [
        mission for mission in missions
        if mission.get("side") == "Rebel" and mission.get("isStarting") is True
    ]
    rebel_deck = [
        mission for mission in missions
        if mission.get("side") == "Rebel"
        and mission.get("isStarting") is not True
        and mission_is_allowed(mission)
    ]
    random.shuffle(rebel_deck)
    rebel_hand = rebel_starting + rebel_deck[:2]
    del rebel_deck[:2]

    empire_starting = [
        mission for mission in missions
        if mission.get("side") == "Empire" and mission.get("isStarting") is True
    ]
    empire_deck = [
        mission for mission in missions
        if mission.get("side") == "Empire"
        and mission.get("isProject") is not True
        and mission.get("isStarting") is not True
        and mission_is_allowed(mission)
    ]
    empire_projects = [
        mission for mission in missions
        if mission.get("side") == "Empire" and mission.get("isProject") is True
    ]
    random.shuffle(empire_deck)
    random.shuffle(empire_projects)
    empire_hand = empire_starting + empire_deck[:2]
    del empire_deck[:2]

    public_status = game["public_game_status"]
    public_status["rebel_mission_card_deck"] = [mission["id"] for mission in rebel_deck]
    public_status["imperial_mission_card_deck"] = [mission["id"] for mission in empire_deck]
    public_status["imperial_project_card_deck"] = [mission["id"] for mission in empire_projects]
    private_status = game["private_game_status"]
    private_status["private-rebel"]["rebel_mission_hand"] = [
        mission["id"] for mission in rebel_hand
    ]
    private_status["private-imperial"]["imperial_mission_hand"] = [
        mission["id"] for mission in empire_hand
    ]
    return rebel_hand, empire_hand


async def post_mission_hand(
    channel: discord.abc.Messageable,
    side_label: str,
    hand: list[dict[str, Any]],
) -> None:
    entries = []
    for mission in hand:
        path = mission_image_path(mission)
        entries.append((mission["name"], path if path.exists() else None))
    await send_card_row(channel, f"{side_label} missions", entries)


CARD_ROW_HEIGHT = 270


def card_row_image(paths: list[Path]) -> io.BytesIO:
    """Combine card images side by side into a single-row PNG."""
    cards = []
    for path in paths:
        with Image.open(path) as original:
            image = original.convert("RGBA")
        width = max(1, round(image.width * CARD_ROW_HEIGHT / image.height))
        cards.append(image.resize((width, CARD_ROW_HEIGHT), Image.LANCZOS))
    gap = 6
    width = sum(card.width for card in cards) + gap * (len(cards) - 1)
    sheet = Image.new("RGBA", (width, CARD_ROW_HEIGHT), (0, 0, 0, 0))
    x = 0
    for card in cards:
        sheet.alpha_composite(card, (x, 0))
        x += card.width + gap
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


async def send_card_row(
    channel: discord.abc.Messageable,
    heading: str,
    entries: list[tuple[str, Path | None]],
) -> None:
    """Post cards as one image row; names are shown only for cards with no image."""
    if not entries:
        return
    files = [path for _, path in entries if path is not None]
    missing = [name for name, path in entries if path is None]
    content = f"**{heading}**"
    if missing:
        content += "\n(no image: " + ", ".join(missing) + ")"
    if files:
        await channel.send(content, file=discord.File(card_row_image(files), filename="cards.png"))
    else:
        await channel.send(content)


def setup_rebel_action_cards(game: dict[str, Any]) -> list[dict[str, Any]]:
    actions = load_cards("actions.json", "actions")
    starting = [card for card in actions if card.get("side") == "Rebel" and card.get("isStarting") is True]
    selected = random.sample(starting, 2)
    game["private_game_status"]["private-rebel"]["rebel_action_hand"] = [
        card["id"] for card in selected
    ]
    return selected


def setup_empire_action_cards(game: dict[str, Any]) -> list[dict[str, Any]]:
    actions = load_cards("actions.json", "actions")
    starting = [
        card for card in actions
        if card.get("side") == "Empire" and card.get("isStarting") is True
    ]
    selected = random.sample(starting, 2)
    game["public_game_status"]["empire_action_card_deck"] = [card["id"] for card in selected]
    game["private_game_status"]["private-imperial"]["imperial_action_hand"] = [
        card["id"] for card in selected
    ]
    return selected


def card_in_hand(game: dict[str, Any], side: str, card_id: str) -> bool:
    section = "private-rebel" if side == "rebel" else "private-imperial"
    hand = "rebel_action_hand" if side == "rebel" else "imperial_action_hand"
    return card_id in game["private_game_status"][section][hand]


def remove_card(game: dict[str, Any], side: str, card_id: str) -> None:
    section = "private-rebel" if side == "rebel" else "private-imperial"
    hand = "rebel_action_hand" if side == "rebel" else "imperial_action_hand"
    cards = game["private_game_status"][section][hand]
    if card_id in cards:
        cards.remove(card_id)
        used_cards = game["public_game_status"].setdefault("used action cards", [])
        if card_id not in used_cards:
            used_cards.append(card_id)


def card_by_id(card_id: str) -> dict[str, Any]:
    return next(card for card in load_cards("actions.json", "actions") if card["id"] == card_id)


ACTION_IMAGE_ALIASES = {
    "False Orders.png": "ActionCardRebelFalseOrders.png",
    "Rebel Extremist.png": "ActionCardRebelRebelExtremist.png",
    "Early Promotion.png": "ActionCardEmpireEarlyPromotion.png",
    "Track Them.png": "ActionCardEmpireTrackThem.png",
}


def action_image_path(card: dict[str, Any]) -> Path | None:
    path = ACTIONS_DIR / card["image"]
    if path.exists():
        return path
    if card["image"] in ACTION_IMAGE_ALIASES:
        path = ACTIONS_DIR / ACTION_IMAGE_ALIASES[card["image"]]
        if path.exists():
            return path
    # Fall back to the ActionCard<Side><Name>.png naming used by the image folder.
    key = re.sub(r"[^a-z]", "", card["name"].lower())
    prefix = f"actioncard{str(card.get('side', '')).lower()}"
    for candidate in sorted(ACTIONS_DIR.glob("*.png")):
        stem = re.sub(r"[^a-z]", "", candidate.stem.lower())
        if stem.startswith(prefix) and stem.endswith(key):
            return candidate
    return None


async def post_action_cards(
    channel: discord.abc.Messageable,
    cards: list[dict[str, Any]],
    heading: str = "Action cards",
) -> None:
    await send_card_row(channel, heading, [(card["name"], action_image_path(card)) for card in cards])


def initial_map_state() -> dict[str, Any]:
    systems = []
    for source in load_systems():
        system = {
            "id": source["id"],
            "name": source["name"],
            "region": source.get("region"),
            "current loyalty": "REBEL" if source["id"] == "rebel-base" else "NEUTRAL",
            "current subjugate": False,
            "current sabotage": False,
            "current blockade": False,
            "raidtoken": False,
            "secure plans token": False,
            "show no fear token": False,
            "rebel cell token": False,
            "rebel leaders": 0,
            "imperial leaders": 0,
            "rebel units": {},
            "imperial units": {},
        }
        systems.append(system)
    return {"systems": systems}


def initialize_game_map(game: dict[str, Any]) -> None:
    source_systems = load_systems()
    by_id = {system["id"]: system for system in game["map_state"]["systems"]}
    rebel = [system for system in source_systems if system.get("side") == "REBEL"]
    imperial = [system for system in source_systems if system.get("side") == "IMPERIAL"]
    selected_rebel = random.sample(rebel, 3)
    selected_imperial = random.sample(imperial, 5)
    for system in selected_rebel:
        by_id[system["id"]]["current loyalty"] = "REBEL"
    for index, system in enumerate(selected_imperial):
        if index < 3:
            by_id[system["id"]]["current loyalty"] = "IMPERIAL"
        else:
            by_id[system["id"]]["current subjugate"] = True
    removed = {system["id"] for system in selected_imperial}
    game["public_game_status"]["probe_card_deck"] = [
        card["id"] for card in probe_cards()
        if card["systemId"] not in removed
    ]


def cm_to_board_units(cm: float, scale: float) -> float:
    """Convert a physical centimeter distance into this render's 3200x1600
    authored board-coordinate units, so an offset keeps a consistent
    physical size (e.g. staying within a system's 7.5cm x 7.5cm box)
    regardless of the base map image's actual pixel resolution.
    """
    return (cm * PX_PER_CM) / scale


GROUND_UNIT_SYSTEM_SHIFT_CM: dict[str, dict[str, tuple[float, float]]] = {
    "mustafar": {
        "Storm Trooper": (1.7, -1.0),
        "AT-ST": (1.7, -1.0),
        "AT-AT": (1.7, -1.0),
    },
    "mygeeto": {
        "Storm Trooper": (1.7, -1.0),
        "AT-ST": (1.7, -1.0),
        "AT-AT": (1.7, -1.0),
    },
    "mandalore": {
        "Storm Trooper": (1.7, -1.0),
        "AT-ST": (1.7, -1.0),
        "AT-AT": (1.7, -1.0),
    },
    "saleucami": {
        "Storm Trooper": (1.7, -1.0),
        "AT-ST": (1.7, -1.0),
        "AT-AT": (1.7, -1.0),
    },
}


def ground_unit_offset(
    unit_name: str, index: int, side: str, scale_x: float, scale_y: float,
    system_id: str | None = None,
) -> tuple[float, float]:
    """Position the index-th ground unit icon of this type/side.

    Units of the same type are stacked with a small cascading offset (like
    a fanned pile of counters) rather than a wide grid, so Storm Trooper and
    Rebel Trooper groups can sit close together while every ground-unit lane
    (including AT-ST/AT-AT) still stays within the system's 7.5cm x 7.5cm
    box. The cascade is capped so large stacks don't spill past the edge.
    """
    lanes = IMPERIAL_GROUND_LANES_CM if side == "empire" else REBEL_GROUND_LANES_CM
    lane_cm = lanes.get(unit_name, 0.0)
    step_cm, max_cm, x_scale = GROUND_STACK_PARAMS_CM.get(
        side, (GROUND_STACK_STEP_CM, GROUND_STACK_MAX_CM, 1.0)
    )
    cascade_cm = min(index * step_cm, max_cm)
    extra_x_cm, extra_y_cm = GROUND_UNIT_SYSTEM_SHIFT_CM.get(system_id or "", {}).get(
        unit_name, (0.0, 0.0)
    )
    x_cm = lane_cm + cascade_cm * x_scale + extra_x_cm
    y_cm = GROUND_BASE_Y_CM + cascade_cm + extra_y_cm
    return (
        cm_to_board_units(x_cm, scale_x),
        cm_to_board_units(y_cm, scale_y),
    )


# Build queue boxes on "Game Board.png" (1968x984), as (x0, y0, x1, y1) pixel areas
# that avoid the printed slot numbers. Scaled to the canvas when drawing.
BUILD_QUEUE_BOARD_SIZE = (1968, 984)
BUILD_QUEUE_BOXES = {
    "rebel": {"1": (1803, 20, 1925, 150), "2": (1890, 215, 1960, 322), "3": (1890, 380, 1960, 482)},
    "empire": {"3": (1890, 505, 1960, 602), "2": (1890, 668, 1960, 766), "1": (1803, 838, 1925, 976)},
}
BUILD_QUEUE_CELL = (58, 24)
BUILD_QUEUE_ICON = 22


def draw_build_queue(canvas: Image.Image, game: dict[str, Any]) -> None:
    """Draw each side's build queue units in its slots: one icon plus "xN" per unit type."""
    queues = game.get("map_state", {}).get("build queue", {})
    if not isinstance(queues, dict):
        return
    sx = canvas.width / BUILD_QUEUE_BOARD_SIZE[0]
    sy = canvas.height / BUILD_QUEUE_BOARD_SIZE[1]
    font = ImageFont.load_default(size=max(10, round(14 * sy)))
    draw = ImageDraw.Draw(canvas)
    cell_w, cell_h = round(BUILD_QUEUE_CELL[0] * sx), round(BUILD_QUEUE_CELL[1] * sy)
    icon_size = round(BUILD_QUEUE_ICON * sy)
    for side, boxes in BUILD_QUEUE_BOXES.items():
        images = REBEL_UNIT_IMAGE_FILES if side == "rebel" else UNIT_IMAGE_FILES
        queue = queues.get(side, {}) if isinstance(queues.get(side), dict) else {}
        for slot, (x0, y0, x1, y1) in boxes.items():
            units = [(name, n) for name, n in (queue.get(slot) or {}).items() if n > 0]
            if not units:
                continue
            x0, y0, x1, y1 = round(x0 * sx), round(y0 * sy), round(x1 * sx), round(y1 * sy)
            cols = max(1, (x1 - x0) // cell_w)
            rows = max(1, (y1 - y0) // cell_h)
            capacity = cols * rows
            shown = units if len(units) <= capacity else units[:capacity - 1]
            cells = [(name, n) for name, n in shown]
            if len(units) > capacity:
                cells.append(("", sum(n for _, n in units[capacity - 1:])))
            for index, (name, count) in enumerate(cells):
                cx = x0 + (index % cols) * cell_w
                cy = y0 + (index // cols) * cell_h
                if not name:
                    draw.text((cx, cy), f"+{count} more", font=font, fill="white",
                              stroke_width=2, stroke_fill="black")
                    continue
                path = UNITS_DIR / images.get(name, "")
                if path.is_file():
                    with Image.open(path).convert("RGBA") as original:
                        icon = original.copy()
                    icon.thumbnail((icon_size, icon_size))
                    canvas.alpha_composite(icon, (cx, cy + (cell_h - icon.height) // 2))
                    label = f"x{count}"
                else:
                    label = f"{name[:6]} x{count}"
                draw.text(
                    (cx + icon_size + 2, cy + (cell_h - font.size) // 2 - 1),
                    label, font=font, fill="white", stroke_width=2, stroke_fill="black",
                )


# "Units in Rebel Base" label: left edge, about a quarter of the way down (the Rebel base area).
REBEL_BASE_LABEL_Y = 0.25


def render_map(game: dict[str, Any]) -> Path:
    base = MAP_FILE if MAP_FILE.exists() else LEGACY_MAP_FILE
    if not base.exists():
        raise FileNotFoundError("No map image was found.")
    with Image.open(base).convert("RGBA") as canvas:
        scale_x = canvas.width / 3200
        scale_y = canvas.height / 1600
        marker_files = {
            "REBEL": REBEL_MARKER_FILE,
            "IMPERIAL": EMPIRE_MARKER_FILE,
            "EMPIRE": EMPIRE_MARKER_FILE,
        }
        for system in load_systems():
            position = system.get("loyaltyMarkerPos")
            marker_y = position["y"] if position else None
            if marker_y is not None and system["id"] == "sullust":
                marker_y += round((0.5 * 96 / 2.54) / scale_y)
            current = next(
                item for item in game["map_state"]["systems"] if item["id"] == system["id"]
            )
            marker_path = (
                SUBJUGATED_MARKER_FILE
                if current.get("current subjugate")
                else marker_files.get(current.get("current loyalty"))
            )
            if not position or marker_path is None or not marker_path.exists():
                continue
            with Image.open(marker_path).convert("RGBA") as marker:
                marker = marker.resize(
                    (max(1, round(marker.width * scale_x)), max(1, round(marker.height * scale_y)))
                )
                canvas.alpha_composite(
                    marker,
                    (
                        round(position["x"] * scale_x - marker.width / 2),
                        round(marker_y * scale_y - marker.height / 2),
                    ),
                )
        source_by_id = {system["id"]: system for system in load_systems()}
        capital_units = {
            "Death Star", "Star Destroyer", "Assault Carrier",
            "Super Star Destroyer", "Interdictor", "Death Star Under Construction",
        }
        capital_x = {
            "Death Star": -190, "Star Destroyer": -140, "Assault Carrier": -90,
            "Super Star Destroyer": -240, "Interdictor": -290, "Death Star Under Construction": -190,
        }
        mygeeto_space_shift = round(96 / 2.54 / scale_x)

        right_shifted_ship_systems = {"mustafar", "rodia", "mandalore"}
        mustafar_ship_shift = round(cm_to_board_units(1.0, scale_x))
        mandalore_tie_shift = -round(cm_to_board_units(1.0, scale_x))

        def unit_offset(
            unit_name: str, index: int, system_id: str
        ) -> tuple[int, int]:
            mygeeto_shift = mygeeto_space_shift if system_id == "mygeeto" else 0
            if unit_name in capital_units:
                system_shift = (
                    60
                    if system_id in right_shifted_ship_systems
                    and unit_name in {"Star Destroyer", "Assault Carrier"}
                    else 0
                )
                mustafar_shift = (
                    mustafar_ship_shift
                    if system_id == "mustafar" and unit_name in {"Star Destroyer", "Assault Carrier"}
                    else 0
                )
                return (
                    capital_x[unit_name] + system_shift + mustafar_shift + mygeeto_shift + (index % 2) * 30,
                    -66 - (index // 2) * 30,
                )
            if unit_name in ("TIE Fighter", "TIE Striker"):
                fighter_x = 120 if system_id in right_shifted_ship_systems else -25
                fighter_x += 70 if unit_name == "TIE Striker" else 0
                fighter_x += mandalore_tie_shift if system_id == "mandalore" else 0
                return (
                    fighter_x + mygeeto_shift + (index % 2) * 34,
                    -66 - (index // 2) * 34,
                )
            return ground_unit_offset(unit_name, index, "empire", scale_x, scale_y, system_id)

        for current in game["map_state"]["systems"]:
            source = source_by_id.get(current["id"])
            if source is None:
                continue
            position = source.get("boardPos")
            if not position:
                continue
            group_indices = {unit_name: 0 for unit_name in INITIAL_DEPLOYMENT}
            imperial_units = current.get("imperial units", {})
            if not isinstance(imperial_units, dict):
                imperial_units = {}
            for unit_name, count in imperial_units.items():
                image_path = UNITS_DIR / UNIT_IMAGE_FILES.get(unit_name, "")
                if not image_path.exists():
                    continue
                with Image.open(image_path).convert("RGBA") as original:
                    icon = original.copy()
                    icon_size = 46 if unit_name == "Death Star" else 40 if unit_name == "Star Destroyer" else 32
                    icon.thumbnail((icon_size, icon_size))
                    for _ in range(int(count)):
                        index = group_indices.get(unit_name, 0)
                        offset = unit_offset(unit_name, index, current["id"])
                        group_indices[unit_name] = index + 1
                        canvas.alpha_composite(
                            icon,
                            (
                                round(position["x"] * scale_x + offset[0] * scale_x - icon.width / 2),
                                round(position["y"] * scale_y + offset[1] * scale_y - icon.height / 2),
                            ),
                        )
            rebel_units = current.get("rebel units", {})
            if not isinstance(rebel_units, dict):
                rebel_units = {}
            rebel_group_indices = {unit_name: 0 for unit_name in rebel_units}
            for unit_name, count in rebel_units.items():
                image_path = UNITS_DIR / REBEL_UNIT_IMAGE_FILES.get(unit_name, "")
                if not image_path.exists():
                    continue
                with Image.open(image_path).convert("RGBA") as original:
                    icon = original.copy()
                    icon.thumbnail((32, 32))
                    rebel_space_units = {
                        "Corellian Corvette",
                        "Rebel Transport",
                        "X-Wing",
                        "Y-Wing",
                        "U-Wing",
                        "Nebulon-B Frigate",
                        "Mon Calamari Cruiser",
                    }
                    rebel_ground_units = set(REBEL_GROUND_LANES_CM)
                    for _ in range(int(count)):
                        index = rebel_group_indices.get(unit_name, 0)
                        if unit_name in rebel_space_units:
                            rebel_x = {
                                "Corellian Corvette": 70,
                                "Rebel Transport": 120,
                                "X-Wing": 170,
                                "Y-Wing": 220,
                                "U-Wing": 270,
                                "Nebulon-B Frigate": 320,
                                "Mon Calamari Cruiser": 370,
                            }.get(unit_name, 0)
                            offset = (rebel_x + (index % 2) * 36, -66 - (index // 2) * 38)
                        elif unit_name in rebel_ground_units:
                            offset = ground_unit_offset(unit_name, index, "rebel", scale_x, scale_y)
                        else:
                            offset = (0, 0)
                        rebel_group_indices[unit_name] = index + 1
                        canvas.alpha_composite(
                            icon,
                            (
                                round(position["x"] * scale_x + offset[0] * scale_x - icon.width / 2),
                                round(position["y"] * scale_y + offset[1] * scale_y - icon.height / 2),
                            ),
                        )
        draw_build_queue(canvas, game)
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.load_default(size=21)
        public_status = game.get("public_game_status", {})
        turn = public_status.get("turn_number", 1)
        reputation = public_status.get("reputation", 14)
        probe_count = len(public_status.get("probe_card_deck", []))
        label_x = 20
        label_bottom = canvas.height - 30
        draw.text(
            (label_x, label_bottom - 60),
            f"Probes remaining: {probe_count}",
            font=font,
            fill="white",
            stroke_width=2,
            stroke_fill="black",
        )
        draw.text(
            (label_x, label_bottom - 30),
            f"Turn number: {turn}",
            font=font,
            fill="white",
            stroke_width=2,
            stroke_fill="black",
        )
        draw.text(
            (label_x, label_bottom),
            f"Reputation: {reputation}",
            font=font,
            fill="white",
            stroke_width=2,
            stroke_fill="black",
        )
        rebel_base = next(
            (item for item in game["map_state"]["systems"] if item["id"] == "rebel-base"), {}
        )
        base_units = sum(
            int(count) for count in (rebel_base.get("rebel units") or {}).values()
            if isinstance(count, (int, float))
        )
        draw.text(
            (label_x, round(canvas.height * REBEL_BASE_LABEL_Y)),
            f"Units in Rebel Base: {base_units}",
            font=font,
            fill="white",
            stroke_width=2,
            stroke_fill="black",
        )
        output = GAMEDATA_DIR / f"{game['prefix']}-{game['name']}-map.png"
        canvas.convert("RGB").save(output, format="PNG")
    return output


def create_game_data(
    number: int,
    prefix: str,
    name: str,
    creator: discord.Member,
    opponent: discord.Member | None,
    channel_id: int,
    thread_ids: dict[str, int],
) -> dict[str, Any]:
    solo = opponent is None
    player_two = creator if solo else opponent
    return {
        "game_number": number,
        "game_name": name,
        "name": name,
        "prefix": prefix,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "solo": solo,
        "players": {
            "player_one": {"id": creator.id, "name": creator.display_name, "side": None},
            "player_two": {"id": player_two.id, "name": player_two.display_name, "side": None},
        },
        "discord": {"channel_id": channel_id, "thread_ids": thread_ids},
        "public_game_status": {
            **json.loads(json.dumps(PUBLIC_STATUS_DEFAULTS)),
            "probe_card_deck": [card["id"] for card in probe_cards()],
        },
        "private_game_status": json.loads(json.dumps(PRIVATE_STATUS_DEFAULTS)),
        "extra_tracking_data": dict(TRACKING_DEFAULTS),
        "map_state": initial_map_state(),
        "deployment": {
            "remaining": dict(INITIAL_DEPLOYMENT),
            "complete": False,
            "map_message_id": None,
        },
        "rebel_deployment": {
            "remaining": dict(REBEL_INITIAL_DEPLOYMENT),
            "complete": False,
            "map_message_id": None,
        },
        "state": {"phase": "initial deployment", "notes": "Game created."},
        "round_state": {
            "active_side": "rebel",
            "phase": "setup",
            "rapid_state": None,
            "draw_available": True,
            "draw_message_id": None,
            "public_map_message_id": None,
        },
    }


def safe_name(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9 -]+", "", value).strip()
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned[:MAX_NAME_LENGTH] or "game"


def game_prefix(number: int) -> str:
    return f"pbd{number:04d}"


def game_for_channel(channel_id: int) -> dict[str, Any] | None:
    for game in games["games"].values():
        if channel_id == game["channel_id"] or channel_id in game["thread_ids"].values():
            return game
    return None


def game_side_for_user(game: dict[str, Any], user_id: int) -> str | None:
    if user_id == game.get("rebel_id"):
        return "rebel"
    if user_id == game.get("empire_id"):
        return "empire"
    return None


def game_side_for_interaction(game: dict[str, Any], interaction: discord.Interaction) -> str | None:
    """Resolve which side is acting for this interaction.

    In solo games the same user controls both sides (rebel_id == empire_id),
    so a plain user-id lookup can't tell which side they're currently acting
    as. The private per-side thread the interaction happened in is the
    ground truth for that, so prefer it; fall back to the user-id lookup for
    interactions outside either private thread (e.g. the public thread).
    """
    thread_ids = game.get("thread_ids", {})
    channel_id = interaction.channel_id
    if channel_id == thread_ids.get("rebel"):
        return "rebel"
    if channel_id == thread_ids.get("empire"):
        return "empire"
    return game_side_for_user(game, interaction.user.id)


def save_game(game: dict[str, Any]) -> None:
    game["updated_at"] = datetime.now(timezone.utc).isoformat()
    save_games()
    save_game_data(game)


async def get_game_thread(
    guild: discord.Guild, game: dict[str, Any], side: str
) -> discord.Thread | None:
    thread_id = game["thread_ids"][side]
    thread = guild.get_thread(thread_id)
    if thread is not None:
        return thread
    channel = await guild.fetch_channel(thread_id)
    return channel if isinstance(channel, discord.Thread) else None


async def publish_current_map(
    channel: discord.abc.Messageable,
    game: dict[str, Any],
    content: str = "Current map:",
) -> discord.Message:
    round_state = game.setdefault("round_state", {})
    previous_id = round_state.get("public_map_message_id")
    map_path = render_map(game)
    if previous_id:
        try:
            previous = await channel.fetch_message(previous_id)
            await previous.delete()
        except discord.NotFound:
            pass
    message = await channel.send(
        f"{content}\n{phase_status_text(game)}",
        file=discord.File(map_path, filename="rebellion-map.png"),
    )
    round_state["public_map_message_id"] = message.id
    save_game(game)
    return message


def main_menu_text() -> str:
    return "**Main Menu**"


def game_phase(game: dict[str, Any]) -> str:
    state = game.setdefault("state", {})
    original = str(state.get("phase", "")).strip().casefold()
    phase = original
    aliases = {
        "setup": "initial deployment",
        "deployment": "initial deployment",
        "assignment phase": "assignment",
        "action phase": "action",
        "status phase": "status",
    }
    phase = aliases.get(phase, phase)
    if original == "setup" and game.get("deployment", {}).get("complete"):
        workflow_phase = game.get("round_state", {}).get("phase")
        status_workflows = {
            "awaiting_end_round_confirmation",
            "end_round_confirmed",
            "rebel_rapid_prompt",
            "rebel_rapid_choice",
            "rapid_move_base",
            "rapid_move_five",
            "rebel_scoring_prompt",
            "rebel_scoring",
        }
        phase = "status" if workflow_phase in status_workflows else "action"
    if phase not in {"initial deployment", "assignment", "action", "status"}:
        phase = "initial deployment"
    state["phase"] = phase
    return phase


PHASE_LABELS = {
    "initial deployment": "Initial Deployment",
    "assignment": "Assignment Phase",
    "action": "Action Phase",
    "status": "Status Phase",
}


def phase_status_text(game: dict[str, Any]) -> str:
    phase = game_phase(game)
    active = game.get("round_state", {}).get("active_side", "rebel")
    return f"**Current phase: {PHASE_LABELS[phase]}** ({active} turn)"


async def send_main_menu(channel: discord.abc.Messageable, game: dict[str, Any]) -> None:
    phase = game_phase(game)
    if phase not in MainMenuView.PHASE_OPTIONS:
        await channel.send(f"No main menu is available during the {PHASE_LABELS[phase]}.")
        return
    side = side_for_thread(game, channel)
    if phase == "assignment" and side is not None:
        await send_assignment_board(channel, game, side, active=True)
        return
    await channel.send(
        f"**{PHASE_LABELS[phase]} Main Menu**",
        view=MainMenuView(game["number"], phase),
    )


def turn_number(game: dict[str, Any]) -> int:
    value = game["public_game_status"].get("turn_number", 1)
    return int(value)


async def post_draw_button(channel: discord.abc.Messageable, game: dict[str, Any]) -> None:
    round_state = game.setdefault("round_state", {})
    previous_id = round_state.get("draw_message_id")
    if previous_id:
        try:
            previous = await channel.fetch_message(previous_id)
            await previous.delete()
        except discord.NotFound:
            pass
    message = await channel.send(
        "Draw probes/obj/missions",
        view=DrawCardsView(game["number"]),
    )
    round_state["draw_message_id"] = message.id
    save_game(game)


def game_embed(game: dict[str, Any]) -> discord.Embed:
    embed = discord.Embed(
        title=f"{game['prefix']}-{game['name']}",
        description="A shared game-state tracker. The bot does not enforce rules.",
        color=discord.Color.dark_red(),
    )
    rebel = f"<@{game['rebel_id']}>" if game.get("rebel_id") else "Not selected"
    empire = f"<@{game['empire_id']}>" if game.get("empire_id") else "Not selected"
    embed.add_field(name="Rebel", value=rebel, inline=True)
    embed.add_field(name="Empire", value=empire, inline=True)
    turn = game.get("public_game_status", {}).get("turn_number", game["state"].get("turn", "Not set"))
    embed.add_field(name="Turn", value=str(turn), inline=True)
    embed.add_field(name="Phase", value=game_phase(game).title(), inline=True)
    notes = game["state"].get("notes", "No notes yet.")
    embed.add_field(name="Current notes", value=str(notes)[:1024], inline=False)
    embed.set_footer(text="Use /game-state set or /game-state show to update this tracker.")
    return embed


intents = discord.Intents.default()
# Slash commands only; when_mentioned avoids needing the privileged message_content intent.
bot = commands.Bot(command_prefix=commands.when_mentioned, intents=intents)


def eligible_deployment_systems(game: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        system for system in game["map_state"]["systems"]
        if system["id"] == "coruscant"
        or system.get("current subjugate")
        or system.get("current loyalty") == "IMPERIAL"
    ]


def deployment_text(game: dict[str, Any]) -> str:
    lines = [
        "Proceed with initial deployment!",
        "",
        "Remaining units:",
    ]
    for unit_name, count in game["deployment"]["remaining"].items():
        lines.append(f"{count} {unit_name}")
    return "\n".join(lines)


def rebel_deployment_text(game: dict[str, Any]) -> str:
    lines = [
        "Proceed with initial deployment!",
        "",
        "Remaining units:",
    ]
    for unit_name, count in game["rebel_deployment"]["remaining"].items():
        lines.append(f"{count} {unit_name}")
    return "\n".join(lines)


def reset_deployment(game: dict[str, Any]) -> None:
    game["deployment"]["remaining"] = dict(INITIAL_DEPLOYMENT)
    game["deployment"]["complete"] = False
    game["deployment"]["history"] = []
    for system in game["map_state"]["systems"]:
        system["imperial units"] = {}


def reset_rebel_deployment(game: dict[str, Any]) -> None:
    game["rebel_deployment"]["remaining"] = dict(REBEL_INITIAL_DEPLOYMENT)
    game["rebel_deployment"]["complete"] = False
    for system in game["map_state"]["systems"]:
        system["rebel units"] = {}


NORTH_SYSTEMS = [
    "mon-calamari", "yavin", "felucia", "saleucami", "kessel", "nal-hutta",
    "bothawui", "toydaria", "rodia", "tatooine", "ryloth", "geonosis", "naboo", "utapau",
]
SOUTH_SYSTEMS = [
    "dantooine", "mygeeto", "ilum", "dathomir", "ord-mantell", "alderaan",
    "cato-neimoidia", "kashyyyk", "mandalore", "malastare", "corellia", "sullust",
    "mustafar", "bespin", "endor", "hoth", "dagobah", "naboo", "utapau",
]


def system_name(game: dict[str, Any], system_id: str) -> str:
    return next(item["name"] for item in game["map_state"]["systems"] if item["id"] == system_id)


class RebelGalaxyView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        for label, system_ids in (
            ("North Galaxy", NORTH_SYSTEMS),
            ("South Galaxy", SOUTH_SYSTEMS),
            ("Utapau", ["utapau"]),
            ("Rebel Base", ["rebel-base"]),
        ):
            button = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:rebel-galaxy:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = self.galaxy_callback(system_ids)
            self.add_item(button)

    def galaxy_callback(self, system_ids: list[str]):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message(
                    "Only the Rebel player can manage Rebel deployment.", ephemeral=True
                )
                return
            await interaction.response.edit_message(
                content="Choose a system for Rebel deployment:",
                view=RebelSystemsView(self.game_number, system_ids),
            )
        return callback


class SecretBaseGalaxyView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        for label, system_ids in (
            ("North Galaxy", NORTH_SYSTEMS),
            ("South Galaxy", SOUTH_SYSTEMS),
        ):
            button = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:secret-base-galaxy:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = self.galaxy_callback(system_ids)
            self.add_item(button)

    def galaxy_callback(self, system_ids: list[str]):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message(
                    "Only the Rebel player can choose the secret base.", ephemeral=True
                )
                return
            await interaction.response.edit_message(
                content="Choose SECRET base location:",
                view=SecretBaseSystemsView(self.game_number, system_ids),
            )
        return callback


class SecretBaseSystemsView(discord.ui.View):
    def __init__(self, game_number: int, system_ids: list[str]):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        systems = {system["id"]: system for system in game["map_state"]["systems"]}
        for system_id in system_ids:
            system = systems.get(system_id)
            if system is None:
                continue
            button = discord.ui.Button(
                label=system["name"],
                style=discord.ButtonStyle.primary,
                disabled=bool(system.get("imperial units")),
                custom_id=f"swreb:secret-base-system:{game_number}:{system_id}",
            )
            button.callback = self.system_callback(system_id)
            self.add_item(button)
        back = discord.ui.Button(
            label="Go Back",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:secret-base-back:{game_number}",
        )
        back.callback = self.go_back
        self.add_item(back)

    def system_callback(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message(
                    "Only the Rebel player can choose the secret base.", ephemeral=True
                )
                return
            await interaction.response.edit_message(
                content=(
                    f"Are you sure you want **{system_name(game, system_id)}** to be the "
                    "location of the Rebel base? The fate of the galaxy is resting on this!"
                ),
                view=SecretBaseConfirmView(self.game_number, system_id),
            )
        return callback

    async def go_back(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message(
                "Only the Rebel player can choose the secret base.", ephemeral=True
            )
            return
        await interaction.response.edit_message(
            content="Choose SECRET base location:",
            view=SecretBaseGalaxyView(self.game_number),
        )


class SecretBaseConfirmView(discord.ui.View):
    def __init__(self, game_number: int, system_id: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.system_id = system_id
        yes = discord.ui.Button(
            label="YES THE FORCE IS WITH ME",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:secret-base-confirm:{game_number}:{system_id}",
        )
        no = discord.ui.Button(
            label="NO LET ME THINK AGAIN",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:secret-base-reconsider:{game_number}:{system_id}",
        )
        yes.callback = self.confirm
        no.callback = self.reconsider
        self.add_item(yes)
        self.add_item(no)

    async def reconsider(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message(
                "Only the Rebel player can choose the secret base.", ephemeral=True
            )
            return
        await interaction.response.edit_message(
            content="Choose SECRET base location:",
            view=SecretBaseGalaxyView(self.game_number),
        )

    async def confirm(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message(
                "Only the Rebel player can choose the secret base.", ephemeral=True
            )
            return
        game["private_game_status"]["private-rebel"]["rebel_base_probe"] = probe_id_for_system(self.system_id)
        deck = normalize_probe_deck(game["public_game_status"].setdefault("probe_card_deck", []))
        game["public_game_status"]["probe_card_deck"] = [
            card_id for card_id in deck
            if card_id != probe_id_for_system(self.system_id)
        ]
        random.shuffle(game["public_game_status"]["probe_card_deck"])
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(
            content=f"Secret Rebel base location selected: **{system_name(game, self.system_id)}**.",
            view=None,
        )
        await finish_game_start(interaction, game)


class RebelImmediateView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        options = (
            ("No", self.no, discord.ButtonStyle.secondary, False),
            ("Choose C3PO", self.c3po, discord.ButtonStyle.primary,
             not card_in_hand(game, "rebel", "human-cyborg-relations")),
            ("Choose R2", self.r2, discord.ButtonStyle.primary,
             not card_in_hand(game, "rebel", "resourceful-astromech")),
            ("Choose Saw", self.saw, discord.ButtonStyle.primary,
             not card_in_hand(game, "rebel", "rebel-extremist")),
        )
        for label, callback, style, disabled in options:
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"swreb:rebel-immediate:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = callback
            self.add_item(button)

    async def no(self, interaction: discord.Interaction) -> None:
        await finish_rebel_immediate(interaction)

    async def c3po(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="Select Leader to be annoyed by C3PO",
            view=LeaderTokenView(self.game_number, "C3PO", "human-cyborg-relations"),
        )

    async def r2(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="Select Leader to be annoyed by R2",
            view=LeaderTokenView(self.game_number, "R2", "resourceful-astromech"),
        )

    async def saw(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="Are u feeling XxXtreme?",
            view=SawChoiceView(self.game_number),
        )


class LeaderTokenView(discord.ui.View):
    def __init__(self, game_number: int, token: str, card_id: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.token = token
        self.card_id = card_id
        for leader in ("Princess Leia", "Mon Mothma", "Jan Dodonna", "General Rieekan"):
            button = discord.ui.Button(
                label=leader,
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:leader-token:{game_number}:{token}:{leader}",
            )
            button.callback = self.choose_leader(leader)
            self.add_item(button)

    def choose_leader(self, leader: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message("Only the Rebel player can choose this.", ephemeral=True)
                return
            status = game["public_game_status"]["rebel leaders"].get(leader)
            if not isinstance(status, list):
                await interaction.response.send_message(
                    f"{leader} is no longer a Rebel leader — choose a different leader.",
                    ephemeral=True,
                )
                return
            if not add_leader_ring(status, f"+{self.token}token"):
                await interaction.response.send_message(
                    f"{leader} already has a ring. A leader can only have one ring — choose a different leader.",
                    ephemeral=True,
                )
                return
            remove_card(game, "rebel", self.card_id)
            save_games()
            save_game_data(game)
            await interaction.response.edit_message(
                content="Any immediate action cards?",
                view=RebelImmediateView(self.game_number),
            )
        return callback


class SawChoiceView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        yes = discord.ui.Button(
            label="Yes I like a challenge",
            style=discord.ButtonStyle.danger,
            custom_id=f"swreb:saw:{game_number}:yes",
        )
        no = discord.ui.Button(
            label="No, making the game harder doesn't seem fun",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:saw:{game_number}:no",
        )
        yes.callback = self.yes
        no.callback = self.no
        self.add_item(yes)
        self.add_item(no)

    async def yes(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message("Only the Rebel player can choose this.", ephemeral=True)
            return
        game["public_game_status"]["rebel leaders"]["Saw"] = []
        game["public_game_status"]["reputation"] = 15
        remove_card(game, "rebel", "rebel-extremist")
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(content="Any immediate action cards?", view=RebelImmediateView(self.game_number))

    async def no(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message("Only the Rebel player can choose this.", ephemeral=True)
            return
        remove_card(game, "rebel", "rebel-extremist")
        current = set(game["private_game_status"]["private-rebel"]["rebel_action_hand"])
        candidates = [
            card for card in load_cards("actions.json", "actions")
            if card.get("side") == "Rebel"
            and card.get("isStarting") is True
            and card["id"] not in current
        ]
        replacement = random.choice(candidates)
        game["private_game_status"]["private-rebel"]["rebel_action_hand"].append(replacement["id"])
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(content="Replacement Rebel action card drawn.", view=None)
        await post_action_cards(interaction.message.channel, [replacement], "Replacement action card")
        await prompt_empire_immediate(interaction)


async def finish_rebel_immediate(interaction: discord.Interaction) -> None:
    await interaction.response.edit_message(content="No immediate Rebel action card.", view=None)
    await prompt_empire_immediate(interaction)


async def prompt_empire_immediate(interaction: discord.Interaction) -> None:
    game = games["games"].get(str(interaction.message.id)) or game_for_channel(interaction.channel_id)
    if game is None:
        return
    game.setdefault("round_state", {})["active_side"] = "empire"
    save_games()
    save_game_data(game)
    empire_thread = interaction.guild.get_thread(game["thread_ids"]["empire"])
    if empire_thread is not None:
        await empire_thread.send(
            "Any immediate action cards?",
            view=EmpireImmediateView(game["number"]),
        )


class EmpireImmediateView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        no = discord.ui.Button(label="No", style=discord.ButtonStyle.secondary)
        motti = discord.ui.Button(
            label="Choose Motti",
            style=discord.ButtonStyle.primary,
            disabled=not card_in_hand(game, "empire", "early-promotion"),
        )
        no.callback = self.no
        motti.callback = self.motti
        self.add_item(no)
        self.add_item(motti)

    async def no(self, interaction: discord.Interaction) -> None:
        game = game_for_channel(interaction.channel_id)
        await interaction.response.edit_message(content="No immediate Imperial action card.", view=None)
        if game is not None:
            await announce_game_start(interaction, game)

    async def motti(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(
            content="Choose whether Motti and Tarkin sit together.",
            view=MottiChoiceView(self.game_number),
        )


class MottiChoiceView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        together = discord.ui.Button(label="Motti and Tarkin sitting in a tree", style=discord.ButtonStyle.primary)
        not_today = discord.ui.Button(label="Not today Motti", style=discord.ButtonStyle.secondary)
        together.callback = self.together
        not_today.callback = self.not_today
        self.add_item(together)
        self.add_item(not_today)

    async def not_today(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        remove_card(game, "empire", "early-promotion")
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(content="Motti was not recruited.", view=None)
        await announce_game_start(interaction, game)

    async def together(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        systems = [
            system for system in game["map_state"]["systems"]
            if system.get("current loyalty") == "IMPERIAL" or system.get("current subjugate")
        ]
        await interaction.response.edit_message(
            content="Choose an Imperial system for Motti and Tarkin.",
            view=MottiSystemView(self.game_number, systems),
        )


class MottiSystemView(discord.ui.View):
    def __init__(self, game_number: int, systems: list[dict[str, Any]]):
        super().__init__(timeout=None)
        self.game_number = game_number
        for system in systems:
            button = discord.ui.Button(label=system["name"], style=discord.ButtonStyle.primary)
            button.callback = self.choose(system["id"])
            self.add_item(button)

    def choose(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            system = next(item for item in game["map_state"]["systems"] if item["id"] == system_id)
            if not isinstance(system.get("imperial leaders"), dict):
                system["imperial leaders"] = {}
            system["imperial leaders"]["Motti"] = 1
            system["imperial leaders"]["Grand Moff Tarkin"] = 1
            remove_card(game, "empire", "early-promotion")
            save_games()
            save_game_data(game)
            await interaction.response.edit_message(content="Motti and Tarkin deployed.", view=None)
            await announce_game_start(interaction, game)
        return callback


async def announce_game_start(interaction: discord.Interaction, game: dict[str, Any]) -> None:
    game.setdefault("round_state", {})["active_side"] = "rebel"
    save_games()
    save_game_data(game)
    rebel_thread = interaction.guild.get_thread(game["thread_ids"]["rebel"])
    if rebel_thread is not None:
        await rebel_thread.send(
            "choose SECRET base location",
            view=SecretBaseGalaxyView(game["number"]),
        )


async def finish_game_start(interaction: discord.Interaction, game: dict[str, Any]) -> None:
    if interaction.guild is None:
        return
    rebel_thread = await get_game_thread(interaction.guild, game, "rebel")
    empire_thread = await get_game_thread(interaction.guild, game, "empire")
    rebel_hand, empire_hand = setup_missions(game)
    game["round_state"]["active_side"] = "rebel"
    game["round_state"]["phase"] = "action"
    game["round_state"]["assignment_completed_sides"] = []
    game["round_state"]["action_passed_sides"] = []
    game["round_state"]["draw_available"] = True
    game.setdefault("state", {})["phase"] = "assignment"
    save_game(game)
    if rebel_thread is not None:
        await post_mission_hand(rebel_thread, "Rebel", rebel_hand)
        await send_main_menu(rebel_thread, game)
    if empire_thread is not None:
        await post_mission_hand(empire_thread, "Imperial", empire_hand)
        await send_waiting(empire_thread, game, "empire")
    public_thread = interaction.guild.get_thread(game["thread_ids"]["public"])
    if public_thread is not None:
        await public_thread.send("Play game! Rebel assignment turn first!")


class MainMenuView(discord.ui.View):
    PHASE_OPTIONS = {
        "assignment": (
            "Assign Leader",
            "Play Action Card",
            "Show Game",
            "Adjust Game",
            "Assignment Complete",
        ),
        "action": (
            "Play Mission",
            "Activate System",
            "Show Game",
            "Adjust Game",
            "Roll Dice",
            "Enter Combat",
            "End Turn",
            "Pass",
        ),
    }

    def __init__(self, game_number: int, phase: str | None = None):
        super().__init__(timeout=None)
        self.game_number = game_number
        if phase is None:
            phase = game_phase(games["games"][str(game_number)])
        if phase not in self.PHASE_OPTIONS:
            phase = "action"
        self.phase = phase
        for option in self.PHASE_OPTIONS[phase]:
            button = discord.ui.Button(
                label=option,
                style=discord.ButtonStyle.primary,
                custom_id=(
                    f"swreb:main-menu:{game_number}:{phase}:"
                    f"{option.lower().replace(' ', '-')}"
                ),
            )
            button.callback = self.option_callback(option)
            self.add_item(button)

    def option_callback(self, option: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None:
                await interaction.response.send_message(
                    "This game is no longer available.", ephemeral=True
                )
                return
            if interaction.user.id not in {game.get("rebel_id"), game.get("empire_id")}:
                await interaction.response.send_message(
                    "Only the players in this game can use the main menu.",
                    ephemeral=True,
                )
                return
            if game_phase(game) != self.phase:
                await interaction.response.send_message(
                    f"This menu is out of date; the game is now in the "
                    f"{PHASE_LABELS[game_phase(game)]}.",
                    ephemeral=True,
                )
                return
            side = game_side_for_interaction(game, interaction)
            if side is None:
                await interaction.response.send_message(
                    "Use the menu from your private game thread.", ephemeral=True
                )
                return
            if option == "Show Game":
                await interaction.response.send_message(
                    show_game_hand(game, side),
                    ephemeral=True,
                )
                return
            if game.get("round_state", {}).get("active_side", "rebel") != side:
                await interaction.response.send_message(
                    "You are not the active player.", ephemeral=True
                )
                return
            if option == "Assign Leader":
                await begin_leader_assignment(interaction, game, side)
                return
            if option == "Assignment Complete":
                await complete_assignment(interaction, game, side)
                return
            if option == "End Turn":
                await end_action_turn(interaction, game, side)
                return
            if option == "Pass":
                await pass_action_phase(interaction, game, side)
                return
            await interaction.response.send_message(
                f"**{option}** is not implemented yet.",
                ephemeral=True,
            )
        return callback


def card_names(filename: str, key: str, card_ids: list[str]) -> list[str]:
    cards = {card["id"]: card for card in load_cards(filename, key)}
    return [cards[card_id]["name"] if card_id in cards else card_id for card_id in card_ids]


def show_game_hand(game: dict[str, Any], side: str) -> str:
    public = game["public_game_status"]
    private_key = "private-rebel" if side == "rebel" else "private-imperial"
    private = game["private_game_status"][private_key]
    if side == "rebel":
        missions = card_names("missions.json", "missions", private.get("rebel_mission_hand", []))
        objectives = card_names(
            "objectives.json", "objectives", private.get("rebel_objective_hand", [])
        )
        actions = card_names("actions.json", "actions", private.get("rebel_action_hand", []))
        side_lines = (
            f"Objectives: {', '.join(objectives) or 'none'}",
            f"Missions: {', '.join(missions) or 'none'}",
            f"Action cards: {', '.join(actions) or 'none'}",
            f"Rebel base probe: {private.get('rebel_base_probe') or 'not selected'}",
        )
    else:
        missions = card_names("missions.json", "missions", private.get("imperial_mission_hand", []))
        actions = card_names("actions.json", "actions", private.get("imperial_action_hand", []))
        probes = private.get("imperial_probe_hand", [])
        side_lines = (
            f"Missions: {', '.join(missions) or 'none'}",
            f"Action cards: {', '.join(actions) or 'none'}",
            f"Probe cards: {', '.join(probes) or 'none'}",
        )
    return "\n".join((
        f"Turn {public.get('turn_number', 1)} | Reputation {public.get('reputation', 14)}",
        f"Phase: {game_phase(game).title()}",
        f"Active side: {game.get('round_state', {}).get('active_side', 'rebel')}",
        *side_lines,
    ))


def leader_assignment_keys(side: str) -> tuple[str, str, str, str]:
    if side == "rebel":
        return (
            "rebel leaders",
            "assigned rebel leaders",
            "rebel_mission_hand",
            "rebel_mission_assigned",
        )
    return (
        "empire leaders",
        "assigned empire leaders",
        "imperial_mission_hand",
        "imperial_mission_assigned",
    )


def leader_is_unavailable(status: Any) -> bool:
    unavailable_markers = (
        "detained",
        "captured",
        "frozen",
        "discarded",
        "lured",
        "confronted",
        "assigned",
    )
    values = status if isinstance(status, list) else [status]
    return any(
        marker in str(value).casefold()
        for value in values
        for marker in unavailable_markers
    )


def assigned_leader_names(assignments: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for entries in assignments.values():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict) and isinstance(entry.get("leader"), str):
                names.add(entry["leader"])
            elif isinstance(entry, str):
                names.add(entry)
    return names


def leaders_on_map(game: dict[str, Any], side: str) -> set[str]:
    key = "rebel leaders" if side == "rebel" else "imperial leaders"
    names: set[str] = set()
    for system in game.get("map_state", {}).get("systems", []):
        placed = system.get(key)
        if isinstance(placed, dict):
            names.update(
                name for name, count in placed.items()
                if isinstance(count, (int, float)) and count > 0
            )
    return names


def available_leaders(
    game: dict[str, Any],
    side: str,
    mission_id: str,
) -> list[str]:
    pool_key, assigned_key, _, _ = leader_assignment_keys(side)
    pool = game["public_game_status"].setdefault(pool_key, {})
    assignments = game["public_game_status"].setdefault(assigned_key, {})
    if not isinstance(pool, dict) or not isinstance(assignments, dict):
        raise TypeError(f"{pool_key} and {assigned_key} must be objects")
    reserved = assigned_leader_names(assignments)
    reserved.update(leaders_on_map(game, side))
    return [
        name for name, status in pool.items()
        if not leader_is_unavailable(status)
        and name not in reserved
        # A lured Rebel leader waits for the end of the round to join the Empire.
        and not (side == "rebel" and LURE_RING in leader_rings(status))
    ]


async def validate_leader_assignment(
    interaction: discord.Interaction,
    game_number: int,
) -> tuple[dict[str, Any], str, dict[str, Any]] | None:
    game = games["games"].get(str(game_number))
    side = game_side_for_interaction(game, interaction) if game is not None else None
    assignment = game.get("round_state", {}).get("leader_assignment") if game else None
    if (
        game is None
        or side is None
        or interaction.channel_id != game["thread_ids"].get(side)
        or not isinstance(assignment, dict)
        or assignment.get("side") != side
    ):
        await interaction.response.send_message(
            "Only the assigned player can use this flow in their private game thread.",
            ephemeral=True,
        )
        return None
    return game, side, assignment


async def begin_leader_assignment(
    interaction: discord.Interaction,
    game: dict[str, Any],
    side: str,
) -> None:
    if interaction.channel_id != game["thread_ids"].get(side):
        await interaction.response.send_message(
            "Assign Leaders is only available in your private game thread.",
            ephemeral=True,
        )
        return
    round_state = game.setdefault("round_state", {})
    assignment = round_state.get("leader_assignment")
    if isinstance(assignment, dict):
        if assignment.get("side") != side:
            await interaction.response.send_message(
                "The other player's leader assignment is currently in progress.",
                ephemeral=True,
            )
            return
        if assignment.get("mission_id") and assignment.get("selected_leaders"):
            screen = assignment.get("screen")
            if screen == "assignment-actions":
                await interaction.response.edit_message(
                    content="Choose an assignment action.",
                    view=LeaderAssignmentActionsView(game["number"]),
                )
            elif screen == "leader-choice":
                back_target = assignment.get("leader_choice_back", "actions")
                await interaction.response.edit_message(
                    content="select leader to assign to mission",
                    view=LeaderChoiceView(game["number"], back_target),
                )
            else:
                await interaction.response.edit_message(
                    content="select mission",
                    view=LeaderMissionListView(game["number"]),
                )
            return
    else:
        assignment = {
            "side": side,
            "mission_id": None,
            "selected_leaders": [],
            "screen": "mission-list",
            "leader_choice_back": "missions",
        }
        round_state["leader_assignment"] = assignment
    assignment["screen"] = "mission-list"
    save_game(game)
    _, assigned_key, hand_key, mission_assigned_key = leader_assignment_keys(side)
    private_key = "private-rebel" if side == "rebel" else "private-imperial"
    assigned = game["public_game_status"].setdefault(assigned_key, {})
    private_status = game["private_game_status"][private_key]
    hand = private_status.get(hand_key, [])
    done = private_status.get(mission_assigned_key, [])
    message = (
        "select mission"
        if any(mission_id not in assigned and mission_id not in done for mission_id in hand)
        else "No unassigned missions are in your hand."
    )
    await interaction.response.edit_message(
        content=message,
        view=LeaderMissionListView(game["number"]),
    )


class LeaderMissionListView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        assignment = game.get("round_state", {}).get("leader_assignment") or {}
        side = assignment.get("side")
        if side not in {"rebel", "empire"}:
            return
        _, assigned_key, hand_key, mission_assigned_key = leader_assignment_keys(side)
        private_key = "private-rebel" if side == "rebel" else "private-imperial"
        private_status = game["private_game_status"][private_key]
        assigned = game["public_game_status"].setdefault(assigned_key, {})
        if not isinstance(assigned, dict):
            raise TypeError(f"{assigned_key} must be an object")
        unavailable_missions = set(assigned)
        unavailable_missions.update(private_status.get(mission_assigned_key, []))
        missions = [
            mission_id for mission_id in private_status.get(hand_key, [])
            if mission_id not in unavailable_missions
        ]
        mission_ids = {
            mission["id"] for mission in load_cards("missions.json", "missions")
        }
        for index, mission_id in enumerate(missions):
            if mission_id not in mission_ids:
                continue
            button = discord.ui.Button(
                label=mission_id[:80],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:assign-mission:{game_number}:{index}",
            )
            button.callback = self.select_mission(mission_id)
            self.add_item(button)
        back = discord.ui.Button(
            label="Go Back to main menu",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:assign-mission-back:{game_number}",
        )
        back.callback = self.go_back
        self.add_item(back)
        self.empty_message = "No unassigned missions are in your hand." if not missions else None

    def select_mission(self, mission_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await validate_leader_assignment(interaction, self.game_number)
            if result is None:
                return
            game, side, assignment = result
            _, assigned_key, hand_key, mission_assigned_key = leader_assignment_keys(side)
            private_key = "private-rebel" if side == "rebel" else "private-imperial"
            private_status = game["private_game_status"][private_key]
            if mission_id not in private_status.get(hand_key, []):
                await interaction.response.send_message(
                    "That mission is no longer in your hand.",
                    ephemeral=True,
                )
                return
            assigned = game["public_game_status"].setdefault(assigned_key, {})
            if (
                mission_id in assigned
                or mission_id in private_status.get(mission_assigned_key, [])
            ):
                await interaction.response.send_message(
                    "That mission already has an assignment.",
                    ephemeral=True,
                )
                return
            assignment["mission_id"] = mission_id
            assignment["selected_leaders"] = []
            assignment["screen"] = "leader-choice"
            assignment["leader_choice_back"] = "missions"
            save_game(game)
            leaders = available_leaders(game, side, mission_id)
            if not leaders:
                await interaction.response.edit_message(
                    content="No leaders are currently available for this mission.",
                    view=LeaderChoiceView(self.game_number, "missions"),
                )
                return
            await interaction.response.edit_message(
                content="select leader to assign to mission",
                view=LeaderChoiceView(self.game_number, "missions"),
            )
        return callback

    async def go_back(self, interaction: discord.Interaction) -> None:
        result = await validate_leader_assignment(interaction, self.game_number)
        if result is None:
            return
        game, _, _ = result
        game["round_state"]["leader_assignment"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=assignment_menu_text(),
            view=MainMenuView(self.game_number),
        )


class LeaderChoiceView(discord.ui.View):
    def __init__(self, game_number: int, back_target: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.back_target = back_target
        game = games["games"][str(game_number)]
        assignment = game.get("round_state", {}).get("leader_assignment") or {}
        mission_id = assignment.get("mission_id")
        side = assignment.get("side")
        leaders = (
            available_leaders(game, side, mission_id)
            if side in {"rebel", "empire"} and isinstance(mission_id, str)
            else []
        )
        for index, leader in enumerate(leaders):
            button = discord.ui.Button(
                label=leader[:80],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:assign-leader:{game_number}:{index}",
            )
            button.callback = self.select_leader(leader)
            self.add_item(button)
        back_label = "Go Back to mission list" if back_target == "missions" else "Go Back"
        back = discord.ui.Button(
            label=back_label,
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:assign-leader-back:{game_number}:{back_target}",
        )
        back.callback = self.go_back
        self.add_item(back)
        self.empty_message = "No leaders are currently available for this mission." if not leaders else None

    def select_leader(self, leader: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await validate_leader_assignment(interaction, self.game_number)
            if result is None:
                return
            game, side, assignment = result
            mission_id = assignment.get("mission_id")
            if not isinstance(mission_id, str):
                await interaction.response.send_message("Select a mission first.", ephemeral=True)
                return
            selected = assignment.setdefault("selected_leaders", [])
            if len(selected) >= 2:
                await interaction.response.send_message(
                    "A maximum of two leaders can be assigned to a mission.",
                    ephemeral=True,
                )
                return
            if leader in selected:
                await interaction.response.send_message(
                    "That leader is already assigned to this mission.",
                    ephemeral=True,
                )
                return
            pool_key, assigned_key, _, _ = leader_assignment_keys(side)
            pool = game["public_game_status"].setdefault(pool_key, {})
            assignments = game["public_game_status"].setdefault(assigned_key, {})
            if not isinstance(pool, dict) or not isinstance(assignments, dict):
                raise TypeError(f"{pool_key} and {assigned_key} must be objects")
            if leader not in available_leaders(game, side, mission_id):
                await interaction.response.send_message(
                    "That leader is no longer available.",
                    ephemeral=True,
                )
                return
            status = pool.pop(leader)
            entries = assignments.setdefault(mission_id, [])
            if not isinstance(entries, list):
                raise TypeError(f"Assignment for mission {mission_id!r} must be a list")
            entries.append({"leader": leader, "status": status})
            selected.append(leader)
            assignment["screen"] = "assignment-actions"
            assignment["leader_choice_back"] = self.back_target
            save_game(game)
            await interaction.response.edit_message(
                content=f"{leader} assigned to {mission_id}.",
                view=LeaderAssignmentActionsView(self.game_number),
                attachments=[assignment_board_file(game, side)],
            )
        return callback

    async def go_back(self, interaction: discord.Interaction) -> None:
        result = await validate_leader_assignment(interaction, self.game_number)
        if result is None:
            return
        game, _, assignment = result
        if self.back_target == "missions":
            assignment["mission_id"] = None
            assignment["selected_leaders"] = []
            assignment["screen"] = "mission-list"
            save_game(game)
            view: discord.ui.View = LeaderMissionListView(self.game_number)
            content = "select mission"
        else:
            assignment["screen"] = "assignment-actions"
            save_game(game)
            view = LeaderAssignmentActionsView(self.game_number)
            content = "Choose an assignment action."
        await interaction.response.edit_message(content=content, view=view)


class LeaderAssignmentActionsView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        assignment = game.get("round_state", {}).get("leader_assignment") or {}
        selected = assignment.get("selected_leaders", [])
        options = (
            (
                "done assigning this mission",
                self.done,
                discord.ButtonStyle.success,
                not selected,
                "done",
            ),
            (
                "assign second leader",
                self.assign_second,
                discord.ButtonStyle.primary,
                len(selected) >= 2,
                "second",
            ),
            (
                "go back/undo",
                self.undo,
                discord.ButtonStyle.secondary,
                not selected,
                "undo",
            ),
        )
        for label, callback, style, disabled, suffix in options:
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"swreb:assign-actions:{game_number}:{suffix}",
            )
            button.callback = callback
            self.add_item(button)

    async def validate(self, interaction: discord.Interaction):
        result = await validate_leader_assignment(interaction, self.game_number)
        if result is None:
            return None
        game, side, assignment = result
        if assignment.get("screen") != "assignment-actions":
            await interaction.response.send_message(
                "This assignment action is no longer active.",
                ephemeral=True,
            )
            return None
        return game, side, assignment

    async def assign_second(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, side, assignment = result
        mission_id = assignment.get("mission_id")
        selected = assignment.get("selected_leaders", [])
        if len(selected) >= 2:
            await interaction.response.send_message(
                "A maximum of two leaders can be assigned to a mission.",
                ephemeral=True,
            )
            return
        assignment["screen"] = "leader-choice"
        assignment["leader_choice_back"] = "actions"
        save_game(game)
        if not available_leaders(game, side, mission_id):
            assignment["screen"] = "assignment-actions"
            save_game(game)
            await interaction.response.edit_message(
                content="No additional leaders are currently available.",
                view=LeaderAssignmentActionsView(self.game_number),
            )
            return
        await interaction.response.edit_message(
            content="select leader to assign to mission",
            view=LeaderChoiceView(self.game_number, "actions"),
        )

    async def undo(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, side, assignment = result
        selected = assignment.get("selected_leaders", [])
        if not selected:
            await interaction.response.send_message(
                "There is no leader assignment to undo.",
                ephemeral=True,
            )
            return
        leader = selected.pop()
        mission_id = assignment.get("mission_id")
        pool_key, assigned_key, _, _ = leader_assignment_keys(side)
        pool = game["public_game_status"].setdefault(pool_key, {})
        assignments = game["public_game_status"].setdefault(assigned_key, {})
        entries = assignments.get(mission_id, [])
        entry = next(
            (
                value for value in entries
                if isinstance(value, dict) and value.get("leader") == leader
            ),
            None,
        )
        if entry is None:
            raise ValueError(f"Leader {leader!r} is missing from mission {mission_id!r}")
        entries.remove(entry)
        if not entries:
            assignments.pop(mission_id, None)
        pool[leader] = entry.get("status", [])
        assignment["screen"] = "leader-choice"
        assignment["leader_choice_back"] = "actions"
        save_game(game)
        await interaction.response.edit_message(
            content="select leader to assign to mission",
            view=LeaderChoiceView(self.game_number, "actions"),
            attachments=[assignment_board_file(game, side)],
        )

    async def done(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, side, assignment = result
        mission_id = assignment.get("mission_id")
        if not isinstance(mission_id, str) or not assignment.get("selected_leaders"):
            await interaction.response.send_message(
                "Assign at least one leader before completing this mission.",
                ephemeral=True,
            )
            return
        _, _, hand_key, mission_assigned_key = leader_assignment_keys(side)
        private_key = "private-rebel" if side == "rebel" else "private-imperial"
        private_status = game["private_game_status"][private_key]
        hand = private_status.setdefault(hand_key, [])
        if mission_id not in hand:
            await interaction.response.send_message(
                "That mission is no longer in your hand.",
                ephemeral=True,
            )
            return
        hand.remove(mission_id)
        assigned_missions = private_status.setdefault(mission_assigned_key, [])
        if mission_id not in assigned_missions:
            assigned_missions.append(mission_id)
        game["round_state"]["leader_assignment"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=assignment_menu_text(),
            view=MainMenuView(self.game_number),
            attachments=[assignment_board_file(game, side)],
        )


LEADERS_DIR = ROOT / "images" / "leaders"


def leader_image_path(name: str) -> Path | None:
    leader = next(
        (card for card in load_cards("leaders.json", "leaders") if card.get("name") == name),
        None,
    )
    if leader is None or not leader.get("image"):
        return None
    path = LEADERS_DIR / leader["image"]
    if path.exists():
        return path
    # Some leaders.json entries use a short file name; the image folder uses Leader<Side><Name>.png.
    side = "Rebel" if str(leader.get("side", "")).lower() == "rebel" else "Empire"
    stem = Path(leader["image"]).stem
    for name in (stem, stem.rstrip("0123456789")):
        candidate = LEADERS_DIR / f"Leader{side}{name}.png"
        if candidate.exists():
            return candidate
    return None


RINGS_DIR = ROOT / "images" / "rings"
# Token names stored on leaders (e.g. "+R2token") whose ring image has a different name.
RING_TOKEN_ALIASES = {
    "r2": "r2d2",
    "k2": "k2so",
    "bounty": "jabba",
    "millenniumfalcon": "falcon",
    "lure": "lureofthedarkside",
    "frozen": "carbonite",
}


CAPTURED_RING = "captured"
CARBONITE_RING = "carbonite"
# Status token for a frozen leader. Still contains "frozen", so the leader stays
# unavailable and stays put when leaders return home, the same as a captured one.
CARBONITE_TOKEN = "frozen"
LURE_RING = "lureofthedarkside"
# Deliberately does not contain "lured": that word marks a leader unavailable,
# and a lured leader must be usable by the Imperial player.
LURE_TOKEN = "+LureOfTheDarkSidetoken"


def ring_images() -> dict[str, Path]:
    return {
        re.sub(r"[^a-z0-9]", "", path.stem.lower()).removeprefix("ring"): path
        for path in RINGS_DIR.glob("*.png")
    }


def ring_key(token: Any) -> str | None:
    """The ring a status token stands for ("+R2token" -> "r2d2"), or None if it is not a ring."""
    if not isinstance(token, str):
        return None
    key = re.sub(r"[^a-z0-9]", "", token.lower()).removesuffix("token").removesuffix("ring")
    key = RING_TOKEN_ALIASES.get(key, key)
    return key if key in ring_images() else None


def leader_rings(status: Any) -> list[str]:
    """Ring keys on a leader.

    Lure and Carbonite outrank capture, which outranks any other ring, so a
    leader only ever shows one of them.
    """
    if not isinstance(status, list):
        return []
    keys: list[str] = []
    for token in status:
        key = ring_key(token)
        if key is not None and key not in keys:
            keys.append(key)
    for top in (LURE_RING, CARBONITE_RING, CAPTURED_RING):
        if top in keys:
            return [top]
    return keys


def add_leader_ring(status: list[Any], token: str) -> bool:
    """Put a ring token on a leader's status list. Leaders hold at most one ring.

    Returns False (and changes nothing) if the ring cannot go on this leader:
    - Ordinary rings need a leader with no ring.
    - The capture ring replaces whatever ring the leader had.
    - The Carbonite ring only goes on a captured leader, and replaces the capture ring.
    - The Lure of the Dark Side ring goes on a captured leader or one frozen in
      Carbonite, and replaces that ring. (Use lure_leader for Lure.)
    """
    key = ring_key(token)
    if key == LURE_RING:
        if leader_rings(status) not in ([CAPTURED_RING], [CARBONITE_RING]):
            return False
        status[:] = [value for value in status if ring_key(value) is None]
        status.append(token)
        return True
    if key == CARBONITE_RING:
        if leader_rings(status) != [CAPTURED_RING]:
            return False
        status[:] = [value for value in status if ring_key(value) is None]
        status.append(token)
        return True
    if key == CAPTURED_RING:
        if CARBONITE_RING in leader_rings(status):
            return False
        status[:] = [value for value in status if ring_key(value) is None]
        status.append(token)
        return True
    if leader_rings(status):
        return False
    status.append(token)
    return True


def transfer_leader_to_empire(game: dict[str, Any], leader: str) -> None:
    """Make a Rebel leader an Imperial leader for the rest of the game.

    The leader leaves every Rebel record (pool, mission assignments, map) and
    joins the Imperial pool wearing only the Lure of the Dark Side ring.
    """
    public = game["public_game_status"]
    public.setdefault("rebel leaders", {}).pop(leader, None)
    for entries in public.get("assigned rebel leaders", {}).values():
        if isinstance(entries, list):
            entries[:] = [
                entry for entry in entries
                if not (isinstance(entry, dict) and entry.get("leader") == leader)
            ]
    for system in game.get("map_state", {}).get("systems", []):
        rebel_here = system.get("rebel leaders")
        if isinstance(rebel_here, dict):
            rebel_here.pop(leader, None)
    public.setdefault("empire leaders", {})[leader] = [LURE_TOKEN]


def lure_leader(game: dict[str, Any], leader: str) -> bool:
    """Attach Lure of the Dark Side to a captured (or frozen) Rebel leader.

    The leader stays where they are for the rest of the round, unusable by the
    Rebel player; when leaders return at the end of the round,
    return_leaders_home sends them to the Imperial pool instead of the Rebel pool.

    Returns False (and changes nothing) unless the leader is a captured or
    frozen Rebel leader.
    """
    status = game["public_game_status"].get("rebel leaders", {}).get(leader)
    if not isinstance(status, list):
        return False
    return add_leader_ring(status, LURE_TOKEN)


def ring_image_paths(status: Any) -> list[Path]:
    """Ring images for a leader's status tokens, such as "+C3POtoken"."""
    images = ring_images()
    return [images[key] for key in leader_rings(status)]


ASSIGNMENT_THUMBNAIL_HEIGHT = 100
ASSIGNMENT_THUMBNAILS_PER_ROW = 8
RING_OVERLAY_WIDTH_RATIO = 0.7


def overlay_rings(image: Image.Image, ring_paths: list[Path]) -> None:
    """Paste ring badges into the top-right corner, stacking downward."""
    y = 0
    for ring_path in ring_paths:
        with Image.open(ring_path) as original:
            ring = original.convert("RGBA")
        width = max(1, round(image.width * RING_OVERLAY_WIDTH_RATIO))
        height = max(1, round(ring.height * width / ring.width))
        ring = ring.resize((width, height), Image.LANCZOS)
        if y + height > image.height:
            break
        image.alpha_composite(ring, (image.width - width, y))
        y += height


def make_thumbnail(path: Path, rings: list[Path] | None = None) -> Image.Image:
    """One card scaled to thumbnail height, with any ring badges drawn on it."""
    with Image.open(path) as original:
        image = original.convert("RGBA")
    width = max(1, round(image.width * ASSIGNMENT_THUMBNAIL_HEIGHT / image.height))
    thumb = image.resize((width, ASSIGNMENT_THUMBNAIL_HEIGHT), Image.LANCZOS)
    if rings:
        overlay_rings(thumb, rings)
    return thumb


def thumbnail_strip(paths: list[Path], overlays: list[list[Path]] | None = None) -> io.BytesIO:
    """Combine card images into one compact image of small thumbnails.

    Sending one small composite keeps Discord from enlarging each attachment
    into a large gallery tile. overlays[i] lists ring images drawn on paths[i].
    """
    thumbs = [
        make_thumbnail(path, overlays[index] if overlays and index < len(overlays) else [])
        for index, path in enumerate(paths)
    ]
    gap = 4
    rows = [
        thumbs[index:index + ASSIGNMENT_THUMBNAILS_PER_ROW]
        for index in range(0, len(thumbs), ASSIGNMENT_THUMBNAILS_PER_ROW)
    ]
    width = max(sum(thumb.width for thumb in row) + gap * (len(row) - 1) for row in rows)
    height = len(rows) * ASSIGNMENT_THUMBNAIL_HEIGHT + gap * (len(rows) - 1)
    sheet = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for row_index, row in enumerate(rows):
        x = 0
        y = row_index * (ASSIGNMENT_THUMBNAIL_HEIGHT + gap)
        for thumb in row:
            sheet.alpha_composite(thumb, (x, y))
            x += thumb.width + gap
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


# One assigned mission: (label, mission image, [(leader name, leader image, ring images)]).
AssignmentGroup = tuple[str, Path | None, list[tuple[str, Path | None, list[Path]]]]


def assignment_groups(assignments: Any, assigned_missions: Any) -> list[AssignmentGroup]:
    """Pair each assigned mission with the leaders assigned to it, in assignment order."""
    if not isinstance(assignments, dict):
        assignments = {}
    mission_ids = [mid for mid in assigned_missions if isinstance(mid, str)] if isinstance(
        assigned_missions, list
    ) else []
    # Leaders can sit on a key with no assigned-mission card (e.g. an action card); keep them.
    mission_ids += [mid for mid, entries in assignments.items() if entries and mid not in mission_ids]
    missions = {card["id"]: card for card in load_cards("missions.json", "missions")}
    groups: list[AssignmentGroup] = []
    for mission_id in mission_ids:
        mission = missions.get(mission_id)
        path = mission_image_path(mission) if mission is not None else None
        leaders = []
        entries = assignments.get(mission_id, [])
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("leader"), str):
                name = entry["leader"]
                leaders.append((name, leader_image_path(name), ring_image_paths(entry.get("status"))))
        groups.append((
            mission["name"] if mission else mission_id,
            path if path is not None and path.exists() else None,
            leaders,
        ))
    return groups


ASSIGNMENT_GROUP_GAP = 24
BOARD_BACKGROUND = (43, 45, 49, 255)
BOARD_TEXT = (235, 235, 235, 255)
BOARD_MUTED = (150, 150, 150, 255)
BOARD_PADDING = 10
BOARD_LABEL_HEIGHT = 24
BOARD_EMPTY_HEIGHT = 20
BOARD_ROW_SPACING = 12


def unassigned_missions(game: dict[str, Any], side: str) -> list[str]:
    """Missions in hand that have no leaders on them yet."""
    _, assigned_key, hand_key, mission_assigned_key = leader_assignment_keys(side)
    private_key = "private-rebel" if side == "rebel" else "private-imperial"
    private_status = game["private_game_status"][private_key]
    taken = set(game["public_game_status"].get(assigned_key, {}))
    taken.update(private_status.get(mission_assigned_key, []))
    return [mid for mid in private_status.get(hand_key, []) if mid not in taken]


def assignment_board_rows(
    game: dict[str, Any], side: str
) -> list[tuple[str, list[list[Image.Image]], int]]:
    """The board's rows as (label, tiles, gap between tiles); a tile is a run of thumbnails."""
    pool_key, assigned_key, _, mission_assigned_key = leader_assignment_keys(side)
    private_key = "private-rebel" if side == "rebel" else "private-imperial"
    public = game["public_game_status"]
    private_status = game["private_game_status"][private_key]
    missions = {card["id"]: card for card in load_cards("missions.json", "missions")}
    actions = {card["id"]: card for card in load_cards("actions.json", "actions")}

    mission_tiles = []
    for mission_id in unassigned_missions(game, side):
        path = mission_image_path(missions[mission_id]) if mission_id in missions else None
        if path is not None and path.exists():
            mission_tiles.append([make_thumbnail(path)])

    pool = public.get(pool_key, {})
    leader_tiles = []
    for name in available_leaders(game, side, ""):
        path = leader_image_path(name)
        if path is not None:
            leader_tiles.append([make_thumbnail(path, ring_image_paths(pool.get(name)))])

    assigned_tiles = []
    groups = assignment_groups(public.get(assigned_key, {}), private_status.get(mission_assigned_key, []))
    for _, mission_path, leaders in groups:
        tile = [make_thumbnail(mission_path)] if mission_path is not None else []
        tile += [make_thumbnail(path, rings) for _, path, rings in leaders if path is not None]
        if tile:
            assigned_tiles.append(tile)

    hand_key = "rebel_action_hand" if side == "rebel" else "imperial_action_hand"
    action_tiles = []
    for card_id in private_status.get(hand_key, []):
        path = action_image_path(actions[card_id]) if card_id in actions else None
        if path is not None:
            action_tiles.append([make_thumbnail(path)])

    return [
        ("Missions in hand", mission_tiles, 4),
        ("Available leaders", leader_tiles, 4),
        ("Assigned missions", assigned_tiles, ASSIGNMENT_GROUP_GAP),
        ("Action cards", action_tiles, 4),
    ]


def render_assignment_board(game: dict[str, Any], side: str) -> io.BytesIO:
    """One image: a labelled row each for missions, leaders, assignments and action cards."""
    return render_board_rows(assignment_board_rows(game, side))


LABEL_ONLY_ROW = -1  # tile gap meaning "this row is just its label line"


def render_board_rows(rows: list[tuple[str, list[list[Image.Image]], int]]) -> io.BytesIO:
    """Draw labelled rows of thumbnail tiles on a dark panel ("none" under an empty row,
    unless the row's gap is LABEL_ONLY_ROW)."""
    font = ImageFont.load_default(size=16)
    gap = 4

    def row_width(tiles: list[list[Image.Image]], tile_gap: int) -> int:
        widths = [sum(thumb.width for thumb in tile) + gap * (len(tile) - 1) for tile in tiles]
        return sum(widths) + max(0, tile_gap) * max(0, len(tiles) - 1)

    def content_height(tiles: list[list[Image.Image]], tile_gap: int) -> int:
        if tiles:
            return ASSIGNMENT_THUMBNAIL_HEIGHT
        return 0 if tile_gap == LABEL_ONLY_ROW else BOARD_EMPTY_HEIGHT

    width = max(320, max(row_width(tiles, tile_gap) for _, tiles, tile_gap in rows)) + 2 * BOARD_PADDING
    height = 2 * BOARD_PADDING + sum(
        BOARD_LABEL_HEIGHT + content_height(tiles, tile_gap) for _, tiles, tile_gap in rows
    ) + BOARD_ROW_SPACING * (len(rows) - 1)
    sheet = Image.new("RGBA", (width, height), BOARD_BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    y = BOARD_PADDING
    for label, tiles, tile_gap in rows:
        draw.text((BOARD_PADDING, y), label, fill=BOARD_TEXT, font=font)
        y += BOARD_LABEL_HEIGHT
        if not tiles and tile_gap != LABEL_ONLY_ROW:
            draw.text((BOARD_PADDING, y), "none", fill=BOARD_MUTED, font=font)
        x = BOARD_PADDING
        for tile in tiles:
            for thumb in tile:
                sheet.alpha_composite(thumb, (x, y))
                x += thumb.width + gap
            x += tile_gap - gap
        y += content_height(tiles, tile_gap) + BOARD_ROW_SPACING
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def assignment_board_file(game: dict[str, Any], side: str) -> discord.File:
    return discord.File(render_assignment_board(game, side), filename="assignment-board.png")


MISSION_CARD_BACKS = {
    "rebel": ROOT / "images" / "missions" / "MissionRebelCardBack.png",
    "empire": ROOT / "images" / "missions" / "MissionEmpireCardBack.png",
}


def objective_card_back(stage: Any) -> Path:
    return OBJECTIVES_DIR / f"ObjectiveCardBack{stage}.png"


def public_assignment_rows(
    game: dict[str, Any]
) -> tuple[list[tuple[str, list[list[Image.Image]], int]], list[str]]:
    """Rows and text lines for the public post-assignment summary.

    Missions are hidden information, so each assigned mission is shown as its
    card back (never its name), followed by the leaders assigned to it.
    """
    public = game["public_game_status"]
    objectives = {card["id"]: card for card in load_cards("objectives.json", "objectives")}
    rows: list[tuple[str, list[list[Image.Image]], int]] = []
    lines = ["**Assignment complete — public summary**"]
    for side in ("rebel", "empire"):
        label = SIDE_LABELS[side]
        pool_key, assigned_key, _, mission_assigned_key = leader_assignment_keys(side)
        private_key = "private-rebel" if side == "rebel" else "private-imperial"
        private_status = game["private_game_status"][private_key]
        pool = public.get(pool_key, {})

        leader_tiles = []
        for name in available_leaders(game, side, ""):
            path = leader_image_path(name)
            if path is not None:
                leader_tiles.append([make_thumbnail(path, ring_image_paths(pool.get(name)))])

        back = MISSION_CARD_BACKS[side]
        groups = assignment_groups(public.get(assigned_key, {}), private_status.get(mission_assigned_key, []))
        mission_tiles = []
        for _, _, leaders in groups:
            tile = [make_thumbnail(back)] if back.exists() else []
            tile += [make_thumbnail(path, rings) for _, path, rings in leaders if path is not None]
            if tile:
                mission_tiles.append(tile)

        hand_key = "rebel_action_hand" if side == "rebel" else "imperial_action_hand"
        action_count = len(private_status.get(hand_key, []))
        rows.append((f"{label} leaders available", leader_tiles, 4))
        rows.append((f"{label} missions (face down) with assigned leaders", mission_tiles, ASSIGNMENT_GROUP_GAP))
        summary = f"{label}: {plural(len(groups), 'mission')} assigned, {plural(action_count, 'action card')}"
        if side == "rebel":
            stages = sorted(
                objectives[card_id].get("stage", 1)
                for card_id in private_status.get("rebel_objective_hand", [])
                if card_id in objectives
            )
            objective_tiles = [
                [make_thumbnail(objective_card_back(stage))]
                for stage in stages
                if objective_card_back(stage).exists()
            ]
            rows.append((
                f"Rebel action cards: {action_count}  |  unscored objectives: {len(stages)}",
                objective_tiles,
                4,
            ))
            summary += f", {plural(len(stages), 'unscored objective')}"
            if stages:
                summary += " (level " + ", ".join(str(stage) for stage in stages) + ")"
        else:
            rows.append((f"Imperial action cards: {action_count}", [], LABEL_ONLY_ROW))
        lines.append(summary)
    return rows, lines


async def post_public_assignment_summary(guild: discord.Guild | None, game: dict[str, Any]) -> None:
    """After assignment: the updated map, then each side's leaders, face-down missions,
    action card count and (Rebel) unscored objectives, in the public thread."""
    if guild is None:
        return
    public_thread = await get_game_thread(guild, game, "public")
    if public_thread is None:
        return
    await publish_current_map(public_thread, game, "Map after assignment:")
    rows, lines = public_assignment_rows(game)
    await public_thread.send(
        "\n".join(lines),
        file=discord.File(render_board_rows(rows), filename="assignment-summary.png"),
    )


def assignment_menu_text() -> str:
    return f"**{PHASE_LABELS['assignment']} Main Menu**"


def side_for_thread(game: dict[str, Any], channel: Any) -> str | None:
    channel_id = getattr(channel, "id", None)
    thread_ids = game.get("thread_ids", {})
    if channel_id == thread_ids.get("rebel"):
        return "rebel"
    if channel_id == thread_ids.get("empire"):
        return "empire"
    return None


async def send_assignment_board(
    channel: discord.abc.Messageable, game: dict[str, Any], side: str, active: bool
) -> None:
    """Post this side's assignment board, deleting the one it replaces.

    The active player's board carries the assignment main menu, and every step
    of assigning leaders edits that same message, so each player only ever has
    one board in their thread.
    """
    board_ids = game.setdefault("round_state", {}).setdefault("assignment_board_ids", {})
    previous_id = board_ids.get(side)
    if previous_id and hasattr(channel, "fetch_message"):
        try:
            previous = await channel.fetch_message(previous_id)
            await previous.delete()
        except discord.HTTPException:
            pass
    if active:
        message = await channel.send(
            assignment_menu_text(),
            file=assignment_board_file(game, side),
            view=MainMenuView(game["number"], "assignment"),
        )
    else:
        message = await channel.send(
            f"**{PHASE_LABELS['assignment']}** — {waiting_message(side)}",
            file=assignment_board_file(game, side),
        )
    board_ids[side] = message.id
    save_game(game)


async def finalize_assignment_boards(guild: discord.Guild | None, game: dict[str, Any]) -> None:
    """When assignment ends, leave each board showing the final assignments, without buttons."""
    if guild is None:
        return
    board_ids = game.get("round_state", {}).get("assignment_board_ids", {})
    for side in ("rebel", "empire"):
        message_id = board_ids.get(side)
        thread = await get_game_thread(guild, game, side)
        if not message_id or thread is None:
            continue
        try:
            message = await thread.fetch_message(message_id)
            await message.edit(
                content=f"**{PHASE_LABELS['assignment']} complete** — final assignments",
                attachments=[assignment_board_file(game, side)],
                view=None,
            )
        except discord.HTTPException:
            pass


def waiting_message(side: str) -> str:
    return "waiting for opponent"


def other_side_of(side: str) -> str:
    return "empire" if side == "rebel" else "rebel"


async def hand_turn_to(
    guild: discord.Guild | None, game: dict[str, Any], active: str
) -> None:
    if guild is None:
        return
    active_thread = await get_game_thread(guild, game, active)
    waiting_thread = await get_game_thread(guild, game, other_side_of(active))
    if active_thread is not None:
        await send_main_menu(active_thread, game)
    if waiting_thread is not None:
        await send_waiting(waiting_thread, game, other_side_of(active))


async def send_waiting(thread: discord.abc.Messageable, game: dict[str, Any], side: str) -> None:
    """Tell the waiting player to wait; in assignment that is their (button-less) board."""
    if game_phase(game) == "assignment":
        await send_assignment_board(thread, game, side, active=False)
    else:
        await thread.send(waiting_message(side))


async def complete_assignment(
    interaction: discord.Interaction, game: dict[str, Any], side: str
) -> None:
    round_state = game.setdefault("round_state", {})
    if isinstance(round_state.get("leader_assignment"), dict):
        await interaction.response.send_message(
            "Finish or cancel the leader assignment in progress first.", ephemeral=True
        )
        return
    completed = round_state.setdefault("assignment_completed_sides", [])
    if side not in completed:
        completed.append(side)
    if {"rebel", "empire"}.issubset(completed):
        game["state"]["phase"] = "action"
        round_state.update({
            "assignment_completed_sides": [],
            "action_passed_sides": [],
            "active_side": "rebel",
            "phase": "action",
            "rapid_state": None,
        })
        save_game(game)
        await interaction.response.edit_message(
            content="Assignment complete. Action phase begins with the Rebels.",
            view=None,
        )
        if interaction.guild is not None:
            public_thread = await get_game_thread(interaction.guild, game, "public")
            if public_thread is not None:
                await public_thread.send(
                    f"Both players completed assignment.\n{phase_status_text(game)}"
                )
        await finalize_assignment_boards(interaction.guild, game)
        await post_public_assignment_summary(interaction.guild, game)
        await hand_turn_to(interaction.guild, game, "rebel")
        return
    next_side = other_side_of(side)
    round_state["active_side"] = next_side
    save_game(game)
    await interaction.response.edit_message(
        content=f"{side.title()} assignment complete. Waiting for {next_side} assignment.",
        view=None,
    )
    await hand_turn_to(interaction.guild, game, next_side)


async def end_action_turn(
    interaction: discord.Interaction, game: dict[str, Any], side: str
) -> None:
    round_state = game.setdefault("round_state", {})
    passed = round_state.setdefault("action_passed_sides", [])
    next_side = other_side_of(side)
    if next_side in passed:
        next_side = side
    round_state["active_side"] = next_side
    save_game(game)
    content = (
        f"Turn passed to {next_side}."
        if next_side != side
        else "Your opponent has passed; take your next turn."
    )
    await interaction.response.edit_message(content=content, view=None)
    await hand_turn_to(interaction.guild, game, next_side)


async def pass_action_phase(
    interaction: discord.Interaction, game: dict[str, Any], side: str
) -> None:
    round_state = game.setdefault("round_state", {})
    passed = round_state.setdefault("action_passed_sides", [])
    if side not in passed:
        passed.append(side)
    if {"rebel", "empire"}.issubset(passed):
        await interaction.response.edit_message(
            content="Both players passed. Status phase begins.", view=None
        )
        await begin_status_phase(interaction.guild, game)
        return
    next_side = other_side_of(side)
    round_state["active_side"] = next_side
    save_game(game)
    await interaction.response.edit_message(
        content=f"{side.title()} passed. Turn passed to {next_side}.", view=None
    )
    await hand_turn_to(interaction.guild, game, next_side)


async def begin_status_phase(guild: discord.Guild | None, game: dict[str, Any]) -> None:
    game["state"]["phase"] = "status"
    round_state = game.setdefault("round_state", {})
    round_state.update({
        "active_side": "rebel",
        "action_passed_sides": [],
        "end_round_initiator": "rebel",
        "end_round_confirmer": None,
        "rapid_state": None,
        "draw_available": True,
    })
    save_game(game)
    if guild is None:
        return
    public_thread = await get_game_thread(guild, game, "public")
    if public_thread is not None:
        await public_thread.send(f"Both players passed.\n{phase_status_text(game)}")
    await begin_rebel_rapid_prompt(guild, game)


async def pass_turn(
    interaction: discord.Interaction, game: dict[str, Any], side: str
) -> None:
    if game_phase(game) == "assignment":
        await complete_assignment(interaction, game, side)
    else:
        await end_action_turn(interaction, game, side)


async def request_end_round(
    interaction: discord.Interaction, game: dict[str, Any], side: str
) -> None:
    round_state = game.setdefault("round_state", {})
    if game_phase(game) != "action":
        await interaction.response.send_message(
            "The round can only end during the action phase.", ephemeral=True
        )
        return
    round_state.setdefault("active_side", "rebel")
    round_state.setdefault("phase", "action")
    if round_state.get("active_side", "rebel") != side:
        await interaction.response.send_message("Only the active player can end the round.", ephemeral=True)
        return
    if round_state.get("phase") != "action":
        await interaction.response.send_message("An end-of-round flow is already in progress.", ephemeral=True)
        return
    confirming_side = "empire" if side == "rebel" else "rebel"
    round_state["phase"] = "awaiting_end_round_confirmation"
    round_state["end_round_initiator"] = side
    round_state["end_round_confirmer"] = confirming_side
    save_game(game)
    await interaction.response.edit_message(content="End-of-round confirmation requested.", view=None)
    if interaction.guild is None:
        return
    confirm_thread = await get_game_thread(interaction.guild, game, confirming_side)
    if confirm_thread is not None:
        await confirm_thread.send(
            "confirm end of round?",
            view=EndRoundConfirmView(game["number"]),
        )
    initiator_thread = await get_game_thread(interaction.guild, game, side)
    if initiator_thread is not None:
        await initiator_thread.send("waiting for opponent")


async def begin_rebel_rapid_prompt(guild: discord.Guild, game: dict[str, Any]) -> None:
    round_state = game.setdefault("round_state", {})
    round_state["phase"] = "rebel_rapid_prompt"
    save_game(game)
    empire_thread = await get_game_thread(guild, game, "empire")
    rebel_thread = await get_game_thread(guild, game, "rebel")
    if empire_thread is not None:
        await empire_thread.send("waiting for opponent")
    if rebel_thread is not None:
        await rebel_thread.send("rapid?", view=RebelRapidPromptView(game["number"]))


async def begin_scoring_prompt(guild: discord.Guild, game: dict[str, Any]) -> None:
    round_state = game.setdefault("round_state", {})
    round_state["phase"] = "rebel_scoring_prompt"
    save_game(game)
    empire_thread = await get_game_thread(guild, game, "empire")
    rebel_thread = await get_game_thread(guild, game, "rebel")
    if empire_thread is not None:
        await empire_thread.send("waiting for opponent")
    if rebel_thread is not None:
        await rebel_thread.send("score objective?", view=RebelScoringPromptView(game["number"]))


class EndRoundConfirmView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        for label, callback, style in (
            ("yes", self.yes, discord.ButtonStyle.success),
            ("not yet", self.not_yet, discord.ButtonStyle.secondary),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"swreb:end-round-confirm:{game_number}:{label.replace(' ', '-')}",
            )
            button.callback = callback
            self.add_item(button)

    def get_pending_game(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or game.get("round_state", {}).get("phase") != "awaiting_end_round_confirmation"
            or game["round_state"].get("end_round_confirmer")
            != game_side_for_interaction(game, interaction)
        ):
            return None
        return game

    async def not_yet(self, interaction: discord.Interaction) -> None:
        game = self.get_pending_game(interaction)
        if game is None:
            await interaction.response.send_message("This confirmation is no longer active.", ephemeral=True)
            return
        side = game_side_for_interaction(game, interaction)
        initiator = game["round_state"]["end_round_initiator"]
        game["round_state"].update({
            "active_side": side,
            "phase": "action",
            "rapid_state": None,
            "draw_available": True,
            "end_round_initiator": None,
            "end_round_confirmer": None,
        })
        save_game(game)
        await interaction.response.edit_message(content="End of round postponed.", view=None)
        if interaction.guild is None or side is None:
            return
        own_thread = await get_game_thread(interaction.guild, game, side)
        other_thread = await get_game_thread(interaction.guild, game, initiator)
        if own_thread is not None:
            await send_main_menu(own_thread, game)
        if other_thread is not None:
            await other_thread.send(waiting_message(initiator))

    async def yes(self, interaction: discord.Interaction) -> None:
        game = self.get_pending_game(interaction)
        if game is None:
            await interaction.response.send_message("This confirmation is no longer active.", ephemeral=True)
            return
        if interaction.guild is None:
            await interaction.response.send_message("This action requires the game server.", ephemeral=True)
            return
        game["round_state"]["phase"] = "end_round_confirmed"
        game.setdefault("state", {})["phase"] = "status"
        save_game(game)
        await interaction.response.edit_message(content="End of round confirmed.", view=None)
        await begin_rebel_rapid_prompt(interaction.guild, game)


class RebelRapidPromptView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        yes = discord.ui.Button(
            label="yes",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:rebel-rapid:{game_number}:yes",
        )
        no = discord.ui.Button(
            label="no",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:rebel-rapid:{game_number}:no",
        )
        yes.callback = self.yes
        no.callback = self.no
        self.add_item(yes)
        self.add_item(no)

    async def choose(self, interaction: discord.Interaction, rapid: bool) -> None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or game.get("round_state", {}).get("phase") != "rebel_rapid_prompt"
        ):
            await interaction.response.send_message("Only the Rebel player can answer this active prompt.", ephemeral=True)
            return
        await interaction.response.edit_message(content=f"Rapid action: {'yes' if rapid else 'no'}.", view=None)
        if interaction.guild is None:
            return
        if not rapid:
            await begin_scoring_prompt(interaction.guild, game)
            return
        game["round_state"]["phase"] = "rebel_rapid_choice"
        save_game(game)
        rebel_thread = await get_game_thread(interaction.guild, game, "rebel")
        if rebel_thread is not None:
            await rebel_thread.send(
                "Choose a rapid action:",
                view=RebelRapidActionView(self.game_number),
            )

    async def yes(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, True)

    async def no(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, False)


class RebelRapidActionView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        for label, callback, custom in (
            ("move 5 units back to base", self.move_units, "move-five"),
            ("draw probes and move base", self.move_base, "move-base"),
        ):
            button = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:rapid-action:{game_number}:{custom}",
            )
            button.callback = callback
            self.add_item(button)

    def can_choose(self, interaction: discord.Interaction, game: dict[str, Any] | None) -> bool:
        return (
            game is not None
            and interaction.user.id == game.get("rebel_id")
            and game.get("round_state", {}).get("phase") == "rebel_rapid_choice"
        )

    async def move_units(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if not self.can_choose(interaction, game):
            await interaction.response.send_message("Only the Rebel player can choose this active rapid action.", ephemeral=True)
            return
        available = sum(
            sum(max(0, int(count)) for count in system.get("rebel units", {}).values())
            for system in game["map_state"]["systems"]
            if system["id"] != "rebel-base"
        )
        if available <= 0:
            await interaction.response.edit_message(
                content="There are no Rebel units outside the base; no units were moved.",
                view=None,
            )
            if interaction.guild is not None:
                await begin_scoring_prompt(interaction.guild, game)
            return
        target = min(5, available)
        game["round_state"]["phase"] = "rapid_move_five"
        game["round_state"]["rapid_state"] = {
            "type": "move-five",
            "selected_units": [],
            "page": 0,
            "selected_system_id": None,
            "target_count": target,
        }
        save_game(game)
        await interaction.response.edit_message(
            content=f"Select systems and units to move: up to {target} unit(s). Press Rapid Complete when finished.",
            view=MoveFiveSystemsView(self.game_number),
        )

    async def move_base(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if not self.can_choose(interaction, game):
            await interaction.response.send_message("Only the Rebel player can choose this active rapid action.", ephemeral=True)
            return
        deck = normalize_probe_deck(game["public_game_status"].get("probe_card_deck", []))
        if len(deck) < 4:
            await interaction.response.edit_message(
                content="Fewer than four probes remain; the base rapid action cannot be completed.",
                view=None,
            )
            if interaction.guild is not None:
                await begin_scoring_prompt(interaction.guild, game)
            return
        revealed = deck[:4]
        game["public_game_status"]["probe_card_deck"] = deck[4:]
        game["round_state"]["phase"] = "rapid_move_base"
        game["round_state"]["rapid_state"] = {
            "type": "move-base",
            "revealed_probes": revealed,
        }
        save_game(game)
        await interaction.response.edit_message(content="Four probe cards revealed.", view=None)
        if interaction.guild is None:
            return
        rebel_thread = await get_game_thread(interaction.guild, game, "rebel")
        if rebel_thread is not None:
            await reveal_base_probes(rebel_thread, game, revealed)


async def reveal_base_probes(
    channel: discord.abc.Messageable,
    game: dict[str, Any],
    probe_ids: list[str],
) -> None:
    for probe_id in probe_ids:
        system_id = probe_system_id(probe_id)
        system = next(item for item in load_systems() if item["id"] == system_id)
        image_path = system_image_path(system_id)
        content = f"Probe: **{probe_id}** — {system['name']}"
        if image_path.exists():
            await channel.send(
                content,
                file=discord.File(image_path, filename=image_path.name),
                view=ProbeBaseChoiceView(game["number"], probe_id),
            )
        else:
            await channel.send(content, view=ProbeBaseChoiceView(game["number"], probe_id))
    await channel.send(
        "Keep the current base?",
        view=ProbeBaseChoiceView(game["number"], "keep"),
    )


class ProbeBaseChoiceView(discord.ui.View):
    def __init__(self, game_number: int, probe_id: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.probe_id = probe_id
        if probe_id == "keep":
            label = "keep current base"
            custom_value = "keep"
            disabled = False
        else:
            game = games["games"][str(game_number)]
            system_id = probe_system_id(probe_id)
            target = next(
                system for system in game["map_state"]["systems"]
                if system["id"] == system_id
            )
            label = f"Choose {target['name']}"
            custom_value = probe_id
            disabled = (
                target.get("current loyalty") == "IMPERIAL"
                or any(int(count) > 0 for count in target.get("imperial units", {}).values())
            )
        button = discord.ui.Button(
            label=label[:80],
            style=discord.ButtonStyle.primary,
            disabled=disabled,
            custom_id=f"swreb:probe-base:{game_number}:{custom_value}",
        )
        button.callback = self.choose
        self.add_item(button)

    async def choose(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        round_state = game.get("round_state", {}) if game is not None else {}
        rapid = round_state.get("rapid_state") or {}
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or round_state.get("phase") != "rapid_move_base"
            or self.probe_id not in (rapid.get("revealed_probes", []) if self.probe_id != "keep" else ["keep"])
        ):
            await interaction.response.send_message("This probe choice is no longer active.", ephemeral=True)
            return
        deck = game["public_game_status"].setdefault("probe_card_deck", [])
        revealed = list(rapid["revealed_probes"])
        if self.probe_id == "keep":
            random.shuffle(revealed)
            deck.extend(revealed)
        else:
            selected_system_id = probe_system_id(self.probe_id)
            target = next(
                (system for system in game["map_state"]["systems"] if system["id"] == selected_system_id),
                None,
            )
            if target is None:
                await interaction.response.send_message("The selected system is not on this map.", ephemeral=True)
                return
            if target.get("current loyalty") == "IMPERIAL" or any(
                int(count) > 0 for count in target.get("imperial units", {}).values()
            ):
                await interaction.response.send_message(
                    "A system with Imperial loyalty or units cannot become the Rebel base.",
                    ephemeral=True,
                )
                return
            base = next(
                system for system in game["map_state"]["systems"] if system["id"] == "rebel-base"
            )
            base_units = base.setdefault("rebel units", {})
            target_units = target.setdefault("rebel units", {})
            for unit_name, count in base_units.items():
                target_units[unit_name] = target_units.get(unit_name, 0) + int(count)
            base["rebel units"] = {}
            private_rebel = game["private_game_status"]["private-rebel"]
            previous_probe = private_rebel.get("rebel_base_probe")
            if previous_probe:
                empire_hand = game["private_game_status"]["private-imperial"].setdefault(
                    "imperial_probe_hand", []
                )
                normalized_previous = normalize_probe_id(previous_probe)
                if normalized_previous not in empire_hand:
                    empire_hand.append(normalized_previous)
            private_rebel["rebel_base_probe"] = self.probe_id
            revealed.remove(self.probe_id)
            random.shuffle(revealed)
            deck.extend(revealed)
        round_state["rapid_state"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=(
                "Current base retained; remaining probes returned to the deck."
                if self.probe_id == "keep"
                else f"Rebel base moved to **{system_name(game, probe_system_id(self.probe_id))}**."
            ),
            view=None,
        )
        if interaction.guild is not None:
            await complete_rapid_action(interaction.guild, game)


def selected_unit_count(game: dict[str, Any]) -> int:
    rapid = game.get("round_state", {}).get("rapid_state") or {}
    return len(rapid.get("selected_units", []))


def move_five_target_count(game: dict[str, Any]) -> int:
    rapid = game.get("round_state", {}).get("rapid_state") or {}
    return int(rapid.get("target_count", 5))


def available_rebel_unit_count(system: dict[str, Any], unit_name: str, game: dict[str, Any]) -> int:
    count = int(system.get("rebel units", {}).get(unit_name, 0))
    rapid = game.get("round_state", {}).get("rapid_state") or {}
    already_selected = sum(
        1 for choice in rapid.get("selected_units", [])
        if choice["system_id"] == system["id"] and choice["unit_name"] == unit_name
    )
    return count - already_selected


class MoveFiveSystemsView(discord.ui.View):
    PAGE_SIZE = 20

    def __init__(self, game_number: int, page: int = 0):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.page = page
        game = games["games"][str(game_number)]
        systems = [
            system for system in game["map_state"]["systems"]
            if system["id"] != "rebel-base"
            and any(
                available_rebel_unit_count(system, unit, game) > 0
                for unit in system.get("rebel units", {})
            )
        ]
        total_pages = max(1, (len(systems) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = min(page, total_pages - 1)
        start = self.page * self.PAGE_SIZE
        if selected_unit_count(game) < move_five_target_count(game):
            for system in systems[start:start + self.PAGE_SIZE]:
                button = discord.ui.Button(
                    label=system["name"][:80],
                    style=discord.ButtonStyle.primary,
                    custom_id=(
                        f"swreb:move-five-system:{game_number}:{self.page}:{system['id']}"
                    ),
                )
                button.callback = self.select_system(system["id"])
                self.add_item(button)
        if self.page > 0:
            previous = discord.ui.Button(
                label="Previous systems",
                style=discord.ButtonStyle.secondary,
                custom_id=f"swreb:move-five-page:{game_number}:{self.page - 1}",
            )
            previous.callback = self.previous
            self.add_item(previous)
        if self.page + 1 < total_pages:
            following = discord.ui.Button(
                label="More systems",
                style=discord.ButtonStyle.secondary,
                custom_id=f"swreb:move-five-page:{game_number}:{self.page + 1}",
            )
            following.callback = self.following
            self.add_item(following)
        done = discord.ui.Button(
            label=f"Rapid Complete ({selected_unit_count(game)}/{move_five_target_count(game)})",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:move-five-done:{game_number}",
        )
        done.callback = self.done
        self.add_item(done)

    async def validate(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or game.get("round_state", {}).get("phase") != "rapid_move_five"
        ):
            await interaction.response.send_message("This rapid action is no longer active.", ephemeral=True)
            return None
        return game

    def select_system(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = await self.validate(interaction)
            if game is None:
                return
            target = move_five_target_count(game)
            if selected_unit_count(game) >= target:
                await interaction.response.send_message(
                    f"{target} unit(s) are selected; choose Rapid Complete.", ephemeral=True
                )
                return
            system = next(
                (item for item in game["map_state"]["systems"] if item["id"] == system_id),
                None,
            )
            if system is None:
                await interaction.response.send_message("That system is no longer available.", ephemeral=True)
                return
            rapid = game["round_state"]["rapid_state"]
            rapid["selected_system_id"] = system_id
            rapid["page"] = self.page
            save_game(game)
            await interaction.response.edit_message(
                content=f"Select one unit at **{system['name']}** to move.",
                view=MoveFiveUnitsView(self.game_number, system_id, self.page),
            )
        return callback

    async def previous(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        game["round_state"]["rapid_state"]["page"] = self.page - 1
        save_game(game)
        await interaction.response.edit_message(
            content=f"Select systems and units to move. {selected_unit_count(game)}/{move_five_target_count(game)} selected.",
            view=MoveFiveSystemsView(self.game_number, self.page - 1),
        )

    async def following(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        game["round_state"]["rapid_state"]["page"] = self.page + 1
        save_game(game)
        await interaction.response.edit_message(
            content=f"Select systems and units to move. {selected_unit_count(game)}/{move_five_target_count(game)} selected.",
            view=MoveFiveSystemsView(self.game_number, self.page + 1),
        )

    async def done(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        target = move_five_target_count(game)
        rapid = game["round_state"].get("rapid_state") or {}
        selected = rapid.get("selected_units", [])
        if len(selected) > target:
            await interaction.response.send_message(
                f"At most {target} unit(s) can be moved.", ephemeral=True
            )
            return
        systems = {system["id"]: system for system in game["map_state"]["systems"]}
        selected_counts: dict[tuple[str, str], int] = {}
        for choice in selected:
            source = systems.get(choice["system_id"])
            key = (choice["system_id"], choice["unit_name"])
            selected_counts[key] = selected_counts.get(key, 0) + 1
            if (
                source is None
                or int(source.get("rebel units", {}).get(choice["unit_name"], 0))
                < selected_counts[key]
            ):
                await interaction.response.send_message(
                    "A selected unit is no longer available; no units were moved.",
                    ephemeral=True,
                )
                return
        base = systems["rebel-base"]
        base_units = base.setdefault("rebel units", {})
        for choice in selected:
            source_units = systems[choice["system_id"]]["rebel units"]
            source_units[choice["unit_name"]] -= 1
            if source_units[choice["unit_name"]] == 0:
                del source_units[choice["unit_name"]]
            base_units[choice["unit_name"]] = base_units.get(choice["unit_name"], 0) + 1
        game["round_state"]["rapid_state"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=f"{len(selected)} Rebel unit(s) moved to the base.", view=None
        )
        if interaction.guild is not None:
            await complete_rapid_action(interaction.guild, game)


class MoveFiveUnitsView(discord.ui.View):
    def __init__(self, game_number: int, system_id: str, page: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.system_id = system_id
        self.page = page
        game = games["games"][str(game_number)]
        system = next(item for item in game["map_state"]["systems"] if item["id"] == system_id)
        target = move_five_target_count(game)
        for unit_name in system.get("rebel units", {}):
            available = available_rebel_unit_count(system, unit_name, game)
            if available <= 0 or selected_unit_count(game) >= target:
                continue
            button = discord.ui.Button(
                label=f"Move 1 {unit_name} ({available})",
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:move-five-unit:{game_number}:{system_id}:{unit_name}",
            )
            button.callback = self.move_unit(unit_name)
            self.add_item(button)
        back = discord.ui.Button(
            label="Go Back",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:move-five-back:{game_number}:{system_id}",
        )
        back.callback = self.go_back
        done = discord.ui.Button(
            label=f"Rapid Complete ({selected_unit_count(game)}/{target})",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:move-five-unit-done:{game_number}",
        )
        done.callback = self.done
        self.add_item(back)
        self.add_item(done)

    async def validate(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or game.get("round_state", {}).get("phase") != "rapid_move_five"
        ):
            await interaction.response.send_message("This rapid action is no longer active.", ephemeral=True)
            return None
        return game

    def move_unit(self, unit_name: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = await self.validate(interaction)
            if game is None:
                return
            system = next(
                item for item in game["map_state"]["systems"] if item["id"] == self.system_id
            )
            if available_rebel_unit_count(system, unit_name, game) <= 0:
                await interaction.response.send_message("That unit is no longer available.", ephemeral=True)
                return
            rapid = game["round_state"]["rapid_state"]
            target = move_five_target_count(game)
            if len(rapid["selected_units"]) >= target:
                await interaction.response.send_message(f"{target} unit(s) are already selected.", ephemeral=True)
                return
            rapid["selected_units"].append({
                "system_id": self.system_id,
                "unit_name": unit_name,
            })
            rapid["selected_system_id"] = None
            rapid["page"] = self.page
            save_game(game)
            await interaction.response.edit_message(
                content=(
                    f"Selected one {unit_name} from **{system['name']}**. "
                    f"{selected_unit_count(game)}/{target} selected."
                ),
                view=MoveFiveSystemsView(self.game_number, self.page),
            )
        return callback

    async def go_back(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        game["round_state"]["rapid_state"]["selected_system_id"] = None
        game["round_state"]["rapid_state"]["page"] = self.page
        save_game(game)
        await interaction.response.edit_message(
            content=f"Select systems and units to move. {selected_unit_count(game)}/{move_five_target_count(game)} selected.",
            view=MoveFiveSystemsView(self.game_number, self.page),
        )

    async def done(self, interaction: discord.Interaction) -> None:
        await MoveFiveSystemsView(self.game_number, self.page).done(interaction)


async def complete_rapid_action(guild: discord.Guild, game: dict[str, Any]) -> None:
    rebel_thread = await get_game_thread(guild, game, "rebel")
    public_thread = await get_game_thread(guild, game, "public")
    if public_thread is not None:
        await publish_current_map(public_thread, game, "Updated map after rapid action:")
    if rebel_thread is not None:
        await rebel_thread.send("rapid complete")
    await begin_scoring_prompt(guild, game)


class RebelScoringPromptView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        yes = discord.ui.Button(
            label="yes",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:score-objective:{game_number}:yes",
        )
        no = discord.ui.Button(
            label="no",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:score-objective:{game_number}:no",
        )
        yes.callback = self.yes
        no.callback = self.no
        self.add_item(yes)
        self.add_item(no)

    async def choose(self, interaction: discord.Interaction, score: bool) -> None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or game.get("round_state", {}).get("phase") != "rebel_scoring_prompt"
        ):
            await interaction.response.send_message("Only the Rebel player can answer this active prompt.", ephemeral=True)
            return
        await interaction.response.edit_message(content=f"Score objective: {'yes' if score else 'no'}.", view=None)
        if interaction.guild is None:
            return
        if score:
            rebel_thread = await get_game_thread(interaction.guild, game, "rebel")
            if rebel_thread is not None:
                game["round_state"]["phase"] = "rebel_scoring"
                game["round_state"]["objective_page"] = 0
                game["round_state"]["objectives_scored_this_phase"] = 0
                save_game(game)
                await rebel_thread.send(
                    "Choose an objective to score, or No Scoring.",
                    view=ObjectiveScoringView(self.game_number, 0),
                )
        else:
            await finish_scoring(interaction.guild, game)

    async def yes(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, True)

    async def no(self, interaction: discord.Interaction) -> None:
        await self.choose(interaction, False)


class ObjectiveScoringView(discord.ui.View):
    PAGE_SIZE = 20

    def __init__(self, game_number: int, page: int = 0):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.page = page
        game = games["games"][str(game_number)]
        hand = game["private_game_status"]["private-rebel"].get("rebel_objective_hand", [])
        cards = {card["id"]: card for card in load_cards("objectives.json", "objectives")}
        choices = [card_id for card_id in hand if card_id in cards]
        page_count = max(1, (len(choices) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = min(page, page_count - 1)
        page_choices = choices[self.page * self.PAGE_SIZE:(self.page + 1) * self.PAGE_SIZE]
        for card_id in page_choices:
            button = discord.ui.Button(
                label=cards[card_id]["name"][:80],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:objective-choice:{game_number}:{self.page}:{card_id}",
            )
            button.callback = self.score_selected(card_id)
            self.add_item(button)
        if self.page > 0:
            previous = discord.ui.Button(
                label="Previous",
                style=discord.ButtonStyle.secondary,
                custom_id=f"swreb:objective-page:{game_number}:{self.page - 1}",
            )
            previous.callback = self.previous
            self.add_item(previous)
        if self.page + 1 < page_count:
            following = discord.ui.Button(
                label="More",
                style=discord.ButtonStyle.secondary,
                custom_id=f"swreb:objective-page:{game_number}:{self.page + 1}",
            )
            following.callback = self.following
            self.add_item(following)
        scored_so_far = int(game.get("round_state", {}).get("objectives_scored_this_phase", 0) or 0)
        done = discord.ui.Button(
            label="Done" if scored_so_far > 0 else "No Scoring",
            style=discord.ButtonStyle.success,
            custom_id=f"swreb:objective-done:{game_number}",
        )
        done.callback = self.done
        self.add_item(done)

    async def validate(self, interaction: discord.Interaction) -> dict[str, Any] | None:
        game = games["games"].get(str(self.game_number))
        if (
            game is None
            or interaction.user.id != game.get("rebel_id")
            or game.get("round_state", {}).get("phase") != "rebel_scoring"
        ):
            await interaction.response.send_message("This scoring prompt is no longer active.", ephemeral=True)
            return None
        return game

    def score_selected(self, card_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = await self.validate(interaction)
            if game is None:
                return
            hand = game["private_game_status"]["private-rebel"].get("rebel_objective_hand", [])
            if card_id not in hand:
                await interaction.response.send_message("That objective is no longer in your hand.", ephemeral=True)
                return
            hand.remove(card_id)
            game["public_game_status"].setdefault("scored_objectives", []).append(card_id)
            game["public_game_status"]["reputation"] = int(
                game["public_game_status"].get("reputation", 14)
            ) + 1
            game["round_state"]["objective_page"] = self.page
            game["round_state"]["objectives_scored_this_phase"] = int(
                game["round_state"].get("objectives_scored_this_phase", 0) or 0
            ) + 1
            save_game(game)
            await interaction.response.defer()
            if interaction.guild is not None:
                public_thread = await get_game_thread(interaction.guild, game, "public")
                if public_thread is not None:
                    await publish_current_map(public_thread, game, "Updated map after Rebel objective scoring:")
            await interaction.edit_original_response(
                content=f"Scored **{card_names('objectives.json', 'objectives', [card_id])[0]}**.",
                view=ObjectiveScoringView(self.game_number, self.page),
            )
        return callback

    async def previous(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        game["round_state"]["objective_page"] = max(0, self.page - 1)
        save_game(game)
        await interaction.response.edit_message(
            content="Choose an objective to score, or No Scoring.",
            view=ObjectiveScoringView(self.game_number, self.page - 1),
        )

    async def following(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        game["round_state"]["objective_page"] = self.page + 1
        save_game(game)
        await interaction.response.edit_message(
            content="Choose an objective to score, or No Scoring.",
            view=ObjectiveScoringView(self.game_number, self.page + 1),
        )

    async def done(self, interaction: discord.Interaction) -> None:
        game = await self.validate(interaction)
        if game is None:
            return
        if interaction.guild is None:
            await interaction.response.send_message("This action requires the game server.", ephemeral=True)
            return
        game["round_state"]["objectives_scored_this_phase"] = None
        await interaction.response.edit_message(content="Rebel scoring phase done.", view=None)
        await finish_scoring(interaction.guild, game)


def return_leaders_home(game: dict[str, Any]) -> None:
    public = game["public_game_status"]
    rebel_leaders = public.setdefault("rebel leaders", {})
    empire_leaders = public.setdefault("empire leaders", {})
    rebel_keep = {"detained", "captured", "frozen", "discarded", "lured"}
    empire_keep = {"confronted", "discarded"}
    lured_rebels: set[str] = set()

    def statuses_for(leader: str, side_leaders: dict[str, Any]) -> list[str]:
        value = side_leaders.get(leader, [])
        if isinstance(value, list):
            return [str(status).casefold() for status in value]
        if isinstance(value, str):
            return [value.casefold()]
        return []

    for leader in list(rebel_leaders):
        statuses = statuses_for(leader, rebel_leaders)
        if any("lured" in status for status in statuses) or LURE_RING in leader_rings(
            rebel_leaders.get(leader)
        ):
            # A lured leader (e.g. a hand-set "lured" status) becomes a usable Imperial leader.
            lured_rebels.add(leader)
            transfer_leader_to_empire(game, leader)

    restricted_rebels = {
        leader for leader in rebel_leaders
        if any(word in status for status in statuses_for(leader, rebel_leaders) for word in rebel_keep)
    }
    restricted_empire = {
        leader for leader in empire_leaders
        if any(word in status for status in statuses_for(leader, empire_leaders) for word in empire_keep)
    }
    for system in game["map_state"]["systems"]:
        rebel_here = system.get("rebel leaders")
        if isinstance(rebel_here, dict):
            for leader in rebel_here:
                if leader not in restricted_rebels:
                    target = empire_leaders if leader in lured_rebels else rebel_leaders
                    target.setdefault(leader, [])
            system["rebel leaders"] = {
                leader: count for leader, count in rebel_here.items()
                if leader in restricted_rebels
            }
        elif isinstance(rebel_here, int):
            system["rebel leaders"] = min(rebel_here, len(restricted_rebels))
        empire_here = system.get("imperial leaders")
        if isinstance(empire_here, dict):
            for leader in empire_here:
                if leader not in restricted_empire:
                    empire_leaders.setdefault(leader, [])
            system["imperial leaders"] = {
                leader: count for leader, count in empire_here.items()
                if leader in restricted_empire
            }
        elif isinstance(empire_here, int):
            system["imperial leaders"] = min(empire_here, len(restricted_empire))


def return_assigned_leaders_and_missions(game: dict[str, Any]) -> None:
    """Status phase cleanup: assigned leaders go back to their side's leader pool
    (keeping their statuses); assigned non-starting missions are discarded and
    assigned starting missions return to hand."""
    public = game["public_game_status"]
    missions = {card["id"]: card for card in load_cards("missions.json", "missions")}
    for side, private_key, discard_key in (
        ("rebel", "private-rebel", "rebel_mission_discard"),
        ("empire", "private-imperial", "empire_mission_discard"),
    ):
        pool_key, assigned_key, hand_key, mission_assigned_key = leader_assignment_keys(side)
        pool = public.setdefault(pool_key, {})
        assignments = public.get(assigned_key, {})
        if not isinstance(pool, dict) or not isinstance(assignments, dict):
            raise TypeError(f"{pool_key} and {assigned_key} must be objects")
        for entries in assignments.values():
            for entry in entries if isinstance(entries, list) else []:
                if not isinstance(entry, dict) or not isinstance(entry.get("leader"), str):
                    continue
                status = entry.get("status", [])
                status = status if isinstance(status, list) else [status]
                current = pool.setdefault(entry["leader"], [])
                for value in status:
                    if value not in current:
                        current.append(value)
        public[assigned_key] = {}

        private = game["private_game_status"][private_key]
        hand = private.setdefault(hand_key, [])
        discard = private.setdefault(discard_key, [])
        for mission_id in private.get(mission_assigned_key, []):
            if missions.get(mission_id, {}).get("isStarting") is True:
                if mission_id not in hand:
                    hand.append(mission_id)
            elif mission_id not in discard:
                discard.append(mission_id)
        private[mission_assigned_key] = []


async def finish_scoring(guild: discord.Guild, game: dict[str, Any]) -> None:
    return_leaders_home(game)
    return_assigned_leaders_and_missions(game)
    round_state = game.setdefault("round_state", {})
    initiator = round_state.get("end_round_initiator") or round_state.get("active_side", "rebel")
    other_side = "empire" if initiator == "rebel" else "rebel"
    round_state.update({
        "active_side": initiator,
        "phase": "action",
        "rapid_state": None,
        "objective_page": None,
        "objectives_scored_this_phase": None,
        "end_round_initiator": None,
        "end_round_confirmer": None,
        "draw_available": True,
    })
    game.setdefault("state", {})["phase"] = "status"
    save_game(game)
    public_thread = await get_game_thread(guild, game, "public")
    if public_thread is not None:
        await public_thread.send("rebel scoring phase done, retrieving leaders and returning missions")
        await post_draw_button(public_thread, game)


class DrawCardsView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        button = discord.ui.Button(
            label="Draw probes/obj/missions",
            style=discord.ButtonStyle.primary,
            custom_id=f"swreb:draw-cards:{game_number}",
        )
        button.callback = self.draw
        self.add_item(button)

    async def draw(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        side = game_side_for_user(game, interaction.user.id) if game is not None else None
        if game is None or side is None:
            await interaction.response.send_message("Only a player in this game can draw cards.", ephemeral=True)
            return
        round_state = game.setdefault("round_state", {})
        if game_phase(game) != "status":
            await interaction.response.send_message(
                "Cards can only be drawn during the status phase.", ephemeral=True
            )
            return
        if not round_state.get("draw_available", True):
            await interaction.response.send_message("The draw action has already been used this turn.", ephemeral=True)
            return
        if interaction.guild is None:
            await interaction.response.send_message("This action requires the game server.", ephemeral=True)
            return
        await interaction.response.defer()
        round_state["draw_available"] = False
        round_state["draw_message_id"] = None
        warnings: list[str] = []
        public = game["public_game_status"]
        rebel_private = game["private_game_status"]["private-rebel"]
        empire_private = game["private_game_status"]["private-imperial"]

        objectives = {card["id"]: card for card in load_cards("objectives.json", "objectives")}
        objective_deck = public.setdefault("objective_card_deck", [])
        drawn_objective = objectives.get(objective_deck.pop(0)) if objective_deck else None
        if drawn_objective is None:
            warnings.append("Objective deck is empty; no objective was drawn.")
        elif drawn_objective["id"] not in rebel_private.setdefault("rebel_objective_hand", []):
            rebel_private["rebel_objective_hand"].append(drawn_objective["id"])

        probes = {card["id"]: card for card in probe_cards()}
        probe_deck = normalize_probe_deck(public.setdefault("probe_card_deck", []))
        drawn_probes = probe_deck[:2]
        public["probe_card_deck"] = probe_deck[len(drawn_probes):]
        if len(drawn_probes) < 2:
            warnings.append(f"Probe deck exhausted; drew {len(drawn_probes)} of 2 probe cards.")
        imperial_probe_hand = empire_private.setdefault("imperial_probe_hand", [])
        for probe_id in drawn_probes:
            if probe_id not in imperial_probe_hand:
                imperial_probe_hand.append(probe_id)

        missions = {card["id"]: card for card in load_cards("missions.json", "missions")}
        drawn_missions: dict[str, list[dict[str, Any]]] = {"rebel": [], "empire": []}
        for side_name, deck_key, hand_key, private_section in (
            ("rebel", "rebel_mission_card_deck", "rebel_mission_hand", rebel_private),
            ("empire", "imperial_mission_card_deck", "imperial_mission_hand", empire_private),
        ):
            deck = public.setdefault(deck_key, [])
            hand = private_section.setdefault(hand_key, [])
            available = min(2, len(deck))
            if available < 2:
                warnings.append(
                    f"{side_name.title()} mission deck exhausted; drew {available} of 2 mission cards."
                )
            for _ in range(available):
                mission_id = deck.pop(0)
                mission = missions[mission_id]
                if mission.get("isStarting") is True:
                    warnings.append(
                        f"Skipped duplicate starting mission {mission_id} from the {side_name.title()} deck."
                    )
                elif mission_id not in hand:
                    hand.append(mission_id)
                    drawn_missions[side_name].append(mission)
        public["turn_number"] = turn_number(game) + 1
        round_state["phase"] = "post_draw"
        save_game(game)

        rebel_thread = await get_game_thread(interaction.guild, game, "rebel")
        empire_thread = await get_game_thread(interaction.guild, game, "empire")
        public_thread = await get_game_thread(interaction.guild, game, "public")
        if drawn_objective is not None and rebel_thread is not None:
            image_path = objective_image_path(drawn_objective)
            content = (
                f"New objective: **{drawn_objective['id']} — {drawn_objective['name']}**\n"
                f"{drawn_objective['rulesText']}"
            )
            if image_path.exists():
                await rebel_thread.send(
                    content,
                    file=discord.File(image_path, filename=image_path.name),
                )
            else:
                await rebel_thread.send(content)
        for probe_id in drawn_probes:
            probe = probes[probe_id]
            system_id = probe["systemId"]
            image_path = system_image_path(system_id)
            content = f"New probe: **{probe_id} — {probe['systemName']}**"
            if empire_thread is not None:
                if image_path.exists():
                    await empire_thread.send(
                        content,
                        file=discord.File(image_path, filename=image_path.name),
                    )
                else:
                    await empire_thread.send(content)
        if rebel_thread is not None:
            await post_mission_hand(rebel_thread, "Rebel", drawn_missions["rebel"])
        if empire_thread is not None:
            await post_mission_hand(empire_thread, "Imperial", drawn_missions["empire"])
        if public_thread is not None:
            await publish_current_map(public_thread, game, "Current map after draw:")
            await public_thread.send("check for 10 mission hand limit")
            if warnings:
                await public_thread.send("\n".join(warnings))
            if rebels_have_won(game):
                await public_thread.send("it appears rebs have won!")
        await interaction.edit_original_response(content="Draw action complete.", view=None)
        await continue_after_draw(interaction.guild, game)


RECRUITMENT_TURNS = {2, 3, 4, 5}
BUILD_TURNS = {2, 4, 6, 8, 10, 12}


def rebels_have_won(game: dict[str, Any]) -> bool:
    """Rebels win once the turn marker reaches the reputation marker."""
    public = game["public_game_status"]
    return int(public["turn_number"]) >= int(public.get("reputation", 14))


def action_side_label(side: str) -> str:
    return "Rebel" if side == "rebel" else "Empire"


def action_hand_location(side: str) -> tuple[str, str]:
    if side == "rebel":
        return "private-rebel", "rebel_action_hand"
    return "private-imperial", "imperial_action_hand"


def picked_action_card_ids(game: dict[str, Any]) -> set[str]:
    public = game["public_game_status"]
    private = game["private_game_status"]
    seen: set[str] = set(public.get("used action cards", []))
    seen.update(public.get("empire_action_card_deck", []))
    seen.update(private["private-rebel"].get("rebel_action_hand", []))
    seen.update(private["private-imperial"].get("imperial_action_hand", []))
    seen.update(private.setdefault("private-shared", {}).get("unpicked_action_cards", []))
    return seen


def leader_cards_by_id() -> dict[str, dict[str, Any]]:
    return {card["id"]: card for card in load_cards("leaders.json", "leaders")}


def leader_in_play(game: dict[str, Any], name: str) -> bool:
    public = game["public_game_status"]
    for pool_key in ("rebel leaders", "empire leaders"):
        pool = public.get(pool_key, {})
        if isinstance(pool, dict) and name in pool:
            return True
    for assigned_key in ("assigned rebel leaders", "assigned empire leaders"):
        assigned = public.get(assigned_key, {})
        if isinstance(assigned, dict) and name in assigned_leader_names(assigned):
            return True
    return False


def recruitment_state(game: dict[str, Any]) -> dict[str, Any] | None:
    state = game.get("round_state", {}).get("recruitment")
    return state if isinstance(state, dict) else None


async def continue_after_draw(guild: discord.Guild, game: dict[str, Any]) -> None:
    if turn_number(game) in RECRUITMENT_TURNS:
        await begin_recruitment(guild, game)
    else:
        await begin_build_or_deploy(guild, game)


async def begin_recruitment(guild: discord.Guild, game: dict[str, Any]) -> None:
    actions = load_cards("actions.json", "actions")
    picked = picked_action_card_ids(game)
    offers: dict[str, list[str]] = {}
    warnings: list[str] = []
    for side, card_side in (("rebel", "Rebel"), ("empire", "Empire")):
        pool = [
            card["id"] for card in actions
            if card.get("side") == card_side
            and card.get("isStarting") is False
            and card["id"] not in picked
        ]
        offers[side] = random.sample(pool, min(2, len(pool)))
        if len(offers[side]) < 2:
            warnings.append(
                f"{card_side} action deck exhausted; offered {len(offers[side])} of 2 action cards."
            )
    round_state = game.setdefault("round_state", {})
    round_state["recruitment"] = {
        "stage": "choose_cards",
        "offers": offers,
        "chosen": {side: None for side in offers if offers[side]},
    }
    round_state["phase"] = "recruitment"
    round_state["active_side"] = "rebel"
    save_game(game)
    public_thread = await get_game_thread(guild, game, "public")
    if public_thread is not None:
        await public_thread.send("doing recruitment")
        if warnings:
            await public_thread.send("\n".join(warnings))
    if not recruitment_state(game)["chosen"]:
        await advance_recruitment(guild, game)
        return
    cards = {card["id"]: card for card in actions}
    for side in ("rebel", "empire"):
        if not offers[side]:
            continue
        thread = await get_game_thread(guild, game, side)
        if thread is None:
            continue
        await thread.send("choose action card")
        await post_action_cards(thread, [cards[card_id] for card_id in offers[side]], "Action card choices")
        await thread.send(
            "Select one action card:",
            view=RecruitActionCardView(game["number"], side, offers[side]),
        )


class RecruitActionCardView(discord.ui.View):
    def __init__(self, game_number: int, side: str, card_ids: list[str]):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.side = side
        cards = {card["id"]: card for card in load_cards("actions.json", "actions")}
        for card_id in card_ids:
            button = discord.ui.Button(
                label=cards[card_id]["name"][:80],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:recruit-card:{game_number}:{side}:{card_id}",
            )
            button.callback = self.choose(card_id)
            self.add_item(button)
        extra = discord.ui.Button(
            label="draw additional action card",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:recruit-card-extra:{game_number}:{side}",
        )
        extra.callback = self.draw_extra
        self.add_item(extra)

    async def draw_extra(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message(
            "**draw additional action card** is not implemented yet.", ephemeral=True
        )

    def choose(self, card_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or game_side_for_interaction(game, interaction) != self.side:
                await interaction.response.send_message(
                    f"Only the {action_side_label(self.side)} player can choose this card.",
                    ephemeral=True,
                )
                return
            state = recruitment_state(game)
            if (
                state is None
                or state.get("stage") != "choose_cards"
                or card_id not in state["offers"].get(self.side, [])
                or state["chosen"].get(self.side) is not None
            ):
                await interaction.response.send_message(
                    "This action card choice is no longer available.", ephemeral=True
                )
                return
            if interaction.guild is None:
                await interaction.response.send_message(
                    "This action requires the game server.", ephemeral=True
                )
                return
            section, hand_key = action_hand_location(self.side)
            hand = game["private_game_status"][section].setdefault(hand_key, [])
            if card_id not in hand:
                hand.append(card_id)
            unpicked = game["private_game_status"].setdefault("private-shared", {}).setdefault(
                "unpicked_action_cards", []
            )
            for other_id in state["offers"][self.side]:
                if other_id != card_id and other_id not in unpicked:
                    unpicked.append(other_id)
            state["chosen"][self.side] = card_id
            save_game(game)
            card = card_by_id(card_id)
            await interaction.response.edit_message(
                content=f"Chose action card: **{card['name']}**", view=None
            )
            if any(choice is None for choice in state["chosen"].values()):
                await interaction.followup.send("waiting for other player")
                return
            await advance_recruitment(interaction.guild, game)

        return callback


async def advance_recruitment(guild: discord.Guild, game: dict[str, Any]) -> None:
    """Move to the next leader choice, or on to build/deploy when recruitment ends."""
    state = recruitment_state(game)
    order = [side for side in ("rebel", "empire") if state["chosen"].get(side)]
    done = state.setdefault("leaders_done", [])
    remaining = [side for side in order if side not in done]
    if not remaining:
        game["round_state"]["recruitment"] = None
        save_game(game)
        await begin_build_or_deploy(guild, game)
        return
    side = remaining[0]
    state["stage"] = f"{side}_leader"
    game["round_state"]["active_side"] = side
    save_game(game)
    card = card_by_id(state["chosen"][side])
    leaders = leader_cards_by_id()
    options = [leaders[leader_id] for leader_id in card.get("leaderRequirement", []) if leader_id in leaders]
    active_thread = await get_game_thread(guild, game, side)
    waiting_thread = await get_game_thread(guild, game, other_side_of(side))
    if waiting_thread is not None:
        other_label = "rebel" if side == "rebel" else "imperial"
        await waiting_thread.send(f"waiting for {other_label} to choose leader")
    if active_thread is None:
        return
    paths = [path for path in (leader_image_path(leader["name"]) for leader in options) if path is not None]
    content = "Choose a leader to recruit: " + (", ".join(leader["name"] for leader in options) or "none")
    if paths:
        await active_thread.send(
            content, file=discord.File(thumbnail_strip(paths), filename="recruit-leaders.png")
        )
    else:
        await active_thread.send(content)
    await active_thread.send(
        "Select a leader:",
        view=RecruitLeaderView(game["number"], side, [leader["id"] for leader in options], game),
    )


class RecruitLeaderView(discord.ui.View):
    def __init__(
        self,
        game_number: int,
        side: str,
        leader_ids: list[str],
        game: dict[str, Any],
    ):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.side = side
        leaders = leader_cards_by_id()
        any_enabled = False
        for leader_id in leader_ids:
            leader = leaders.get(leader_id)
            if leader is None:
                continue
            taken = leader_in_play(game, leader["name"])
            any_enabled = any_enabled or not taken
            button = discord.ui.Button(
                label=(leader["name"] + (" (already in play)" if taken else ""))[:80],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:recruit-leader:{game_number}:{side}:{leader_id}",
                disabled=taken,
            )
            button.callback = self.choose(leader_id)
            self.add_item(button)
        if not any_enabled:
            skip = discord.ui.Button(
                label="No leader available - skip",
                style=discord.ButtonStyle.secondary,
                custom_id=f"swreb:recruit-leader:{game_number}:{side}:skip",
            )
            skip.callback = self.choose(None)
            self.add_item(skip)

    def choose(self, leader_id: str | None):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or game_side_for_interaction(game, interaction) != self.side:
                await interaction.response.send_message(
                    f"Only the {action_side_label(self.side)} player can recruit this leader.",
                    ephemeral=True,
                )
                return
            state = recruitment_state(game)
            if state is None or state.get("stage") != f"{self.side}_leader":
                await interaction.response.send_message(
                    "This leader choice is no longer available.", ephemeral=True
                )
                return
            card = card_by_id(state["chosen"][self.side])
            requirement = card.get("leaderRequirement", [])
            leaders = leader_cards_by_id()
            if leader_id is None:
                if any(
                    lid in leaders and not leader_in_play(game, leaders[lid]["name"])
                    for lid in requirement
                ):
                    await interaction.response.send_message(
                        "A leader is still available to recruit.", ephemeral=True
                    )
                    return
                leader = None
            else:
                leader = leaders.get(leader_id)
                if leader is None or leader_id not in requirement or leader_in_play(game, leader["name"]):
                    await interaction.response.send_message(
                        "That leader cannot be recruited.", ephemeral=True
                    )
                    return
            if interaction.guild is None:
                await interaction.response.send_message(
                    "This action requires the game server.", ephemeral=True
                )
                return
            if leader is not None:
                pool_key = "rebel leaders" if self.side == "rebel" else "empire leaders"
                game["public_game_status"].setdefault(pool_key, {})[leader["name"]] = []
            state.setdefault("leaders_done", []).append(self.side)
            save_game(game)
            await interaction.response.edit_message(
                content=f"Recruited **{leader['name']}**." if leader else "No leader recruited.",
                view=None,
            )
            public_thread = await get_game_thread(interaction.guild, game, "public")
            if public_thread is not None:
                prefix = "Rebels" if self.side == "rebel" else "Empire"
                if leader is None:
                    await public_thread.send(f"{prefix} recruits no leader (none available).")
                else:
                    path = leader_image_path(leader["name"])
                    text = f"{prefix} recruits {leader['name']}"
                    if path is not None:
                        await public_thread.send(text, file=discord.File(path, filename=path.name))
                    else:
                        await public_thread.send(text)
            await advance_recruitment(interaction.guild, game)

        return callback


def format_resources(resources: list[dict[str, Any]]) -> str:
    return ", ".join(f"{item['type']} {item['shape']}" for item in resources) or "none"


def production_systems(game: dict[str, Any]) -> list[tuple[str, str, Any, list[dict[str, Any]]]]:
    """Producing systems as (group, name, build slot, resources it produces).

    group is "rebel", "imperial" or "subjugated". Sabotaged and blockaded
    systems produce nothing; a subjugated system produces only its first resource.
    """
    source = {system["id"]: system for system in load_systems()}
    producing = []
    for system in game["map_state"]["systems"]:
        if system.get("current sabotage") or system.get("current blockade"):
            continue
        info = source.get(system["id"], {})
        loyalty = str(system.get("current loyalty", "")).upper()
        subjugated = bool(system.get("current subjugate"))
        resources = info.get("resources", [])
        if subjugated:
            group, shown = "subjugated", resources[:1]
        elif loyalty == "REBEL":
            group, shown = "rebel", resources
        elif loyalty in ("EMPIRE", "IMPERIAL"):
            group, shown = "imperial", resources
        else:
            continue
        producing.append((group, system.get("name", system["id"]), info.get("buildSlot"), shown))
    return producing


def production_system_lines(game: dict[str, Any]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {"rebel": [], "imperial": [], "subjugated": []}
    for group, name, build_slot, shown in production_systems(game):
        groups[group].append(
            f"- {name} — build slot: {build_slot}, resources: {format_resources(shown)}"
        )
    return groups


PRODUCTION_ORDER = [
    ("ground", "triangle"),
    ("space", "triangle"),
    ("ground", "circle"),
    ("space", "circle"),
    ("ground", "square"),
    ("space", "square"),
]


def production_totals(game: dict[str, Any], side: str) -> dict[int, dict[tuple[str, str], int]]:
    """Resource counts per build slot: {1: {("ground", "triangle"): 2, ...}, 2: ..., 3: ...}."""
    groups = {"rebel"} if side == "rebel" else {"imperial", "subjugated"}
    totals: dict[int, dict[tuple[str, str], int]] = {slot: {} for slot in (1, 2, 3)}
    for group, _, build_slot, shown in production_systems(game):
        if group not in groups or build_slot not in totals:
            continue
        for resource in shown:
            key = (str(resource.get("type", "")).lower(), str(resource.get("shape", "")).lower())
            totals[build_slot][key] = totals[build_slot].get(key, 0) + 1
    return totals


def production_summary(game: dict[str, Any], side: str) -> str:
    """Totals per build slot, e.g. "Build slot 1: 2 ground triangles, 1 space circle".

    side is "rebel" or "empire" (the Empire counts loyal and subjugated systems).
    Shapes with a count of 0 are left out.
    """
    totals = production_totals(game, side)
    lines = [f"**Total {'rebel' if side == 'rebel' else 'empire'} production:**"]
    for slot, counts in totals.items():
        parts = [
            f"{counts[key]} {key[0]} {key[1]}{'' if counts[key] == 1 else 's'}"
            for key in PRODUCTION_ORDER
            if counts.get(key)
        ]
        lines.append(f"Build slot {slot}: " + (", ".join(parts) or "nothing"))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Build queue: production assignment, then deployment from build slot 1.
# ---------------------------------------------------------------------------

UNITS_FILE = ROOT / "assets" / "units.json"
# units.json name codes -> the names used for units on the map.
UNIT_DISPLAY_NAMES = {
    "XWING": "X-Wing",
    "YWING": "Y-Wing",
    "UWING": "U-Wing",
    "TRANS": "Rebel Transport",
    "CORCORVETTE": "Corellian Corvette",
    "BFRIGATE": "Nebulon-B Frigate",
    "MONCRUISER": "Mon Calamari Cruiser",
    "REBTROOP": "Rebel Trooper",
    "VANGUARD": "Vanguard",
    "AIRSPEEDER": "Airspeeder",
    "GOLANTURRET": "Golan Turret",
    "SHIELDGEN": "Shield Generator",
    "IONCANNON": "Ion Cannon",
    "TIEFIGHTER": "TIE Fighter",
    "TIESTRIKER": "TIE Striker",
    "ASSCARRIER": "Assault Carrier",
    "STARDEST": "Star Destroyer",
    "SUPSTARDEST": "Super Star Destroyer",
    "INTERDICTOR": "Interdictor",
    "DEATHSTAR": "Death Star",
    "DEATHSTARUNDERCONST": "Death Star Under Construction",
    "STORMTROOP": "Storm Trooper",
    "ASSTANK": "Assault Tank",
    "ATST": "AT-ST",
    "SHIELDBUNK": "Shield Bunker",
    "ATAT": "AT-AT",
}
PROD_RESOURCE_TYPES = {"Y": "ground", "B": "space"}
PROD_RESOURCE_SHAPES = {"TRI": "triangle", "CIR": "circle", "SQU": "square"}
RESOURCE_COLOURS = {"ground": "yellow", "space": "blue"}
BUILD_SLOTS = ("1", "2", "3")
REBEL_BASE_ID = "rebel-base"
MAX_DEPLOY_PER_SYSTEM = 2
SIDE_LABELS = {"rebel": "Rebel", "empire": "Imperial"}
PRODUCTION_STARTED = {"rebel": "Rebel choosing build queue units", "empire": "Imperial choosing build queue units"}
DEPLOYMENT_STARTED = {"rebel": "Rebel deploying units", "empire": "Empire deploying units"}


def load_unit_types() -> list[dict[str, Any]]:
    with UNITS_FILE.open(encoding="utf-8") as file:
        return json.load(file)["units"]


def buildable_units(side: str) -> list[tuple[str, str, tuple[str, str]]]:
    """(display name, unit type, (resource type, shape)) for each unit this side can build."""
    side_code = "REB" if side == "rebel" else "IMP"
    units = []
    for unit in load_unit_types():
        prod = unit.get("prod")
        if unit.get("side") != side_code or not isinstance(prod, str) or len(prod) < 4:
            continue
        resource = (PROD_RESOURCE_TYPES.get(prod[0], ""), PROD_RESOURCE_SHAPES.get(prod[1:], ""))
        name = UNIT_DISPLAY_NAMES.get(unit["name"], unit["name"].title())
        units.append((name, str(unit.get("type", "")).lower(), resource))
    return units


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def unit_counts_text(counts: dict[str, int]) -> str:
    return ", ".join(plural(n, name) for name, n in counts.items() if n > 0)


def build_queue(game: dict[str, Any], side: str) -> dict[str, dict[str, int]]:
    """This side's build queue: {"1": {unit: count}, "2": {...}, "3": {...}}."""
    queues = game["map_state"].setdefault("build queue", {})
    queue = queues.setdefault(side, {})
    for slot in BUILD_SLOTS:
        queue.setdefault(slot, {})
    return queue


def add_units(target: dict[str, int], units: dict[str, int]) -> None:
    for name, count in units.items():
        if count > 0:
            target[name] = target.get(name, 0) + count


def side_player_ok(game: dict[str, Any], interaction: discord.Interaction, side: str) -> bool:
    return (
        game_side_for_interaction(game, interaction) == side
        and interaction.user.id == game.get(f"{side}_id")
    )


# --- Production assignment ---------------------------------------------------

def production_state(game: dict[str, Any]) -> dict[str, Any] | None:
    state = game.get("production")
    return state if isinstance(state, dict) else None


def production_resource_key(resource: tuple[str, str]) -> str:
    return f"{resource[0]} {resource[1]}"


def production_left(state: dict[str, Any], slot: str) -> int:
    return sum(state["remaining"].get(slot, {}).values())


def unit_supply(side: str) -> dict[str, int]:
    """How many of each unit this side has in the box (units.json "count")."""
    side_code = "REB" if side == "rebel" else "IMP"
    return {
        UNIT_DISPLAY_NAMES.get(unit["name"], unit["name"].title()): int(unit.get("count") or 0)
        for unit in load_unit_types()
        if unit.get("side") == side_code
    }


def unit_kinds() -> dict[str, str]:
    """Display name -> "space", "ground" or "struct", for every unit."""
    return {
        UNIT_DISPLAY_NAMES.get(unit["name"], unit["name"].title()): str(unit.get("type", "")).lower()
        for unit in load_unit_types()
    }


def units_on_board(game: dict[str, Any], side: str, name: str) -> dict[str, int]:
    """{system id: count} of this unit on the map."""
    key = map_units_key(side)
    found = {}
    for system in game["map_state"]["systems"]:
        count = int((system.get(key) or {}).get(name, 0))
        if count > 0:
            found[system["id"]] = count
    return found


def units_in_play(game: dict[str, Any], side: str) -> dict[str, int]:
    """Units of this side out of the box: on the map, in the build queue, or waiting to deploy."""
    in_play: dict[str, int] = {}
    key = map_units_key(side)
    for system in game["map_state"]["systems"]:
        add_units(in_play, {name: int(n) for name, n in (system.get(key) or {}).items()})
    for slot_units in build_queue(game, side).values():
        add_units(in_play, slot_units)
    deploy = queue_deploy_state(game)
    if deploy is not None and deploy["side"] == side:
        add_units(in_play, deploy["pending"])
    return in_play


def units_left_in_supply(game: dict[str, Any], state: dict[str, Any]) -> dict[str, int]:
    """Units still in the box, counting the production assigned so far as used."""
    side = state["side"]
    in_play = units_in_play(game, side)
    for slot_units in state["assigned"].values():
        add_units(in_play, slot_units)
    return {name: max(0, total - in_play.get(name, 0)) for name, total in unit_supply(side).items()}


def has_imperial_ground_units(system: dict[str, Any]) -> bool:
    kinds = unit_kinds()
    return any(
        n > 0 and kinds.get(name) in ("ground", "struct")
        for name, n in (system.get("imperial units") or {}).items()
    )


def production_text(game: dict[str, Any], state: dict[str, Any]) -> str:
    side = state["side"]
    unit_types = {name: kind for name, kind, _ in buildable_units(side)}
    names = {system["id"]: system["name"] for system in game["map_state"]["systems"]}
    lines = [f"**{SIDE_LABELS[side]} production — choose units for the build queue**", "", "**Production left to assign:**"]
    for slot in BUILD_SLOTS:
        remaining = state["remaining"].get(slot, {})
        parts = []
        for resource in PRODUCTION_ORDER:
            count = remaining.get(production_resource_key(resource), 0)
            if count:
                parts.append(plural(count, f"{RESOURCE_COLOURS[resource[0]]} {resource[1]}"))
        lines.append(f"Build slot {slot}: " + (", ".join(parts) or "nothing"))
    lines += ["", "**Production assigned:**"]
    for slot in BUILD_SLOTS:
        assigned = state["assigned"].get(slot, {})
        ground = {n: c for n, c in assigned.items() if unit_types.get(n) != "space"}
        space = {n: c for n, c in assigned.items() if unit_types.get(n) == "space"}
        lines.append(f"Build slot {slot} ground: " + (unit_counts_text(ground) or "none"))
        lines.append(f"Build slot {slot} space: " + (unit_counts_text(space) or "none"))
    supply = units_left_in_supply(game, state)
    lines += ["", "**Units left in supply:** " + ", ".join(f"{name} {supply.get(name, 0)}" for name in unit_types)]
    taken = [entry for entry in state["history"] if entry.get("taken_from")]
    if taken:
        lines.append("**Taken from the board:** " + ", ".join(
            f"{entry['unit']} from {names.get(entry['taken_from'], entry['taken_from'])}" for entry in taken
        ))
    for entry in taken:
        if entry.get("unsubjugated"):
            lines.append(
                f"⚠️ {names.get(entry['taken_from'], entry['taken_from'])} is no longer subjugated "
                "(no Imperial ground units left) — you can't deploy there."
            )
    lines.append("")
    taking = state.get("taking")
    if taking:
        lines.append(
            f"No **{taking['unit']}** left in supply. Choose a system to take one from the board, or **Cancel**."
        )
    elif all(production_left(state, slot) == 0 for slot in BUILD_SLOTS):
        lines.append("All production assigned — press **Complete production assignment**.")
    else:
        lines.append(f"Adding units to **build slot {state['slot']}**.")
    return "\n".join(lines)


class ProductionView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        state = production_state(game)
        if state is None:
            return
        prefix = f"swreb:production:{game_number}"
        taking = state.get("taking")
        if taking:
            # Supply is empty: pick the system to take this unit from.
            names = {system["id"]: system["name"] for system in game["map_state"]["systems"]}
            sources = list(units_on_board(game, state["side"], taking["unit"]).items())
            for index, (system_id, count) in enumerate(sources[:20]):
                button = discord.ui.Button(
                    label=f"Take from {names.get(system_id, system_id)} ({count})"[:80],
                    style=discord.ButtonStyle.danger,
                    custom_id=f"{prefix}:take:{system_id}",
                    row=index // 5,
                )
                button.callback = self.take_from(system_id)
                self.add_item(button)
            cancel = discord.ui.Button(
                label="Cancel",
                style=discord.ButtonStyle.secondary,
                custom_id=f"{prefix}:cancel-take",
                row=4,
            )
            cancel.callback = self.cancel_take
            self.add_item(cancel)
            return
        for slot in BUILD_SLOTS:
            left = production_left(state, slot)
            button = discord.ui.Button(
                label=f"Build slot {slot} ({left} left)",
                style=discord.ButtonStyle.primary if slot == state["slot"] else discord.ButtonStyle.secondary,
                custom_id=f"{prefix}:slot:{slot}",
                row=0,
            )
            button.callback = self.choose_slot(slot)
            self.add_item(button)
        remaining = state["remaining"].get(state["slot"], {})
        supply = units_left_in_supply(game, state)
        unit_buttons = [
            (name, resource) for name, _, resource in buildable_units(state["side"])
            if remaining.get(production_resource_key(resource), 0) > 0
        ]
        for index, (name, resource) in enumerate(unit_buttons[:15]):
            left = supply.get(name, 0)
            on_board = bool(units_on_board(game, state["side"], name))
            if left > 0:
                label, style, disabled = f"Add {name} ({left} left)", discord.ButtonStyle.success, False
            elif on_board:
                label, style, disabled = f"Take {name} from board", discord.ButtonStyle.danger, False
            else:
                label, style, disabled = f"Add {name} (none left)", discord.ButtonStyle.secondary, True
            button = discord.ui.Button(
                label=label[:80],
                style=style,
                disabled=disabled,
                custom_id=f"{prefix}:add:{state['slot']}:{name}",
                row=1 + index // 5,
            )
            button.callback = self.add_unit(state["slot"], name, resource)
            self.add_item(button)
        all_assigned = all(production_left(state, slot) == 0 for slot in BUILD_SLOTS)
        for label, callback, style, disabled in (
            ("Undo", self.undo, discord.ButtonStyle.secondary, not state["history"]),
            ("Reset production", self.reset, discord.ButtonStyle.danger, not state["history"]),
            ("Complete production assignment", self.complete, discord.ButtonStyle.success, not all_assigned),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"{prefix}:{label.lower().replace(' ', '-')}",
                row=4,
            )
            button.callback = callback
            self.add_item(button)

    async def validate(self, interaction: discord.Interaction) -> tuple[dict[str, Any], dict[str, Any]] | None:
        game = games["games"].get(str(self.game_number))
        state = production_state(game) if game is not None else None
        if game is None or state is None:
            await interaction.response.send_message("Production assignment is not active.", ephemeral=True)
            return None
        if not side_player_ok(game, interaction, state["side"]):
            await interaction.response.send_message(
                f"Only the {SIDE_LABELS[state['side']]} player can assign this production.", ephemeral=True
            )
            return None
        return game, state

    async def refresh(self, interaction: discord.Interaction, game: dict[str, Any], state: dict[str, Any]) -> None:
        save_game(game)
        await interaction.response.edit_message(
            content=production_text(game, state), view=ProductionView(self.game_number)
        )

    def choose_slot(self, slot: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await self.validate(interaction)
            if result is None:
                return
            game, state = result
            state["slot"] = slot
            await self.refresh(interaction, game, state)
        return callback

    def add_unit(self, slot: str, name: str, resource: tuple[str, str]):
        async def callback(interaction: discord.Interaction) -> None:
            result = await self.validate(interaction)
            if result is None:
                return
            game, state = result
            key = production_resource_key(resource)
            if state["remaining"].get(slot, {}).get(key, 0) <= 0:
                await interaction.response.send_message(
                    f"Build slot {slot} has no {RESOURCE_COLOURS[resource[0]]} {resource[1]} left.", ephemeral=True
                )
                return
            if units_left_in_supply(game, state).get(name, 0) <= 0:
                if not units_on_board(game, state["side"], name):
                    await interaction.response.send_message(f"No {name} are left anywhere.", ephemeral=True)
                    return
                # Out of supply: ask which system to take one from.
                state["taking"] = {"slot": slot, "unit": name, "resource": key}
                await self.refresh(interaction, game, state)
                return
            record_production(state, slot, name, key)
            await self.refresh(interaction, game, state)
        return callback

    def take_from(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await self.validate(interaction)
            if result is None:
                return
            game, state = result
            taking = state.get("taking")
            if not taking:
                await interaction.response.send_message("Nothing is being taken from the board.", ephemeral=True)
                return
            side, name = state["side"], taking["unit"]
            system = next(item for item in game["map_state"]["systems"] if item["id"] == system_id)
            units = system.setdefault(map_units_key(side), {})
            if units.get(name, 0) <= 0:
                await interaction.response.send_message(f"{system['name']} has no {name}.", ephemeral=True)
                return
            units[name] -= 1
            if units[name] <= 0:
                del units[name]
            unsubjugated = False
            if side == "empire" and system.get("current subjugate") and not has_imperial_ground_units(system):
                system["current subjugate"] = False
                unsubjugated = True
            record_production(state, taking["slot"], name, taking["resource"], system_id, unsubjugated)
            state["taking"] = None
            await self.refresh(interaction, game, state)
        return callback

    async def cancel_take(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        state["taking"] = None
        await self.refresh(interaction, game, state)

    async def undo(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        if not state["history"]:
            await interaction.response.send_message("There is nothing to undo.", ephemeral=True)
            return
        undo_production_entry(game, state, state["history"].pop())
        await self.refresh(interaction, game, state)

    async def reset(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        while state["history"]:  # puts any units taken from the board back
            undo_production_entry(game, state, state["history"].pop())
        state["slot"] = next((s for s in BUILD_SLOTS if production_left(state, s) > 0), "1")
        await self.refresh(interaction, game, state)

    async def complete(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        if any(production_left(state, slot) > 0 for slot in BUILD_SLOTS):
            await interaction.response.send_message("Assign all production first.", ephemeral=True)
            return
        side = state["side"]
        queue = build_queue(game, side)
        for slot in BUILD_SLOTS:
            add_units(queue[slot], state["assigned"].get(slot, {}))
        game["production"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=f"{SIDE_LABELS[side]} production assigned.", view=None
        )
        await finish_production(interaction.guild, game, side, state)


def record_production(
    state: dict[str, Any], slot: str, name: str, resource_key: str,
    taken_from: str | None = None, unsubjugated: bool = False,
) -> None:
    state["remaining"][slot][resource_key] -= 1
    assigned = state["assigned"].setdefault(slot, {})
    assigned[name] = assigned.get(name, 0) + 1
    entry: dict[str, Any] = {"slot": slot, "unit": name, "resource": resource_key}
    if taken_from:
        entry["taken_from"] = taken_from
        entry["unsubjugated"] = unsubjugated
    state["history"].append(entry)
    if production_left(state, slot) == 0:
        state["slot"] = next((s for s in BUILD_SLOTS if production_left(state, s) > 0), slot)


def undo_production_entry(game: dict[str, Any], state: dict[str, Any], entry: dict[str, Any]) -> None:
    slot = entry["slot"]
    remaining = state["remaining"].setdefault(slot, {})
    remaining[entry["resource"]] = remaining.get(entry["resource"], 0) + 1
    assigned = state["assigned"].setdefault(slot, {})
    assigned[entry["unit"]] -= 1
    if assigned[entry["unit"]] <= 0:
        del assigned[entry["unit"]]
    if entry.get("taken_from"):
        system = next(item for item in game["map_state"]["systems"] if item["id"] == entry["taken_from"])
        add_units(system.setdefault(map_units_key(state["side"]), {}), {entry["unit"]: 1})
        if entry.get("unsubjugated"):
            system["current subjugate"] = True
    state["slot"] = slot
    state["taking"] = None


def new_production_state(game: dict[str, Any], side: str) -> dict[str, Any]:
    totals = production_totals(game, side)
    remaining = {
        str(slot): {production_resource_key(key): count for key, count in counts.items() if count > 0}
        for slot, counts in totals.items()
    }
    first = next((slot for slot in BUILD_SLOTS if sum(remaining.get(slot, {}).values()) > 0), "1")
    return {
        "side": side,
        "remaining": remaining,
        "assigned": {slot: {} for slot in BUILD_SLOTS},
        "history": [],
        "slot": first,
        "taking": None,
        "message_id": None,
    }


async def start_production(guild: discord.Guild, game: dict[str, Any], side: str) -> None:
    public_thread = await get_game_thread(guild, game, "public")
    state = new_production_state(game, side)
    if all(production_left(state, slot) == 0 for slot in BUILD_SLOTS):
        if public_thread is not None:
            await public_thread.send(f"{SIDE_LABELS[side]} has no production this round.")
        await finish_production(guild, game, side, None)
        return
    game["production"] = state
    save_game(game)
    if public_thread is not None:
        await public_thread.send(PRODUCTION_STARTED[side])
    thread = await get_game_thread(guild, game, side)
    if thread is not None:
        message = await thread.send(production_text(game, state), view=ProductionView(game["number"]))
        state["message_id"] = message.id
        save_game(game)


async def finish_production(
    guild: discord.Guild | None, game: dict[str, Any], side: str, state: dict[str, Any] | None
) -> None:
    if guild is None:
        return
    public_thread = await get_game_thread(guild, game, "public")
    assigned = state["assigned"] if state else {}
    if public_thread is not None and any(assigned.get(slot) for slot in BUILD_SLOTS):
        names = {system["id"]: system["name"] for system in game["map_state"]["systems"]}
        lines = [f"**{SIDE_LABELS[side]} production assigned**"]
        for slot in BUILD_SLOTS:
            lines.append(f"Build slot {slot}: " + (unit_counts_text(assigned.get(slot, {})) or "nothing"))
        for entry in state["history"] if state else []:
            if entry.get("taken_from"):
                where = names.get(entry["taken_from"], entry["taken_from"])
                lines.append(f"Took 1 {entry['unit']} from {where} (none left in supply).")
                if entry.get("unsubjugated"):
                    lines.append(f"{where} is no longer subjugated.")
        await public_thread.send("\n".join(lines))
        await publish_current_map(public_thread, game, f"Map after {SIDE_LABELS[side]} production:")
    if side == "rebel":
        await start_production(guild, game, "empire")
    else:
        await start_queue_deploy(guild, game, "rebel")


# --- Deployment from build slot 1 -------------------------------------------

def queue_deploy_state(game: dict[str, Any]) -> dict[str, Any] | None:
    state = game.get("queue_deploy")
    return state if isinstance(state, dict) else None


def map_units_key(side: str) -> str:
    return "rebel units" if side == "rebel" else "imperial units"


def eligible_queue_deploy_systems(game: dict[str, Any], side: str) -> list[dict[str, Any]]:
    """Systems this side can deploy to: their own loyal (Empire: or subjugated) systems,
    not sabotaged or blockaded and holding no enemy units. Rebels can always use the base."""
    enemy_key = map_units_key("empire" if side == "rebel" else "rebel")
    systems = []
    for system in game["map_state"]["systems"]:
        if side == "rebel" and system["id"] == REBEL_BASE_ID:
            systems.append(system)
            continue
        loyalty = str(system.get("current loyalty", "")).upper()
        if side == "rebel":
            own = loyalty == "REBEL" and not system.get("current subjugate")
        else:
            own = loyalty in ("IMPERIAL", "EMPIRE") or bool(system.get("current subjugate"))
        if not own or system.get("current sabotage") or system.get("current blockade"):
            continue
        if any(count > 0 for count in (system.get(enemy_key) or {}).values()):
            continue
        systems.append(system)
    return systems


def deploy_limit(system_id: str) -> int | None:
    """Units a side may deploy into one system this round (None would mean no limit).

    Every system, the Rebel base included, takes at most 2. Only initial
    deployment lets the Rebels put any number of units in the base, and that
    uses its own code.
    """
    return MAX_DEPLOY_PER_SYSTEM


def placed_in(state: dict[str, Any], system_id: str) -> int:
    return sum(1 for entry in state["history"] if entry.get("system") == system_id)


def left_on_slot(state: dict[str, Any]) -> dict[str, int]:
    left: dict[str, int] = {}
    for entry in state["history"]:
        if "leave" in entry:
            add_units(left, entry["leave"])
    return left


def queue_deploy_text(game: dict[str, Any], state: dict[str, Any]) -> str:
    side = state["side"]
    names = {system["id"]: system["name"] for system in game["map_state"]["systems"]}
    deployed: dict[str, dict[str, int]] = {}
    for entry in state["history"]:
        if entry.get("system"):
            add_units(deployed.setdefault(entry["system"], {}), {entry["unit"]: 1})
    lines = [f"**{SIDE_LABELS[side]} deployment — units from build slot 1**", ""]
    selected = state.get("selected")
    if selected:
        limit = deploy_limit(selected)
        placed = placed_in(state, selected)
        limit_text = "no limit" if limit is None else f"{placed}/{limit} placed"
        lines.append(f"Selected system: **{names.get(selected, selected)}** ({limit_text})")
    else:
        lines.append("Choose a system to deploy into (each system takes up to 2 units).")
    lines.append("Left to deploy: " + (unit_counts_text(state["pending"]) or "none"))
    lines.append(
        "Deployed: "
        + ("; ".join(f"{names.get(sid, sid)}: {unit_counts_text(units)}" for sid, units in deployed.items()) or "none")
    )
    left = left_on_slot(state)
    if left:
        lines.append("Staying on build slot 1: " + unit_counts_text(left))
    if not any(state["pending"].values()):
        lines += ["", "Every unit is placed — press **Deployment complete**, or **Reset deployment** to start over."]
    return "\n".join(lines)


class QueueDeployView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        state = queue_deploy_state(game)
        if state is None:
            return
        prefix = f"swreb:queue-deploy:{game_number}"
        pending = {name: n for name, n in state["pending"].items() if n > 0}
        selected = state.get("selected")
        if pending and selected:
            # Step 2: deploy units into the chosen system.
            for index, (name, count) in enumerate(list(pending.items())[:15]):
                button = discord.ui.Button(
                    label=f"Deploy {name} ({count})",
                    style=discord.ButtonStyle.primary,
                    custom_id=f"{prefix}:unit:{name}",
                    row=index // 5,
                )
                button.callback = self.deploy_unit(name)
                self.add_item(button)
            back = discord.ui.Button(
                label="Pick a different system",
                style=discord.ButtonStyle.secondary,
                custom_id=f"{prefix}:pick-system",
                row=3,
            )
            back.callback = self.pick_system
            self.add_item(back)
        elif pending:
            # Step 1: choose a system. Four rows of five; page through if there are more.
            systems = eligible_queue_deploy_systems(game, state["side"])
            per_page = 20 if len(systems) <= 20 else 19
            pages = max(1, -(-len(systems) // per_page))
            page = min(int(state.get("page", 0)), pages - 1)
            for index, system in enumerate(systems[page * per_page:(page + 1) * per_page]):
                placed = placed_in(state, system["id"])
                limit = deploy_limit(system["id"])
                full = limit is not None and placed >= limit
                button = discord.ui.Button(
                    label=f"{system['name']} ({placed}/{limit})"[:80],
                    style=discord.ButtonStyle.secondary if full else discord.ButtonStyle.primary,
                    disabled=full,
                    custom_id=f"{prefix}:system:{system['id']}",
                    row=index // 5,
                )
                button.callback = self.choose_system(system["id"])
                self.add_item(button)
            if pages > 1:
                more = discord.ui.Button(
                    label=f"More systems ({page + 1}/{pages})",
                    style=discord.ButtonStyle.secondary,
                    custom_id=f"{prefix}:more-systems",
                    row=3,
                )
                more.callback = self.more_systems
                self.add_item(more)
        for label, callback, style, disabled in (
            ("Undo", self.undo, discord.ButtonStyle.secondary, not state["history"]),
            ("Leave on build slot 1", self.leave, discord.ButtonStyle.secondary, not pending),
            ("Reset deployment", self.reset, discord.ButtonStyle.danger, not state["history"]),
            ("Deployment complete", self.complete, discord.ButtonStyle.success, bool(pending)),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"{prefix}:{label.lower().replace(' ', '-')}",
                row=4,
            )
            button.callback = callback
            self.add_item(button)

    async def validate(self, interaction: discord.Interaction) -> tuple[dict[str, Any], dict[str, Any]] | None:
        game = games["games"].get(str(self.game_number))
        state = queue_deploy_state(game) if game is not None else None
        if game is None or state is None:
            await interaction.response.send_message("Deployment is not active.", ephemeral=True)
            return None
        if not side_player_ok(game, interaction, state["side"]):
            await interaction.response.send_message(
                f"Only the {SIDE_LABELS[state['side']]} player can deploy these units.", ephemeral=True
            )
            return None
        return game, state

    async def refresh(self, interaction: discord.Interaction, game: dict[str, Any], state: dict[str, Any]) -> None:
        save_game(game)
        await interaction.response.edit_message(
            content=queue_deploy_text(game, state), view=QueueDeployView(self.game_number)
        )

    def choose_system(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await self.validate(interaction)
            if result is None:
                return
            game, state = result
            limit = deploy_limit(system_id)
            if limit is not None and placed_in(state, system_id) >= limit:
                await interaction.response.send_message(
                    f"That system already has {limit} units deployed this round — choose another.", ephemeral=True
                )
                return
            state["selected"] = system_id
            await self.refresh(interaction, game, state)
        return callback

    async def pick_system(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        state["selected"] = None
        await self.refresh(interaction, game, state)

    async def more_systems(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        systems = eligible_queue_deploy_systems(game, state["side"])
        pages = max(1, -(-len(systems) // 19))
        state["page"] = (int(state.get("page", 0)) + 1) % pages
        await self.refresh(interaction, game, state)

    def deploy_unit(self, name: str):
        async def callback(interaction: discord.Interaction) -> None:
            result = await self.validate(interaction)
            if result is None:
                return
            game, state = result
            selected = state.get("selected")
            eligible = {system["id"]: system for system in eligible_queue_deploy_systems(game, state["side"])}
            if selected not in eligible:
                await interaction.response.send_message("Choose a system to deploy into first.", ephemeral=True)
                return
            limit = deploy_limit(selected)
            if limit is not None and placed_in(state, selected) >= limit:
                await interaction.response.send_message(
                    f"You can't deploy more than {limit} units into {eligible[selected]['name']}.", ephemeral=True
                )
                return
            if state["pending"].get(name, 0) <= 0:
                await interaction.response.send_message(f"No {name} left to deploy.", ephemeral=True)
                return
            state["pending"][name] -= 1
            add_units(eligible[selected].setdefault(map_units_key(state["side"]), {}), {name: 1})
            state["history"].append({"system": selected, "unit": name})
            if limit is not None and placed_in(state, selected) >= limit:
                state["selected"] = None  # system full: back to choosing a system
            await self.refresh(interaction, game, state)
        return callback

    async def leave(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        rest = {name: n for name, n in state["pending"].items() if n > 0}
        if not rest:
            await interaction.response.send_message("Nothing is left to deploy.", ephemeral=True)
            return
        state["history"].append({"leave": rest})
        for name in rest:
            state["pending"][name] = 0
        await self.refresh(interaction, game, state)

    async def undo(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        if not state["history"]:
            await interaction.response.send_message("There is nothing to undo.", ephemeral=True)
            return
        undo_deploy_entry(game, state, state["history"].pop())
        await self.refresh(interaction, game, state)

    async def reset(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        while state["history"]:
            undo_deploy_entry(game, state, state["history"].pop())
        state["selected"] = None
        await self.refresh(interaction, game, state)

    async def complete(self, interaction: discord.Interaction) -> None:
        result = await self.validate(interaction)
        if result is None:
            return
        game, state = result
        if any(n > 0 for n in state["pending"].values()):
            await interaction.response.send_message(
                "Deploy every unit, or leave the rest on build slot 1, first.", ephemeral=True
            )
            return
        side = state["side"]
        advance_build_queue(game, side, left_on_slot(state))
        game["queue_deploy"] = None
        save_game(game)
        await interaction.response.edit_message(
            content=f"{SIDE_LABELS[side]} deployment complete.\n\n{queue_deploy_text(game, state)}", view=None
        )
        await finish_queue_deploy(interaction.guild, game, side)


def undo_deploy_entry(game: dict[str, Any], state: dict[str, Any], entry: dict[str, Any]) -> None:
    if "leave" in entry:
        add_units(state["pending"], entry["leave"])
        return
    system = next(item for item in game["map_state"]["systems"] if item["id"] == entry["system"])
    units = system.setdefault(map_units_key(state["side"]), {})
    units[entry["unit"]] = units.get(entry["unit"], 0) - 1
    if units[entry["unit"]] <= 0:
        del units[entry["unit"]]
    add_units(state["pending"], {entry["unit"]: 1})


def advance_build_queue(game: dict[str, Any], side: str, left_on_slot_one: dict[str, int]) -> None:
    """Units left on slot 1 stay; slot 2 moves to slot 1 and slot 3 to slot 2."""
    queue = build_queue(game, side)
    new_slot_one = dict(left_on_slot_one)
    add_units(new_slot_one, queue["2"])
    queue["1"], queue["2"], queue["3"] = new_slot_one, dict(queue["3"]), {}


async def start_queue_deploy(guild: discord.Guild, game: dict[str, Any], side: str) -> None:
    public_thread = await get_game_thread(guild, game, "public")
    queue = build_queue(game, side)
    pending = {name: n for name, n in queue["1"].items() if n > 0}
    queue["1"] = {}
    state = {"side": side, "pending": pending, "history": [], "selected": None, "message_id": None}
    if not pending:
        advance_build_queue(game, side, {})
        save_game(game)
        if public_thread is not None:
            await public_thread.send(f"{SIDE_LABELS[side]} has no units on build slot 1 to deploy; build queue advanced.")
        await finish_queue_deploy(guild, game, side)
        return
    game["queue_deploy"] = state
    save_game(game)
    if public_thread is not None:
        await public_thread.send(DEPLOYMENT_STARTED[side])
    thread = await get_game_thread(guild, game, side)
    if thread is not None:
        message = await thread.send(queue_deploy_text(game, state), view=QueueDeployView(game["number"]))
        state["message_id"] = message.id
        save_game(game)


async def finish_queue_deploy(guild: discord.Guild | None, game: dict[str, Any], side: str) -> None:
    if guild is None:
        return
    public_thread = await get_game_thread(guild, game, "public")
    if side == "rebel":
        if public_thread is not None:
            await public_thread.send("Rebel deployment complete")
            await publish_current_map(public_thread, game, "Map after Rebel deployment:")
        await start_queue_deploy(guild, game, "empire")
        return
    if public_thread is not None:
        await public_thread.send("build/deploy complete, begin next round! rebel assignment phase...")
        await publish_current_map(public_thread, game, "Current map:")
    await start_assignment_phase(guild, game, announce=False)


async def begin_build_or_deploy(guild: discord.Guild, game: dict[str, Any]) -> None:
    public_thread = await get_game_thread(guild, game, "public")
    if turn_number(game) in BUILD_TURNS:
        groups = production_system_lines(game)
        if public_thread is not None:
            await public_thread.send("doing build! confirm shapes and numbers.")
            for heading, key in (
                ("Rebel production systems:", "rebel"),
                ("Imperial loyal systems:", "imperial"),
                ("Imperial subjugated systems:", "subjugated"),
            ):
                await public_thread.send(heading + "\n" + ("\n".join(groups[key]) or "- none"))
            await public_thread.send(production_summary(game, "rebel"))
            await public_thread.send(production_summary(game, "empire"))
        # Rebel production, then Imperial, then deployment; assignment starts when that ends.
        await start_production(guild, game, "rebel")
        return
    # No build this round, but units on build slot 1 still deploy and the queue advances.
    await start_queue_deploy(guild, game, "rebel")


async def start_assignment_phase(
    guild: discord.Guild, game: dict[str, Any], announce: bool = True
) -> None:
    round_state = game.setdefault("round_state", {})
    game.setdefault("state", {})["phase"] = "assignment"
    round_state["active_side"] = "rebel"
    round_state["phase"] = "action"
    round_state["assignment_completed_sides"] = []
    round_state["action_passed_sides"] = []
    round_state["recruitment"] = None
    save_game(game)
    public_thread = await get_game_thread(guild, game, "public")
    rebel_thread = await get_game_thread(guild, game, "rebel")
    empire_thread = await get_game_thread(guild, game, "empire")
    if public_thread is not None and announce:
        await public_thread.send("Assignment phase begins. Rebel assignment turn first!")
    if rebel_thread is not None:
        await send_main_menu(rebel_thread, game)
    if empire_thread is not None:
        await send_waiting(empire_thread, game, "empire")


class RebelSystemsView(discord.ui.View):
    def __init__(self, game_number: int, system_ids: list[str]):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        systems = {system["id"]: system for system in game["map_state"]["systems"]}
        for system_id in system_ids:
            system = systems.get(system_id)
            if system is None:
                continue
            imperial_units = system.get("imperial units", {})
            button = discord.ui.Button(
                label=system["name"],
                style=discord.ButtonStyle.primary,
                disabled=bool(imperial_units),
                custom_id=f"swreb:rebel-system:{game_number}:{system_id}",
            )
            button.callback = self.system_callback(system_id)
            self.add_item(button)
        back = discord.ui.Button(
            label="Go Back",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:rebel-back:{game_number}",
        )
        back.callback = self.go_back
        self.add_item(back)

    def system_callback(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message(
                    "Only the Rebel player can manage Rebel deployment.", ephemeral=True
                )
                return
            await interaction.response.edit_message(
                content=f"Selected system: **{system_name(game, system_id)}**\n\n"
                f"{rebel_deployment_text(game)}",
                view=RebelUnitsView(self.game_number, system_id),
            )
        return callback

    async def go_back(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message("Only the Rebel player can manage deployment.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content="Choose a Rebel deployment area (Reb's can deploy units to any one system AND/OR the base):",
            view=RebelGalaxyView(self.game_number),
        )


class RebelUnitsView(discord.ui.View):
    def __init__(self, game_number: int, system_id: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.system_id = system_id
        game = games["games"][str(game_number)]
        for unit_name in REBEL_INITIAL_DEPLOYMENT:
            count = game["rebel_deployment"]["remaining"].get(unit_name, 0)
            button = discord.ui.Button(
                label=f"Deploy {unit_name}",
                style=discord.ButtonStyle.primary,
                disabled=count <= 0,
                custom_id=f"swreb:rebel-unit:{game_number}:{system_id}:{unit_name}",
            )
            button.callback = self.unit_callback(unit_name)
            self.add_item(button)
        dump_button = discord.ui.Button(
            label="Dump remaining units in base",
            style=discord.ButtonStyle.danger,
            disabled=not any(count > 0 for count in game["rebel_deployment"]["remaining"].values()),
            custom_id=f"swreb:rebel-dump:{game_number}:{system_id}",
        )
        dump_button.callback = self.dump_remaining
        self.add_item(dump_button)
        for label, callback, style in (
            ("Pick a different system", self.pick_system, discord.ButtonStyle.secondary),
            ("Reset deployment", self.reset, discord.ButtonStyle.danger),
            ("Deployment complete", self.complete, discord.ButtonStyle.success),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=label == "Deployment complete" and any(
                    count > 0 for count in game["rebel_deployment"]["remaining"].values()
                ),
                custom_id=f"swreb:rebel-action:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = callback
            self.add_item(button)

    async def show_next_step(self, interaction: discord.Interaction, game: dict[str, Any]) -> None:
        remaining = game["rebel_deployment"]["remaining"]
        if any(count > 0 for count in remaining.values()):
            system = next(item for item in game["map_state"]["systems"] if item["id"] == self.system_id)
            await interaction.response.edit_message(
                content=f"Selected system: **{system['name']}**\n\n{rebel_deployment_text(game)}",
                view=RebelUnitsView(self.game_number, self.system_id),
            )
            return
        await interaction.response.edit_message(
            content="All Rebel units have been deployed.",
            view=RebelDeploymentDoneView(self.game_number),
        )
        await post_deployment_map(interaction.message.channel, game, "rebel_deployment")

    def unit_callback(self, unit_name: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("rebel_id"):
                await interaction.response.send_message(
                    "Only the Rebel player can manage Rebel deployment.", ephemeral=True
                )
                return
            remaining = game["rebel_deployment"]["remaining"]
            if remaining.get(unit_name, 0) <= 0:
                await interaction.response.send_message("No units of that type remain.", ephemeral=True)
                return
            system = next(item for item in game["map_state"]["systems"] if item["id"] == self.system_id)
            deployed = system.setdefault("rebel units", {})
            deployed[unit_name] = deployed.get(unit_name, 0) + 1
            remaining[unit_name] -= 1
            game["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_games()
            save_game_data(game)
            await self.show_next_step(interaction, game)
        return callback

    async def dump_remaining(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message(
                "Only the Rebel player can manage Rebel deployment.", ephemeral=True
            )
            return
        remaining = game["rebel_deployment"]["remaining"]
        base = next(item for item in game["map_state"]["systems"] if item["id"] == "rebel-base")
        deployed = base.setdefault("rebel units", {})
        for unit_name, count in remaining.items():
            if count > 0:
                deployed[unit_name] = deployed.get(unit_name, 0) + count
        for unit_name in list(remaining.keys()):
            remaining[unit_name] = 0
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_games()
        save_game_data(game)
        await self.show_next_step(interaction, game)

    async def pick_system(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("rebel_id"):
            await interaction.response.send_message("Only the Rebel player can manage deployment.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content="Choose a Rebel deployment area (Reb's can deploy units to any one system AND/OR the base):",
            view=RebelGalaxyView(self.game_number),
        )

    async def reset(self, interaction: discord.Interaction) -> None:
        await handle_rebel_deployment_reset(interaction, self.game_number)

    async def complete(self, interaction: discord.Interaction) -> None:
        await handle_rebel_deployment_complete(interaction, self.game_number)


class RebelDeploymentDoneView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        for label, callback, style in (
            ("Reset deployment", self.reset, discord.ButtonStyle.danger),
            ("Deployment complete", self.complete, discord.ButtonStyle.success),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"swreb:rebel-done-action:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = callback
            self.add_item(button)

    async def reset(self, interaction: discord.Interaction) -> None:
        await handle_rebel_deployment_reset(interaction, self.game_number)

    async def complete(self, interaction: discord.Interaction) -> None:
        await handle_rebel_deployment_complete(interaction, self.game_number)


async def handle_rebel_deployment_reset(interaction: discord.Interaction, game_number: int) -> None:
    game = games["games"].get(str(game_number))
    if game is None or interaction.user.id != game.get("rebel_id"):
        await interaction.response.send_message("Only the Rebel player can manage deployment.", ephemeral=True)
        return
    reset_rebel_deployment(game)
    save_games()
    save_game_data(game)
    await interaction.response.edit_message(
        content="Rebel deployment reset. Choose a deployment area:",
        view=RebelGalaxyView(game_number),
    )


async def handle_rebel_deployment_complete(interaction: discord.Interaction, game_number: int) -> None:
    game = games["games"].get(str(game_number))
    if game is None or interaction.user.id != game.get("rebel_id"):
        await interaction.response.send_message("Only the Rebel player can manage deployment.", ephemeral=True)
        return
    game["rebel_deployment"]["complete"] = True
    game["updated_at"] = datetime.now(timezone.utc).isoformat()
    save_games()
    save_game_data(game)
    await interaction.response.edit_message(content="Rebel deployment complete.", view=None)
    public_thread = interaction.guild.get_thread(game["thread_ids"]["public"])
    if public_thread is not None:
        await publish_current_map(public_thread, game, "Rebel deployment is complete. Updated map:")
    action_cards = setup_rebel_action_cards(game)
    empire_action_cards = setup_empire_action_cards(game)
    save_games()
    save_game_data(game)
    await post_action_cards(interaction.message.channel, action_cards, "Rebel action cards")
    empire_thread = interaction.guild.get_thread(game["thread_ids"]["empire"])
    if empire_thread is not None:
        await post_action_cards(empire_thread, empire_action_cards, "Imperial action cards")
    await interaction.message.channel.send(
        "Any immediate action cards?",
        view=RebelImmediateView(game["number"]),
    )


async def post_deployment_map(
    channel: discord.abc.Messageable, game: dict[str, Any], deployment_key: str = "deployment"
) -> None:
    previous_id = game[deployment_key].get("map_message_id")
    if previous_id:
        try:
            previous = await channel.fetch_message(previous_id)
            await previous.delete()
        except discord.NotFound:
            pass
    map_path = render_map(game)
    message = await channel.send(
        f"Current map after deployment:\n{phase_status_text(game)}",
        file=discord.File(map_path, filename="rebellion-map.png"),
    )
    game[deployment_key]["map_message_id"] = message.id
    save_games()
    save_game_data(game)


class DeploymentSystemsView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        game = games["games"][str(game_number)]
        for system in eligible_deployment_systems(game):
            button = discord.ui.Button(
                label=system["name"],
                style=discord.ButtonStyle.primary,
                custom_id=f"swreb:deploy-system:{game_number}:{system['id']}",
            )
            button.callback = self.system_callback(system["id"])
            self.add_item(button)

    def system_callback(self, system_id: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("empire_id"):
                await interaction.response.send_message(
                    "Only the Empire player can manage Imperial deployment.", ephemeral=True
                )
                return
            await interaction.response.edit_message(
                content=f"Selected system: **{system_id}**\n\n{deployment_text(game)}",
                view=DeploymentUnitsView(self.game_number, system_id),
            )
        return callback


class DeploymentUnitsView(discord.ui.View):
    def __init__(self, game_number: int, system_id: str):
        super().__init__(timeout=None)
        self.game_number = game_number
        self.system_id = system_id
        game = games["games"][str(game_number)]
        for unit_name in INITIAL_DEPLOYMENT:
            count = game["deployment"]["remaining"].get(unit_name, 0)
            button = discord.ui.Button(
                label=f"Deploy {unit_name}",
                style=discord.ButtonStyle.primary,
                disabled=count <= 0,
                custom_id=f"swreb:deploy-unit:{game_number}:{system_id}:{unit_name}",
            )
            button.callback = self.unit_callback(unit_name)
            self.add_item(button)
        for unit_name, amount in (("Storm Trooper", 2), ("TIE Fighter", 2)):
            available = game["deployment"]["remaining"].get(unit_name, 0)
            button = discord.ui.Button(
                label=f"Deploy {amount} {unit_name}s",
                style=discord.ButtonStyle.primary,
                disabled=available < amount,
                custom_id=f"swreb:deploy-bulk:{game_number}:{system_id}:{unit_name}:{amount}",
            )
            button.callback = self.bulk_unit_callback(unit_name, amount)
            self.add_item(button)
        undo = discord.ui.Button(
            label="Undo placement",
            style=discord.ButtonStyle.secondary,
            disabled=not game["deployment"].get("history"),
            custom_id=f"swreb:deploy-action:{game_number}:undo-placement",
        )
        undo.callback = self.undo_placement
        self.add_item(undo)
        for label, callback, style in (
            ("Pick a different system", self.pick_system, discord.ButtonStyle.secondary),
            ("Reset deployment", self.reset, discord.ButtonStyle.danger),
            ("Deployment complete", self.complete, discord.ButtonStyle.success),
        ):
            button = discord.ui.Button(
                label=label,
                style=style,
                disabled=label == "Deployment complete" and any(
                    count > 0 for count in game["deployment"]["remaining"].values()
                ),
                custom_id=f"swreb:deploy-action:{game_number}:{label.lower().replace(' ', '-')}",
            )
            button.callback = callback
            self.add_item(button)

    def unit_callback(self, unit_name: str):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("empire_id"):
                await interaction.response.send_message(
                    "Only the Empire player can manage Imperial deployment.", ephemeral=True
                )
                return
            remaining = game["deployment"]["remaining"]
            if remaining.get(unit_name, 0) <= 0:
                await interaction.response.send_message("No units of that type remain.", ephemeral=True)
                return
            system = next(item for item in game["map_state"]["systems"] if item["id"] == self.system_id)
            deployed = system.setdefault("imperial units", {})
            deployed[unit_name] = deployed.get(unit_name, 0) + 1
            remaining[unit_name] -= 1
            game["deployment"].setdefault("history", []).append(
                {"system_id": self.system_id, "unit": unit_name, "amount": 1}
            )
            game["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_games()
            save_game_data(game)
            await interaction.response.edit_message(
                content=f"Selected system: **{system['name']}**\n\n{deployment_text(game)}",
                view=DeploymentUnitsView(self.game_number, self.system_id),
            )
        return callback

    def bulk_unit_callback(self, unit_name: str, amount: int):
        async def callback(interaction: discord.Interaction) -> None:
            game = games["games"].get(str(self.game_number))
            if game is None or interaction.user.id != game.get("empire_id"):
                await interaction.response.send_message(
                    "Only the Empire player can manage Imperial deployment.", ephemeral=True
                )
                return
            remaining = game["deployment"]["remaining"]
            if remaining.get(unit_name, 0) < amount:
                await interaction.response.send_message("Not enough units of that type remain.", ephemeral=True)
                return
            system = next(item for item in game["map_state"]["systems"] if item["id"] == self.system_id)
            deployed = system.setdefault("imperial units", {})
            deployed[unit_name] = deployed.get(unit_name, 0) + amount
            remaining[unit_name] -= amount
            game["deployment"].setdefault("history", []).append(
                {"system_id": self.system_id, "unit": unit_name, "amount": amount}
            )
            game["updated_at"] = datetime.now(timezone.utc).isoformat()
            save_games()
            save_game_data(game)
            await interaction.response.edit_message(
                content=f"Selected system: **{system['name']}**\n\n{deployment_text(game)}",
                view=DeploymentUnitsView(self.game_number, self.system_id),
            )
        return callback

    async def undo_placement(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("empire_id"):
            await interaction.response.send_message(
                "Only the Empire player can manage Imperial deployment.", ephemeral=True
            )
            return
        deployment = game["deployment"]
        history = deployment.get("history") or []
        if deployment.get("complete") or not history:
            await interaction.response.send_message("There is no placement to undo.", ephemeral=True)
            return
        last = history[-1]
        system = next(item for item in game["map_state"]["systems"] if item["id"] == last["system_id"])
        deployed = system.setdefault("imperial units", {})
        amount = int(last["amount"])
        if deployed.get(last["unit"], 0) < amount:
            await interaction.response.send_message(
                f"Cannot undo: {system['name']} no longer has {amount} {last['unit']}.", ephemeral=True
            )
            return
        history.pop()
        deployed[last["unit"]] -= amount
        if deployed[last["unit"]] == 0:
            del deployed[last["unit"]]
        deployment["remaining"][last["unit"]] = deployment["remaining"].get(last["unit"], 0) + amount
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        save_games()
        save_game_data(game)
        current = next(item for item in game["map_state"]["systems"] if item["id"] == self.system_id)
        await interaction.response.edit_message(
            content=(
                f"Undid placement of {amount} {last['unit']} in **{system['name']}**.\n"
                f"Selected system: **{current['name']}**\n\n{deployment_text(game)}"
            ),
            view=DeploymentUnitsView(self.game_number, self.system_id),
        )

    async def pick_system(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("empire_id"):
            await interaction.response.send_message("Only the Empire player can manage deployment.", ephemeral=True)
            return
        # Respond before rendering: map rendering/upload can exceed Discord's 3s interaction window.
        await interaction.response.edit_message(
            content="Choose a system for Imperial deployment:",
            view=DeploymentSystemsView(self.game_number),
        )
        await post_deployment_map(interaction.message.channel, game)

    async def reset(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("empire_id"):
            await interaction.response.send_message("Only the Empire player can manage deployment.", ephemeral=True)
            return
        previous_id = game["deployment"].get("map_message_id")
        if previous_id:
            try:
                previous = await interaction.message.channel.fetch_message(previous_id)
                await previous.delete()
            except discord.NotFound:
                pass
        reset_deployment(game)
        game["deployment"]["map_message_id"] = None
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(
            content="Deployment reset. Choose a system for Imperial deployment:",
            view=DeploymentSystemsView(self.game_number),
        )

    async def complete(self, interaction: discord.Interaction) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None or interaction.user.id != game.get("empire_id"):
            await interaction.response.send_message("Only the Empire player can manage deployment.", ephemeral=True)
            return
        game["deployment"]["complete"] = True
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        game.setdefault("round_state", {})["active_side"] = "rebel"
        save_games()
        save_game_data(game)
        await interaction.response.edit_message(
            content="Imperial deployment complete.",
            view=None,
        )
        public_thread = await get_game_thread(interaction.guild, game, "public")
        if public_thread is not None:
            await publish_current_map(
                public_thread,
                game,
                "Imperial deployment is complete. Current map:",
            )
        rebel_thread = interaction.guild.get_thread(game["thread_ids"]["rebel"])
        empire_thread = interaction.guild.get_thread(game["thread_ids"]["empire"])
        if empire_thread is not None:
            await empire_thread.send("waiting for opponent")
        if rebel_thread is not None:
            objective = setup_rebel_objectives(game)
            save_games()
            save_game_data(game)
            objective_image = objective_image_path(objective)
            objective_text = (
                f"Your starting objective:\n\n**{objective['name']}**\n"
                f"{objective['rulesText']}"
            )
            if objective_image.exists():
                await rebel_thread.send(
                    objective_text,
                    file=discord.File(objective_image, filename=objective_image.name),
                )
            else:
                await rebel_thread.send(objective_text)
            await rebel_thread.send(
                "Proceed with initial deployment!\n\n"
                "BASE GAME UNITS:\n\n"
                "1 Corellian Corvette, 1 Rebel Transport, 2 X-wings, "
                "2 Y-wings, 6 Rebel Troopers, and 2 Airspeeders",
                view=RebelGalaxyView(game["number"]),
            )


async def finalize_side_assignment(guild: discord.Guild, game: dict[str, Any]) -> str | None:
    """Assign the rebel/empire threads and kick off deployment. Returns an error message, or None on success."""
    try:
        rebel_member = await guild.fetch_member(game["rebel_id"])
        empire_member = await guild.fetch_member(game["empire_id"])
    except discord.NotFound:
        game["rebel_id"] = None
        game["empire_id"] = None
        return "One of the players is no longer in the server."

    rebel_thread = guild.get_thread(game["thread_ids"]["rebel"])
    empire_thread = guild.get_thread(game["thread_ids"]["empire"])
    if rebel_thread is None or empire_thread is None:
        game["rebel_id"] = None
        game["empire_id"] = None
        return "A private side thread could not be found."

    await rebel_thread.add_user(rebel_member)
    await empire_thread.add_user(empire_member)
    game.setdefault("round_state", {})["active_side"] = "empire"
    save_games()
    save_game_data(game)
    public_thread = guild.get_thread(game["thread_ids"]["public"])
    if public_thread is not None:
        await publish_current_map(public_thread, game, "Initial setup is complete. Current map:")
    await empire_thread.send(
        "Proceed with initial deployment!\n\n"
        "BASE GAME UNITS:\n\n"
        "1 Death Star\n\n"
        "3 Star Destroyers\n\n"
        "3 Assault Carriers\n\n"
        "12 tie fighters\n\n"
        "12 storm troops\n\n"
        "5 AT-STs\n\n"
        "1 AT-AT",
        view=DeploymentSystemsView(game["number"]),
    )
    await rebel_thread.send("waiting for opponent")
    return None


class SideSelectionView(discord.ui.View):
    def __init__(self, game_number: int):
        super().__init__(timeout=None)
        self.game_number = game_number
        rebel_button = discord.ui.Button(
            label="Rebel",
            style=discord.ButtonStyle.danger,
            custom_id=f"swreb:side:{game_number}:rebel",
        )
        empire_button = discord.ui.Button(
            label="Empire",
            style=discord.ButtonStyle.primary,
            custom_id=f"swreb:side:{game_number}:empire",
        )
        random_button = discord.ui.Button(
            label="Random",
            style=discord.ButtonStyle.secondary,
            custom_id=f"swreb:side:{game_number}:random",
        )
        rebel_button.callback = self.rebel_button
        empire_button.callback = self.empire_button
        random_button.callback = self.random_button
        self.add_item(rebel_button)
        self.add_item(empire_button)
        self.add_item(random_button)

    async def select_side(self, interaction: discord.Interaction, side: str) -> None:
        game = games["games"].get(str(self.game_number))
        if game is None:
            await interaction.response.send_message("This game is no longer available.", ephemeral=True)
            return

        player_ids = {game["created_by"], game["opponent_id"]}
        if interaction.user.id not in player_ids:
            await interaction.response.send_message("Only the two invited players can select a side.", ephemeral=True)
            return
        if game.get("rebel_id") or game.get("empire_id"):
            await interaction.response.send_message("A side has already been selected for this game.", ephemeral=True)
            return

        selected_id = interaction.user.id
        other_id = next(player_id for player_id in player_ids if player_id != selected_id)
        if side == "random":
            rebel_id, empire_id = secrets.choice(
                [(selected_id, other_id), (other_id, selected_id)]
            )
        else:
            rebel_id = selected_id if side == "rebel" else other_id
            empire_id = other_id if side == "rebel" else selected_id
        game["rebel_id"] = rebel_id
        game["empire_id"] = empire_id
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        for player in game["players"].values():
            player["side"] = "rebel" if player["id"] == rebel_id else "empire"
        initialize_game_map(game)

        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("This button must be used in the game server.", ephemeral=True)
            return
        await interaction.response.defer()
        error = await finalize_side_assignment(guild, game)
        if error is not None:
            await interaction.edit_original_response(content=error, view=None)
            return

        await interaction.edit_original_response(
            content=(
                f"Game created: **{game['prefix']}-{game['name']}**\n"
                f"Rebel: <@{game['rebel_id']}> | Empire: <@{game['empire_id']}>"
            ),
            embed=game_embed(game),
            view=None,
        )

    async def rebel_button(self, interaction: discord.Interaction) -> None:
        await self.select_side(interaction, "rebel")

    async def empire_button(self, interaction: discord.Interaction) -> None:
        await self.select_side(interaction, "empire")

    async def random_button(self, interaction: discord.Interaction) -> None:
        await self.select_side(interaction, "random")


@bot.event
async def on_ready() -> None:
    for game in games["games"].values():
        if not game.get("rebel_id") and not game.get("empire_id"):
            bot.add_view(SideSelectionView(game["number"]))
        elif game.get("rebel_id") and game.get("empire_id"):
            for menu_phase in MainMenuView.PHASE_OPTIONS:
                bot.add_view(MainMenuView(game["number"], menu_phase))
            bot.add_view(DrawCardsView(game["number"]))
            if production_state(game) is not None:
                bot.add_view(ProductionView(game["number"]))
            if queue_deploy_state(game) is not None:
                bot.add_view(QueueDeployView(game["number"]))
            round_state = game.get("round_state", {})
            assignment = round_state.get("leader_assignment")
            if isinstance(assignment, dict):
                screen = assignment.get("screen")
                if screen == "mission-list":
                    bot.add_view(LeaderMissionListView(game["number"]))
                elif screen == "leader-choice":
                    bot.add_view(
                        LeaderChoiceView(
                            game["number"],
                            assignment.get("leader_choice_back", "missions"),
                        )
                    )
                elif screen == "assignment-actions":
                    bot.add_view(LeaderAssignmentActionsView(game["number"]))
            recruitment = round_state.get("recruitment")
            if isinstance(recruitment, dict):
                stage = recruitment.get("stage")
                if stage == "choose_cards":
                    for side, card_id in recruitment.get("chosen", {}).items():
                        if card_id is None:
                            bot.add_view(
                                RecruitActionCardView(
                                    game["number"], side, recruitment["offers"][side]
                                )
                            )
                elif stage in ("rebel_leader", "empire_leader"):
                    side = stage.split("_")[0]
                    card = card_by_id(recruitment["chosen"][side])
                    bot.add_view(
                        RecruitLeaderView(
                            game["number"], side, card.get("leaderRequirement", []), game
                        )
                    )
            phase = round_state.get("phase")
            if phase == "awaiting_end_round_confirmation":
                bot.add_view(EndRoundConfirmView(game["number"]))
            elif phase == "rebel_rapid_prompt":
                bot.add_view(RebelRapidPromptView(game["number"]))
            elif phase == "rebel_rapid_choice":
                bot.add_view(RebelRapidActionView(game["number"]))
            elif phase == "rapid_move_base":
                rapid = round_state.get("rapid_state") or {}
                for probe_id in rapid.get("revealed_probes", []):
                    bot.add_view(ProbeBaseChoiceView(game["number"], probe_id))
                bot.add_view(ProbeBaseChoiceView(game["number"], "keep"))
            elif phase == "rapid_move_five":
                rapid = round_state.get("rapid_state") or {}
                page = int(rapid.get("page", 0))
                selected_system_id = rapid.get("selected_system_id")
                if selected_system_id:
                    bot.add_view(
                        MoveFiveUnitsView(game["number"], selected_system_id, page)
                    )
                else:
                    bot.add_view(MoveFiveSystemsView(game["number"], page))
            elif phase == "rebel_scoring_prompt":
                bot.add_view(RebelScoringPromptView(game["number"]))
            elif phase == "rebel_scoring":
                bot.add_view(
                    ObjectiveScoringView(game["number"], int(round_state.get("objective_page", 0)))
                )
    synced = await bot.tree.sync()
    log.info("Logged in as %s; synced %d commands", bot.user, len(synced))


@bot.tree.command(name="start-game", description="Create a channel and player threads for a game.")
@app_commands.describe(
    game_name="A short name for this game",
    opponent="The other player to invite. Leave blank to play both sides yourself.",
)
async def start_game(
    interaction: discord.Interaction,
    game_name: str,
    opponent: discord.Member | None = None,
) -> None:
    if interaction.guild is None or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message("Run this command in a server text channel.", ephemeral=True)
        return
    solo = opponent is None
    if not solo and (opponent.bot or opponent.id == interaction.user.id):
        await interaction.response.send_message("Choose another human player.", ephemeral=True)
        return

    category = discord.utils.get(interaction.guild.categories, name="gamez")
    if category is None:
        await interaction.response.send_message(
            'The server must have an existing category named "gamez".',
            ephemeral=True,
        )
        return

    # Channel/thread creation and game setup can take longer than Discord's
    # 3-second initial response window, so acknowledge the interaction now and
    # report the outcome via followups instead of a second initial response.
    await interaction.response.defer(ephemeral=True, thinking=True)

    number = int(games["next_number"])
    games["next_number"] = number + 1
    prefix = game_prefix(number)
    name = safe_name(game_name)
    overwrites = {
        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=True),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
    }
    if not solo:
        overwrites[opponent] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
    try:
        channel = await interaction.guild.create_text_channel(
            f"{prefix}-{name}",
            category=category,
            overwrites=overwrites,
            reason=f"Star Wars: Rebellion game {prefix}",
        )

        public_thread = await channel.create_thread(
            name=f"{prefix}-{name}-public",
            type=discord.ChannelType.public_thread,
            reason="Public game discussion thread",
        )
        rebel_thread = await channel.create_thread(
            name=f"{prefix}-{name}-rebel",
            type=discord.ChannelType.private_thread,
            invitable=False,
            reason="Private Rebel game thread",
        )
        empire_thread = await channel.create_thread(
            name=f"{prefix}-{name}-empire",
            type=discord.ChannelType.private_thread,
            invitable=False,
            reason="Private Empire game thread",
        )
    except discord.HTTPException as exc:
        await interaction.followup.send(
            f"Could not create the game channel/threads: {exc}",
            ephemeral=True,
        )
        return
    game = create_game_data(
        number,
        prefix,
        name,
        interaction.user,
        opponent,
        channel.id,
        {"public": public_thread.id, "rebel": rebel_thread.id, "empire": empire_thread.id},
    )
    game.update({
        "number": number,
        "channel_id": channel.id,
        "thread_ids": game["discord"]["thread_ids"],
        "rebel_id": None,
        "empire_id": None,
        "created_by": interaction.user.id,
        "opponent_id": interaction.user.id if solo else opponent.id,
    })
    games["games"][str(number)] = game
    save_games()
    save_game_data(game)

    if solo:
        # Same player controls both sides, so there is nothing to pick between.
        game["rebel_id"] = interaction.user.id
        game["empire_id"] = interaction.user.id
        game["updated_at"] = datetime.now(timezone.utc).isoformat()
        for player in game["players"].values():
            player["side"] = "rebel"
        game["players"]["player_two"]["side"] = "empire"
        initialize_game_map(game)
        await public_thread.send(
            f"Game created: **{prefix}-{name}**\n"
            f"Player: <@{interaction.user.id}> is playing both sides."
        )
        error = await finalize_side_assignment(interaction.guild, game)
        if error is not None:
            await interaction.followup.send(error, ephemeral=True)
            return
        await interaction.followup.send(
            f"Created {channel.mention} with public, Rebel-private, and Empire-private threads. "
            "You have been added to both private threads.",
            ephemeral=True,
        )
        return

    await public_thread.send(
        f"Game created: **{prefix}-{name}**\n"
        f"Players: <@{interaction.user.id}> and <@{opponent.id}>\n"
        "Either player can select a side below, or let the bot choose randomly.",
        view=SideSelectionView(number),
    )
    await interaction.followup.send(
        f"Created {channel.mention} with public, Rebel-private, and Empire-private threads. "
        f"{opponent.mention} has been invited.",
        ephemeral=True,
    )


state_group = app_commands.Group(name="game-state", description="Read or update the shared game state.")


@state_group.command(name="show", description="Show the current state for this game.")
async def state_show(interaction: discord.Interaction) -> None:
    game = game_for_channel(interaction.channel_id)
    if game is None:
        await interaction.response.send_message("This channel is not linked to a game.", ephemeral=True)
        return
    await interaction.response.send_message(embed=game_embed(game))


@state_group.command(name="set", description="Set a state field without enforcing game rules.")
@app_commands.describe(field="Field name, such as turn, phase, or notes", value="The new value")
async def state_set(interaction: discord.Interaction, field: str, value: str) -> None:
    game = game_for_channel(interaction.channel_id)
    if game is None:
        await interaction.response.send_message("This channel is not linked to a game.", ephemeral=True)
        return
    field = re.sub(r"[^a-zA-Z0-9_-]", "", field)
    if not field or len(field) > 40:
        await interaction.response.send_message("Use a simple field name.", ephemeral=True)
        return
    target = game["state"]
    for section_name in ("public_game_status", "private_game_status", "extra_tracking_data"):
        section = game.get(section_name, {})
        matching_field = next((key for key in section if key.lower() == field.lower()), None)
        if matching_field is None:
            for subsection in section.values():
                if isinstance(subsection, dict):
                    matching_field = next(
                        (key for key in subsection if key.lower() == field.lower()),
                        None,
                    )
                    if matching_field is not None:
                        section = subsection
                        break
        if matching_field is not None:
            target = section
            field = matching_field
            break
    target[field] = value[:2000]
    game["updated_at"] = datetime.now(timezone.utc).isoformat()
    save_games()
    save_game_data(game)
    await interaction.response.send_message(f"Updated `{field}` to `{value[:1000]}`.", ephemeral=True)


bot.tree.add_command(state_group)


@bot.tree.command(name="map", description="Post the current game map in this game channel or thread.")
async def show_map(interaction: discord.Interaction) -> None:
    game = game_for_channel(interaction.channel_id)
    if game is None:
        await interaction.response.send_message("This channel is not linked to a game.", ephemeral=True)
        return
    await interaction.response.defer(thinking=True)
    try:
        map_path = render_map(game)
    except FileNotFoundError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return
    await interaction.followup.send(
        f"Current map:\n{phase_status_text(game)}",
        file=discord.File(map_path, filename="rebellion-map.png"),
    )


@bot.tree.command(name="refresh", description="Refresh the public map and notify both players.")
async def refresh_game(interaction: discord.Interaction) -> None:
    game = game_for_channel(interaction.channel_id)
    if game is None:
        await interaction.response.send_message(
            "This channel is not linked to a game.",
            ephemeral=True,
        )
        return
    if interaction.guild is None:
        await interaction.response.send_message(
            "Use /refresh in the game server.",
            ephemeral=True,
        )
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        public_thread = await get_game_thread(interaction.guild, game, "public")
    except discord.NotFound:
        public_thread = None
    if public_thread is None:
        await interaction.followup.send(
            "The public game thread could not be found.",
            ephemeral=True,
        )
        return
    try:
        await publish_current_map(public_thread, game, "Current map (refreshed):")
    except FileNotFoundError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return
    missing_threads: list[str] = []
    for side in ("rebel", "empire"):
        try:
            thread = await get_game_thread(interaction.guild, game, side)
        except discord.NotFound:
            thread = None
        if thread is not None:
            await thread.send(
                f"Game refreshed. Turn {game['public_game_status'].get('turn_number', 1)}; "
                f"active side: {game.get('round_state', {}).get('active_side', 'rebel')}."
            )
        else:
            missing_threads.append(side)
    if missing_threads:
        await interaction.followup.send(
            "Public map refreshed, but the following private thread(s) could not be found: "
            + ", ".join(missing_threads),
            ephemeral=True,
        )
        return
    await interaction.followup.send("Public map refreshed; both players were notified.", ephemeral=True)


load_env_file(ROOT / ".env")
token = os.getenv(TOKEN_NAME)
if not token:
    raise RuntimeError(f"{TOKEN_NAME} is missing from {ROOT / '.env'}")

bot.run(token)
