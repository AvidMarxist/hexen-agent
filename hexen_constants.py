"""Hexen game data: enemies, weapons, artifacts, hubs, ViZDoom button mapping."""

import vizdoom as vzd

# =============================================================================
# ViZDoom Button Layout
# =============================================================================
# Index into the action vector for make_action()
# Must match the order buttons are added in create_game()

BUTTONS = [
    vzd.Button.MOVE_FORWARD,      # 0
    vzd.Button.MOVE_BACKWARD,     # 1
    vzd.Button.MOVE_LEFT,         # 2
    vzd.Button.MOVE_RIGHT,        # 3
    vzd.Button.TURN_LEFT,         # 4
    vzd.Button.TURN_RIGHT,        # 5
    vzd.Button.ATTACK,            # 6
    vzd.Button.USE,               # 7
    vzd.Button.JUMP,              # 8
    vzd.Button.SELECT_NEXT_WEAPON,# 9
    vzd.Button.SELECT_PREV_WEAPON,# 10
    vzd.Button.SPEED,             # 11
    vzd.Button.SELECT_WEAPON1,    # 12
    vzd.Button.SELECT_WEAPON2,    # 13
    vzd.Button.SELECT_WEAPON3,    # 14
    vzd.Button.SELECT_WEAPON4,    # 15
    vzd.Button.TURN_LEFT_RIGHT_DELTA,  # 16 (continuous)
    vzd.Button.LOOK_UP_DOWN_DELTA,     # 17 (continuous)
]

NUM_BUTTONS = len(BUTTONS)

# Named indices for clarity
class Btn:
    FORWARD = 0
    BACKWARD = 1
    STRAFE_LEFT = 2
    STRAFE_RIGHT = 3
    TURN_LEFT = 4
    TURN_RIGHT = 5
    ATTACK = 6
    USE = 7
    JUMP = 8
    NEXT_WEAPON = 9
    PREV_WEAPON = 10
    SPEED = 11
    WEAPON1 = 12
    WEAPON2 = 13
    WEAPON3 = 14
    WEAPON4 = 15
    TURN_DELTA = 16  # continuous: negative=left, positive=right
    LOOK_DELTA = 17  # continuous: negative=up, positive=down


# =============================================================================
# Game Variable Layout
# =============================================================================
# Index into state.game_variables[] — must match add order in create_game()

GAME_VARS = [
    vzd.GameVariable.HEALTH,              # 0
    vzd.GameVariable.ARMOR,               # 1
    vzd.GameVariable.AMMO0,               # 2  (Blue Mana in Hexen)
    vzd.GameVariable.AMMO1,               # 3  (Green Mana in Hexen)
    vzd.GameVariable.AMMO2,               # 4  (combined/selected weapon ammo)
    vzd.GameVariable.KILLCOUNT,           # 5
    vzd.GameVariable.ITEMCOUNT,           # 6
    vzd.GameVariable.SECRETCOUNT,         # 7
    vzd.GameVariable.POSITION_X,          # 8
    vzd.GameVariable.POSITION_Y,          # 9
    vzd.GameVariable.POSITION_Z,          # 10
    vzd.GameVariable.ANGLE,               # 11
    vzd.GameVariable.SELECTED_WEAPON,     # 12
    vzd.GameVariable.SELECTED_WEAPON_AMMO,# 13
    vzd.GameVariable.DEAD,                # 14
    vzd.GameVariable.ATTACK_READY,        # 15
    vzd.GameVariable.DAMAGECOUNT,         # 16
    vzd.GameVariable.DAMAGE_TAKEN,        # 17
    vzd.GameVariable.HITCOUNT,            # 18
    vzd.GameVariable.WEAPON0,             # 19
    vzd.GameVariable.WEAPON1,             # 20
    vzd.GameVariable.WEAPON2,             # 21
    vzd.GameVariable.WEAPON3,             # 22
    vzd.GameVariable.WEAPON4,             # 23
    vzd.GameVariable.VELOCITY_X,          # 24
    vzd.GameVariable.VELOCITY_Y,          # 25
    vzd.GameVariable.ON_GROUND,           # 26
]

class GV:
    HEALTH = 0
    ARMOR = 1
    BLUE_MANA = 2
    GREEN_MANA = 3
    AMMO2 = 4
    KILLCOUNT = 5
    ITEMCOUNT = 6
    SECRETCOUNT = 7
    POS_X = 8
    POS_Y = 9
    POS_Z = 10
    ANGLE = 11
    SEL_WEAPON = 12
    SEL_WEAPON_AMMO = 13
    DEAD = 14
    ATTACK_READY = 15
    DAMAGE_COUNT = 16
    DAMAGE_TAKEN = 17
    HIT_COUNT = 18
    WEAPON0 = 19
    WEAPON1 = 20
    WEAPON2 = 21
    WEAPON3 = 22
    WEAPON4 = 23
    VEL_X = 24
    VEL_Y = 25
    ON_GROUND = 26


# =============================================================================
# Hexen Player Classes
# =============================================================================

PLAYER_CLASSES = {
    0: "Fighter",
    1: "Cleric",
    2: "Mage",
}

# Weapon names per class per slot
# Slot 1 = fist weapon (no mana), Slot 2 = basic (blue mana),
# Slot 3 = advanced (green mana), Slot 4 = ultimate (both mana)
WEAPONS = {
    "Fighter": {
        1: {"name": "Spiked Gauntlets", "mana": None, "range": "melee"},
        2: {"name": "Timon's Axe", "mana": "blue", "cost": 2, "range": "melee"},
        3: {"name": "Hammer of Retribution", "mana": "green", "cost": 3, "range": "ranged"},
        4: {"name": "Quietus", "mana": "both", "cost": 14, "range": "ranged"},
    },
    "Cleric": {
        1: {"name": "Mace of Contrition", "mana": None, "range": "melee"},
        2: {"name": "Serpent Staff", "mana": "blue", "cost": 1, "range": "ranged"},
        3: {"name": "Firestorm", "mana": "green", "cost": 4, "range": "ranged"},
        4: {"name": "Wraithverge", "mana": "both", "cost": 18, "range": "ranged"},
    },
    "Mage": {
        1: {"name": "Sapphire Wand", "mana": None, "range": "ranged"},
        2: {"name": "Frost Shards", "mana": "blue", "cost": 3, "range": "ranged"},
        3: {"name": "Arc of Death", "mana": "green", "cost": 5, "range": "ranged"},
        4: {"name": "Bloodscourge", "mana": "both", "cost": 15, "range": "ranged"},
    },
}

# Starting weapon slots per class
STARTING_WEAPONS = {
    "Fighter": [1, 2],  # Gauntlets + Axe
    "Cleric": [1, 2],   # Mace + Serpent Staff
    "Mage": [1, 2],     # Wand + Frost Shards
}


# =============================================================================
# Hexen Enemies (ViZDoom actor names from objects_info)
# =============================================================================
# Keys are the EXACT object_name strings ViZDoom returns.
# Threat levels: 1=trivial, 2=low, 3=medium, 4=high, 5=boss

ENEMIES = {
    "Ettin": {"threat": 2, "hp": 175, "melee": True, "ranged": False, "speed": "slow",
              "desc": "Two-headed brute, slow melee"},
    "FireDemon": {"threat": 3, "hp": 80, "melee": True, "ranged": True, "speed": "medium",
                  "desc": "Flying fire demon (Afrit), shoots fireballs"},
    "Centaur": {"threat": 3, "hp": 200, "melee": True, "ranged": False, "speed": "medium",
                "desc": "Shields against frontal attacks"},
    "CentaurLeader": {"threat": 4, "hp": 250, "melee": True, "ranged": True, "speed": "medium",
                      "desc": "Slaughtaur: armored centaur, reflects projectiles"},
    "Bishop": {"threat": 3, "hp": 130, "melee": False, "ranged": True, "speed": "medium",
               "desc": "Teleporting magic caster (Dark Bishop)"},
    "IceGuy": {"threat": 3, "hp": 120, "melee": True, "ranged": True, "speed": "fast",
               "desc": "Wendigo: ice creature, freezing attacks"},
    "Demon1": {"threat": 3, "hp": 250, "melee": True, "ranged": True, "speed": "medium",
               "desc": "Chaos Serpent, fire/poison breath"},
    "Demon2": {"threat": 4, "hp": 250, "melee": True, "ranged": True, "speed": "medium",
               "desc": "Brown Chaos Serpent, fire breath"},
    "SerpentLeader": {"threat": 2, "hp": 90, "melee": True, "ranged": False, "speed": "medium",
                      "desc": "Stalker leader, ambushes from water"},
    "Serpent": {"threat": 2, "hp": 90, "melee": True, "ranged": False, "speed": "medium",
                "desc": "Stalker, ambushes from water"},
    "Wraith": {"threat": 3, "hp": 150, "melee": True, "ranged": True, "speed": "fast",
               "desc": "Reiver: floating ghost, drains health"},
    "WraithBuried": {"threat": 3, "hp": 150, "melee": True, "ranged": True, "speed": "fast",
                     "desc": "Buried Reiver, emerges from ground"},
    # Bosses
    "DragonBall": {"threat": 5, "hp": 640, "melee": True, "ranged": True, "speed": "fast",
                   "desc": "Death Wyvern: flying dragon, fire breath"},
    "Heresiarch": {"threat": 5, "hp": 5000, "melee": True, "ranged": True, "speed": "medium",
                   "desc": "Boss: powerful sorcerer, summons bishops"},
    "Korax": {"threat": 5, "hp": 5000, "melee": True, "ranged": True, "speed": "medium",
              "desc": "Final boss: teleports, multiple attack types"},
}

# Set of all enemy actor names for quick lookup
ENEMY_NAMES = set(ENEMIES.keys())


# =============================================================================
# Hexen Artifacts / Items
# =============================================================================

ARTIFACTS = {
    # ViZDoom actor name → info
    "ArtiHealth": {"type": "heal", "value": 25, "priority": 8,
                   "desc": "Quartz Flask: restores 25 HP"},
    "ArtiSuperHealth": {"type": "heal", "value": 100, "priority": 9,
                        "desc": "Mystic Urn: full heal + boost to 200"},
    "ArtiPoisonBag": {"type": "offensive", "priority": 5,
                      "desc": "Flechette: class-specific poison/bomb"},
    "ArtiBoostArmor": {"type": "armor", "priority": 6,
                       "desc": "Dragonskin Bracers: +25 armor"},
    "ArtiTeleport": {"type": "escape", "priority": 4,
                     "desc": "Chaos Device: teleport to start"},
    "ArtiTeleportOther": {"type": "offensive", "priority": 3,
                          "desc": "Banishment Device: teleport enemies"},
    "ArtiFly": {"type": "flight", "priority": 7,
                "desc": "Wings of Wrath: grants flight"},
    "ArtiTorch": {"type": "light", "priority": 2,
                  "desc": "Torch: illuminates dark areas"},
    "ArtiInvulnerability": {"type": "defensive", "priority": 10,
                            "desc": "Icon of Defender: invulnerability"},
    "ArtiSpeedBoots": {"type": "movement", "priority": 6,
                       "desc": "Boots of Speed: double speed"},
    "ArtiDarkServant": {"type": "summon", "priority": 7,
                        "desc": "Dark Servant: summons Minotaur"},
}

# Items the bot should pick up (ViZDoom actor names)
PICKUP_ITEMS = {
    "CrystalVial": {"type": "heal", "value": 10, "priority": 3,
                    "desc": "Crystal Vial: restores 10 HP"},
    "Mana1": {"type": "mana_blue", "value": 15, "priority": 5,
              "desc": "Blue Mana"},
    "Mana2": {"type": "mana_green", "value": 15, "priority": 5,
              "desc": "Green Mana"},
    "Mana3": {"type": "mana_both", "value": 20, "priority": 6,
              "desc": "Combined Mana"},
    "MeshArmor": {"type": "armor", "value": 10, "priority": 4,
                  "desc": "Mesh Armor"},
    "FalconShield": {"type": "armor", "value": 15, "priority": 5,
                     "desc": "Falcon Shield"},
    "PlatinumHelm": {"type": "armor", "value": 20, "priority": 6,
                     "desc": "Platinum Helm"},
    "AmuletOfWarding": {"type": "armor", "value": 25, "priority": 7,
                        "desc": "Amulet of Warding"},
}

# Weapon pickups (ViZDoom actor names)
WEAPON_PICKUPS = {
    "FWeapAxe": "Fighter Axe",
    "FWeapHammer": "Fighter Hammer",
    "CWeapStaff": "Cleric Serpent Staff",
    "CWeapFlame": "Cleric Firestorm",
    "MWeapFrost": "Mage Frost Shards",
    "MWeapLightning": "Mage Arc of Death",
}

# Key pickups
KEY_PICKUPS = {
    "KeyEmerald": "Emerald Key",
    "KeySilver": "Silver Key",
    "KeyFire": "Fire Key",
    "KeySteel": "Steel Key",
    "KeyCave": "Cave Key",
    "KeyCastle": "Castle Key",
    "KeySwamp": "Swamp Key",
    "KeyDungeon": "Dungeon Key",
    "KeyAxe": "Axe Key",
    "KeyHorn": "Horn Key",
}

# Weapon piece pickups (for ultimate weapons)
WEAPON_PIECES = {
    "FWeaponPiece1": "Fighter Quietus Piece 1",
    "FWeaponPiece2": "Fighter Quietus Piece 2",
    "FWeaponPiece3": "Fighter Quietus Piece 3",
    "CWeaponPiece1": "Cleric Wraithverge Piece 1",
    "CWeaponPiece2": "Cleric Wraithverge Piece 2",
    "CWeaponPiece3": "Cleric Wraithverge Piece 3",
    "MWeaponPiece1": "Mage Bloodscourge Piece 1",
    "MWeaponPiece2": "Mage Bloodscourge Piece 2",
    "MWeaponPiece3": "Mage Bloodscourge Piece 3",
}

# Puzzle items
PUZZLE_ITEMS = {
    "PuzzFlameMask": "Flame Mask",
    "PuzzGemBig1": "Ruby Planet",
    "PuzzGemBig2": "Emerald Planet",
    "PuzzGemBig3": "Sapphire Planet",
    "PuzzBook1": "Daemon Codex",
    "PuzzBook2": "Liber Oscura",
    "PuzzSkull": "Yorick's Skull",
    "PuzzGear1": "Clock Gear (steel)",
    "PuzzGear2": "Clock Gear (bronze)",
    "PuzzGear3": "Clock Gear (brass)",
    "PuzzGear4": "Clock Gear (silver)",
}

# All desirable pickups for bot targeting
ALL_PICKUPS = set(ARTIFACTS.keys()) | set(PICKUP_ITEMS.keys()) | \
              set(WEAPON_PICKUPS.keys()) | set(KEY_PICKUPS.keys()) | \
              set(WEAPON_PIECES.keys()) | set(PUZZLE_ITEMS.keys())

# Decoration objects to IGNORE (not enemies, not pickups)
DECORATIONS = {
    "BrassTorch", "ZBell", "ZChandelier", "ZCorpseHanging", "ZCorpseKabob",
    "ZMossCeiling1", "ZMossCeiling2", "ZRock1", "ZRock2", "ZRock3", "ZRock4",
    "ZRockBlack", "ZRockBrown1", "ZRubble3", "ZStalactiteSmall",
    "ZStalactiteIceLarge", "ZStalactiteIceMedium", "ZStalactiteIceSmall",
    "ZStalagmiteMedium", "ZStalagmitePillar", "ZStalagmiteLarge",
    "ZStalagmiteIceLarge", "ZStalagmiteIceMedium", "ZStalagmiteIceSmall",
    "ZStatueGargoyleGreenTall", "ZStatueGargoyleGreenShort",
    "ZStatueGargoyleBlueTall", "ZStatueGargoyleBlueShort",
    "ZStatueGargoyleDarkRedTall", "ZStatueGargoyleDarkRedShort",
    "ZStatueGargoyleRedTall", "ZStatueGargoyleRedShort",
    "ZStatueGargoyleRustTall", "ZStatueGargoyleRustShort",
    "ZStatueGargoyleStripeTall", "ZStatueGargoyleTanTall", "ZStatueGargoyleTanShort",
    "ZTreeLarge1", "ZTreeLarge2", "ZXmasTree", "ZStumpBare", "ZStumpBurned",
    "ZTwinedTorch", "ZTwinedTorchUnlit", "ZWallTorch", "ZWallTorchUnlit",
    "ZBannerTattered", "ZFireBull", "FireThing",
    "Pottery1", "Pottery2", "Pottery3", "TreeDestructible",
    "TeleSmoke", "BloodPool", "MapSpotGravity",
    "FighterPlayer", "ClericPlayer", "MagePlayer",  # player actors
}


# =============================================================================
# Hexen Hub Structure
# =============================================================================
# Hexen uses 5 hubs, each with multiple interconnected maps.
# Hub transitions preserve state (killed enemies stay dead, items stay picked up).

HUBS = {
    1: {
        "name": "Seven Portals",
        "maps": {
            "MAP01": "Winnowing Hall",
            "MAP02": "Seven Portals",
            "MAP03": "Guardian of Ice",
            "MAP04": "Guardian of Fire",
            "MAP05": "Guardian of Steel",
            "MAP13": "Shadow Wood entrance",
        },
        "start": "MAP01",
    },
    2: {
        "name": "Shadow Wood",
        "maps": {
            "MAP06": "Bright Crucible (entrance)",
            "MAP07": "Shadow Wood",
            "MAP08": "Sacred Grove",
            "MAP09": "Hypostyle",
            "MAP10": "Darkmere",
            "MAP11": "Caves of Circe",
            "MAP12": "Wastelands",
        },
        "start": "MAP06",
    },
    3: {
        "name": "Heresiarch's Seminary",
        "maps": {
            "MAP13": "Heresiarch's Seminary",
            "MAP21": "Forsaken Outpost",
            "MAP22": "Castle of Grief",
            "MAP23": "Gibbet",
        },
        "start": "MAP13",
    },
    4: {
        "name": "Castle of Grief",
        "maps": {
            "MAP27": "Deathwind Chapel",
            "MAP28": "Orchard of Lamentations",
            "MAP29": "Silent Refectory",
            "MAP30": "Dungeon",
        },
        "start": "MAP27",
    },
    5: {
        "name": "Necropolis",
        "maps": {
            "MAP33": "Vivarium",
            "MAP34": "Dark Crucible (Korax)",
        },
        "start": "MAP33",
    },
}

# Flat map name lookup
MAP_NAMES = {}
for hub_num, hub in HUBS.items():
    for map_id, name in hub["maps"].items():
        MAP_NAMES[map_id] = name

def get_hub_for_map(map_id):
    """Return hub number for a given map ID, or None."""
    for hub_num, hub in HUBS.items():
        if map_id in hub["maps"]:
            return hub_num
    return None


# =============================================================================
# Hexen Keys
# =============================================================================
# Hexen uses keys that are specific to each hub.

KEYS = {
    "Emerald Key": "steel",
    "Silver Key": "cave",
    "Fire Key": "fire",
    "Horn Key": "horn",
    "Cave Key": "cave",
    "Castle Key": "castle",
    "Swamp Key": "swamp",
    "Rusty Key": "dungeon",
    "Dungeon Key": "dungeon",
    "Axe Key": "axe",
}


# =============================================================================
# Difficulty / Skill Levels
# =============================================================================

SKILL_LEVELS = {
    1: "Trainer",
    2: "Easy",
    3: "Normal",
    4: "Hard",
    5: "Nightmare",
}
DEFAULT_SKILL = 3


# =============================================================================
# Action Name → Vector Mapping (for Claude response parsing)
# =============================================================================

def make_action_vector(**kwargs):
    """Create a zero-filled action vector and set specified button indices."""
    vec = [0] * NUM_BUTTONS
    for btn_idx, val in kwargs.items():
        vec[int(btn_idx)] = val
    return vec


# Named action builders
def action_forward():
    v = [0] * NUM_BUTTONS; v[Btn.FORWARD] = 1; return v

def action_backward():
    v = [0] * NUM_BUTTONS; v[Btn.BACKWARD] = 1; return v

def action_strafe_left():
    v = [0] * NUM_BUTTONS; v[Btn.STRAFE_LEFT] = 1; return v

def action_strafe_right():
    v = [0] * NUM_BUTTONS; v[Btn.STRAFE_RIGHT] = 1; return v

def action_turn_left(speed=10):
    v = [0] * NUM_BUTTONS; v[Btn.TURN_DELTA] = -speed; return v

def action_turn_right(speed=10):
    v = [0] * NUM_BUTTONS; v[Btn.TURN_DELTA] = speed; return v

def action_attack():
    v = [0] * NUM_BUTTONS; v[Btn.ATTACK] = 1; return v

def action_use():
    v = [0] * NUM_BUTTONS; v[Btn.USE] = 1; return v

def action_jump():
    v = [0] * NUM_BUTTONS; v[Btn.JUMP] = 1; return v

def action_forward_attack():
    v = [0] * NUM_BUTTONS; v[Btn.FORWARD] = 1; v[Btn.ATTACK] = 1; return v

def action_run_forward():
    v = [0] * NUM_BUTTONS; v[Btn.FORWARD] = 1; v[Btn.SPEED] = 1; return v

def action_circle_strafe_left():
    v = [0] * NUM_BUTTONS; v[Btn.STRAFE_LEFT] = 1; v[Btn.ATTACK] = 1; return v

def action_circle_strafe_right():
    v = [0] * NUM_BUTTONS; v[Btn.STRAFE_RIGHT] = 1; v[Btn.ATTACK] = 1; return v

def action_backup_attack():
    v = [0] * NUM_BUTTONS; v[Btn.BACKWARD] = 1; v[Btn.ATTACK] = 1; return v

def action_select_weapon(slot):
    v = [0] * NUM_BUTTONS
    idx = {1: Btn.WEAPON1, 2: Btn.WEAPON2, 3: Btn.WEAPON3, 4: Btn.WEAPON4}.get(slot)
    if idx is not None:
        v[idx] = 1
    return v

def action_nothing():
    return [0] * NUM_BUTTONS

def action_forward_use():
    v = [0] * NUM_BUTTONS; v[Btn.FORWARD] = 1; v[Btn.USE] = 1; return v

def action_turn_around():
    v = [0] * NUM_BUTTONS; v[Btn.TURN_DELTA] = 180; return v


# Map from action name strings (Claude responses) → action vector builders
ACTION_MAP = {
    # Movement
    "forward": action_forward,
    "move_forward": action_forward,
    "backward": action_backward,
    "move_backward": action_backward,
    "back_up": action_backward,
    "strafe_left": action_strafe_left,
    "move_left": action_strafe_left,
    "strafe_right": action_strafe_right,
    "move_right": action_strafe_right,
    "turn_left": action_turn_left,
    "turn_right": action_turn_right,
    "turn_around": action_turn_around,
    "run_forward": action_run_forward,
    "run": action_run_forward,
    "jump": action_jump,
    # Combat
    "attack": action_attack,
    "fire": action_attack,
    "shoot": action_attack,
    "forward_attack": action_forward_attack,
    "charge": action_forward_attack,
    "circle_strafe_left": action_circle_strafe_left,
    "circle_left": action_circle_strafe_left,
    "circle_strafe_right": action_circle_strafe_right,
    "circle_right": action_circle_strafe_right,
    "retreat_attack": action_backup_attack,
    "backup_attack": action_backup_attack,
    "kite": action_backup_attack,
    # Weapons
    "weapon1": lambda: action_select_weapon(1),
    "weapon2": lambda: action_select_weapon(2),
    "weapon3": lambda: action_select_weapon(3),
    "weapon4": lambda: action_select_weapon(4),
    "select_weapon1": lambda: action_select_weapon(1),
    "select_weapon2": lambda: action_select_weapon(2),
    "select_weapon3": lambda: action_select_weapon(3),
    "select_weapon4": lambda: action_select_weapon(4),
    "melee": lambda: action_select_weapon(1),
    "fist": lambda: action_select_weapon(1),
    # Interaction
    "use": action_use,
    "activate": action_use,
    "open_door": action_forward_use,
    "press_switch": action_forward_use,
    # Idle
    "wait": action_nothing,
    "nothing": action_nothing,
    "idle": action_nothing,
}


# =============================================================================
# Constants for Navigation
# =============================================================================

GRID_SIZE = 512           # coarse grid cell size for exploration tracking (map units)
STUCK_THRESHOLD = 15.0    # movement less than this over N tics = stuck (map units)
STUCK_TICS = 105          # ~3 seconds at 35 tics/sec
TURN_SPEED = 15           # degrees per tic for turning
CLOSE_DISTANCE = 25       # "close to wall" threshold (depth buffer uint8, 0-127)
FAR_DISTANCE = 60         # "open space" threshold (depth buffer uint8)
ITEM_PICKUP_DISTANCE = 64 # distance to auto-pickup items


# =============================================================================
# Tic Rate
# =============================================================================

TICS_PER_SECOND = 35
