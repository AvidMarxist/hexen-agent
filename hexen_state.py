"""HexenState dataclass: structured game state from ViZDoom + serialization for Claude."""

from dataclasses import dataclass, field
from typing import List, Optional, Tuple
import math
import numpy as np

from hexen_constants import (
    GV, WEAPONS, MAP_NAMES, get_hub_for_map, GRID_SIZE,
    ENEMY_NAMES, ALL_PICKUPS, DECORATIONS, ENEMIES,
)


@dataclass
class Enemy:
    """A detected enemy entity."""
    label_id: int
    name: str           # "Unknown" for most Hexen actors
    x: float
    y: float
    z: float
    distance: float     # from player
    angle: float        # relative to player's facing (degrees, -180 to 180)
    screen_x: float     # normalized screen X position (0-1, center=0.5)
    is_visible: bool    # currently in FOV and on screen


@dataclass
class Item:
    """A detected item/pickup."""
    label_id: int
    name: str
    x: float
    y: float
    z: float
    distance: float
    angle: float


@dataclass
class HexenState:
    """Structured snapshot of the game state."""
    # Vitals
    health: int = 100
    armor: int = 0
    blue_mana: int = 0
    green_mana: int = 0
    dead: bool = False

    # Position
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    angle: float = 0.0
    on_ground: bool = True
    vel_x: float = 0.0
    vel_y: float = 0.0

    # Weapons
    selected_weapon: int = 1
    selected_weapon_ammo: int = 0
    attack_ready: bool = True
    weapons_available: List[int] = field(default_factory=lambda: [1, 2])

    # Stats
    kill_count: int = 0
    item_count: int = 0
    secret_count: int = 0
    damage_taken_this_tic: int = 0
    hits_this_tic: int = 0

    # Map
    map_id: str = "MAP01"
    map_name: str = "Winnowing Hall"
    hub: int = 1

    # Player class (Fighter/Cleric/Mage)
    player_class: str = "Fighter"

    # Entities in view
    enemies: List[Enemy] = field(default_factory=list)
    items: List[Item] = field(default_factory=list)

    # Navigation context (filled by Navigator)
    depth_center: float = 0.0       # depth at screen center
    depth_left: float = 0.0         # depth at left third
    depth_right: float = 0.0        # depth at right third
    wall_ahead: bool = False        # wall within CLOSE_DISTANCE at center
    open_left: bool = False         # open space to left
    open_right: bool = False        # open space to right
    stuck: bool = False             # no movement detected for STUCK_TICS
    exploration_pct: float = 0.0    # % of grid cells visited on this map

    # Tic tracking
    tic: int = 0
    total_tics: int = 0
    last_damage_tic: int = 0

    @staticmethod
    def from_vizdoom(state, map_id="MAP01", player_class="Fighter", tic=0,
                     prev_x=None, prev_y=None, prev_tic=0, stuck_counter=0):
        """Extract HexenState from a ViZDoom game state object.

        Args:
            state: vizdoom GameState from game.get_state()
            map_id: current map string
            player_class: "Fighter", "Cleric", or "Mage"
            tic: current tic counter
            prev_x, prev_y: previous position for stuck detection
            prev_tic: tic of last position check
            stuck_counter: accumulated stuck tics
        """
        if state is None:
            return HexenState(dead=True)

        gv = state.game_variables
        if gv is None or len(gv) == 0:
            return HexenState(dead=True)

        hs = HexenState()
        hs.health = int(gv[GV.HEALTH])
        hs.armor = int(gv[GV.ARMOR])
        hs.blue_mana = int(gv[GV.BLUE_MANA])
        hs.green_mana = int(gv[GV.GREEN_MANA])
        hs.dead = bool(gv[GV.DEAD])
        hs.x = gv[GV.POS_X]
        hs.y = gv[GV.POS_Y]
        hs.z = gv[GV.POS_Z]
        hs.angle = gv[GV.ANGLE]
        hs.on_ground = bool(gv[GV.ON_GROUND])
        hs.vel_x = gv[GV.VEL_X]
        hs.vel_y = gv[GV.VEL_Y]
        hs.selected_weapon = int(gv[GV.SEL_WEAPON])
        hs.selected_weapon_ammo = int(gv[GV.SEL_WEAPON_AMMO])
        hs.attack_ready = bool(gv[GV.ATTACK_READY])
        hs.kill_count = int(gv[GV.KILLCOUNT])
        hs.item_count = int(gv[GV.ITEMCOUNT])
        hs.secret_count = int(gv[GV.SECRETCOUNT])
        hs.damage_taken_this_tic = int(gv[GV.DAMAGE_TAKEN])
        hs.hits_this_tic = int(gv[GV.HIT_COUNT])

        # Available weapons
        hs.weapons_available = []
        for i, gv_idx in enumerate([GV.WEAPON0, GV.WEAPON1, GV.WEAPON2, GV.WEAPON3, GV.WEAPON4]):
            if gv[gv_idx]:
                hs.weapons_available.append(i)

        # Map info
        hs.map_id = map_id
        hs.map_name = MAP_NAMES.get(map_id, map_id)
        hs.hub = get_hub_for_map(map_id) or 1
        hs.player_class = player_class
        hs.tic = tic
        hs.total_tics = tic

        # Extract entities from objects_info (gives real Hexen actor names)
        # Note: objects_info returns ALL objects on the map, not just visible ones.
        # We filter by distance and FOV to approximate visibility.
        hs.enemies = []
        hs.items = []
        ENEMY_RANGE = 1500   # max distance to track enemies
        ITEM_RANGE = 800     # max distance to track items
        FOV_HALF = 60        # rough half-FOV in degrees for "visible" check

        # Build set of label IDs that are actually on screen (visible)
        visible_ids = set()
        if state.labels:
            for lbl in state.labels:
                visible_ids.add(lbl.object_id)

        if state.objects:
            for obj in state.objects:
                name = obj.name
                if name in DECORATIONS:
                    continue

                dist = _distance(hs.x, hs.y, obj.position_x, obj.position_y)
                rel_angle = _relative_angle(
                    hs.x, hs.y, hs.angle,
                    obj.position_x, obj.position_y
                )
                is_visible = obj.id in visible_ids
                in_fov = abs(rel_angle) < FOV_HALF

                if name in ENEMY_NAMES:
                    if dist > ENEMY_RANGE:
                        continue
                    # is_visible = actually rendered on screen (labels buffer)
                    # in_fov = within FOV angle (but could be behind wall)
                    # For combat decisions, only trust labels buffer for true visibility
                    hs.enemies.append(Enemy(
                        label_id=obj.id,
                        name=name,
                        x=obj.position_x,
                        y=obj.position_y,
                        z=obj.position_z,
                        distance=dist,
                        angle=rel_angle,
                        screen_x=0.5,
                        is_visible=is_visible,
                    ))
                elif name in ALL_PICKUPS:
                    if dist > ITEM_RANGE:
                        continue
                    hs.items.append(Item(
                        label_id=obj.id,
                        name=name,
                        x=obj.position_x,
                        y=obj.position_y,
                        z=obj.position_z,
                        distance=dist,
                        angle=rel_angle,
                    ))

        # Refine enemy screen positions from labels buffer
        if state.labels_buffer is not None and state.labels:
            label_screen_x = {}
            for lbl in state.labels:
                mask = (state.labels_buffer == lbl.value)
                if mask.any():
                    cols = np.where(mask)[1]
                    label_screen_x[lbl.object_id] = cols.mean() / state.labels_buffer.shape[1]
            for enemy in hs.enemies:
                if enemy.label_id in label_screen_x:
                    enemy.screen_x = label_screen_x[enemy.label_id]

        # Depth buffer analysis
        if state.depth_buffer is not None:
            db = state.depth_buffer
            h, w = db.shape
            mid_row = h // 2
            band = slice(mid_row - 10, mid_row + 10)
            hs.depth_center = float(np.mean(db[band, w//3:2*w//3]))
            hs.depth_left = float(np.mean(db[band, :w//3]))
            hs.depth_right = float(np.mean(db[band, 2*w//3:]))
            # Depth buffer is uint8 (0-127 typical range)
            hs.wall_ahead = hs.depth_center < 25
            hs.open_left = hs.depth_left > 35
            hs.open_right = hs.depth_right > 35

        return hs

    @property
    def visible_enemies(self):
        """Enemies that are actually visible (on screen via labels buffer, or very close)."""
        result = []
        for e in self.enemies:
            if e.is_visible and e.distance < 600:
                result.append(e)
            elif e.distance < 200:
                # Very close enemies are always "visible" even if labels miss them
                result.append(e)
        return result

    @property
    def in_combat(self):
        """True if visible enemies are nearby."""
        return len(self.visible_enemies) > 0

    @property
    def low_hp(self):
        """True if health is below 30%."""
        return self.health < 30

    @property
    def critical_hp(self):
        """True if health is below 15%."""
        return self.health < 15

    @property
    def speed(self):
        """Current movement speed."""
        return math.sqrt(self.vel_x**2 + self.vel_y**2)

    @property
    def grid_cell(self):
        """Current coarse grid cell for exploration tracking."""
        return (int(self.x) // GRID_SIZE, int(self.y) // GRID_SIZE)

    @property
    def closest_enemy(self):
        """Nearest visible enemy, or None."""
        visible = self.visible_enemies
        if not visible:
            return None
        return min(visible, key=lambda e: e.distance)

    @property
    def num_enemies(self):
        """Number of visible enemies."""
        return len(self.visible_enemies)

    def weapon_name(self):
        """Current weapon's display name."""
        cls_weapons = WEAPONS.get(self.player_class, {})
        wpn = cls_weapons.get(self.selected_weapon, {})
        return wpn.get("name", f"Weapon {self.selected_weapon}")

    def weapon_range(self):
        """Current weapon's range type ('melee' or 'ranged')."""
        cls_weapons = WEAPONS.get(self.player_class, {})
        wpn = cls_weapons.get(self.selected_weapon, {})
        return wpn.get("range", "melee")

    def has_ranged_weapon(self):
        """True if player has any ranged weapon available with ammo."""
        cls_weapons = WEAPONS.get(self.player_class, {})
        for slot in self.weapons_available:
            wpn = cls_weapons.get(slot, {})
            if wpn.get("range") == "ranged":
                mana_type = wpn.get("mana")
                cost = wpn.get("cost", 0)
                if mana_type is None:  # free ranged (Mage wand)
                    return True
                if mana_type == "blue" and self.blue_mana >= cost:
                    return True
                if mana_type == "green" and self.green_mana >= cost:
                    return True
                if mana_type == "both" and self.blue_mana >= cost and self.green_mana >= cost:
                    return True
        return False

    def best_ranged_slot(self):
        """Return slot number of best affordable ranged weapon, or None."""
        cls_weapons = WEAPONS.get(self.player_class, {})
        best = None
        for slot in sorted(self.weapons_available, reverse=True):
            wpn = cls_weapons.get(slot, {})
            if wpn.get("range") != "ranged":
                continue
            mana_type = wpn.get("mana")
            cost = wpn.get("cost", 0)
            can_afford = True
            if mana_type == "blue" and self.blue_mana < cost:
                can_afford = False
            if mana_type == "green" and self.green_mana < cost:
                can_afford = False
            if mana_type == "both" and (self.blue_mana < cost or self.green_mana < cost):
                can_afford = False
            if can_afford:
                best = slot
                break  # already sorted descending, first match is best
        return best


def serialize_for_claude(hs, hub_memory_str=""):
    """Compact text serialization of game state for Claude prompt.

    Target: ~400 chars, 5-6 lines. Claude doesn't need pixel data.
    """
    lines = []

    # Line 1: Map/class/vitals
    lines.append(
        f"{hs.map_id} {hs.map_name} Hub{hs.hub} | {hs.player_class} "
        f"HP{hs.health} Armor{hs.armor} BlueMana{hs.blue_mana} GreenMana{hs.green_mana} "
        f"Kills{hs.kill_count} Tic{hs.tic}"
    )

    # Line 2: Weapon + navigation
    nav_parts = []
    if hs.wall_ahead:
        nav_parts.append("WALL_AHEAD")
    if hs.open_left:
        nav_parts.append("OPEN_LEFT")
    if hs.open_right:
        nav_parts.append("OPEN_RIGHT")
    if hs.stuck:
        nav_parts.append("STUCK")
    nav_str = " ".join(nav_parts) if nav_parts else "clear"
    lines.append(
        f"Wpn:{hs.weapon_name()}(slot{hs.selected_weapon}) Ammo:{hs.selected_weapon_ammo} "
        f"AtkRdy:{'Y' if hs.attack_ready else 'N'} Nav:{nav_str} Explore:{hs.exploration_pct:.0f}%"
    )

    # Line 3: Enemies
    if hs.enemies:
        enemy_strs = []
        for e in sorted(hs.enemies, key=lambda e: e.distance)[:5]:
            direction = _angle_to_dir(e.angle)
            enemy_strs.append(f"{e.name}({e.distance:.0f}{direction})")
        lines.append(f"Enemies: {', '.join(enemy_strs)}")
    else:
        lines.append("Enemies: none")

    # Line 4: Weapons available
    cls_weapons = WEAPONS.get(hs.player_class, {})
    wpn_strs = []
    for slot in hs.weapons_available:
        wpn = cls_weapons.get(slot, {})
        name = wpn.get("name", f"W{slot}")
        short = name.split()[-1] if name else f"W{slot}"  # last word
        wpn_strs.append(f"{slot}:{short}")
    lines.append(f"Weapons: [{', '.join(wpn_strs)}]")

    # Line 5: Hub memory (if any)
    if hub_memory_str:
        lines.append(f"Memory: {hub_memory_str}")

    return "\n".join(lines)


def _distance(x1, y1, x2, y2):
    return math.sqrt((x2 - x1)**2 + (y2 - y1)**2)


def _relative_angle(px, py, p_angle, tx, ty):
    """Angle from player to target relative to player's facing.
    Returns degrees, -180 to 180. 0 = directly ahead.
    """
    abs_angle = math.degrees(math.atan2(ty - py, tx - px))
    rel = abs_angle - p_angle
    while rel > 180:
        rel -= 360
    while rel < -180:
        rel += 360
    return rel


def _angle_to_dir(angle):
    """Convert relative angle to compact direction string."""
    if -22.5 < angle <= 22.5:
        return "F"   # forward/ahead
    elif 22.5 < angle <= 67.5:
        return "FL"
    elif 67.5 < angle <= 112.5:
        return "L"
    elif 112.5 < angle <= 157.5:
        return "BL"
    elif -67.5 < angle <= -22.5:
        return "FR"
    elif -112.5 < angle <= -67.5:
        return "R"
    elif -157.5 < angle <= -112.5:
        return "BR"
    else:
        return "B"   # behind
