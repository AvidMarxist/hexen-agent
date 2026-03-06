"""HexenRuleBot: 4-layer priority decision tree for playing Hexen.

Layer 1 - SURVIVAL: heal, use defensive artifacts
Layer 2 - COMBAT: weapon selection, attack, strafe, advance
Layer 3 - INTERACTION: pick up items, activate switches/doors
Layer 4 - EXPLORATION: wall-following navigation
"""

import math
import random

from hexen_constants import (
    Btn, NUM_BUTTONS, WEAPONS, CLOSE_DISTANCE, TURN_SPEED,
    action_forward, action_backward, action_turn_left, action_turn_right,
    action_strafe_left, action_strafe_right, action_attack,
    action_forward_attack, action_circle_strafe_left, action_circle_strafe_right,
    action_backup_attack, action_use, action_forward_use, action_jump,
    action_select_weapon, action_run_forward, action_nothing, action_turn_around,
)
from hexen_nav import Navigator


class HexenRuleBot:
    """Decision-tree AI for Hexen. Handles ~90% of tics without Claude.

    The bot is competent but not strategic — it reacts to immediate threats
    and follows walls. Claude handles the hard decisions.
    """

    def __init__(self):
        self.navigator = Navigator()
        self.last_action = "idle"
        self.last_reason = ""
        self.combat_strafe_dir = 1  # 1=right, -1=left
        self.strafe_switch_tic = 0
        self.use_cooldown = 0       # tics since last USE press
        self.attack_tic = 0         # tic of last attack action
        self.weapon_switch_cooldown = 0
        self._item_target = None
        self._item_target_tic = 0
        self._blacklisted_items = set()
        self._combat_start_tic = 0
        self._combat_start_kills = 0
        self._combat_start_pos = (0, 0)
        self._combat_flee_until = 0

    def reset(self, map_id="MAP01"):
        """Reset bot state for new map/episode."""
        self.navigator.reset(map_id)
        self.last_action = "idle"
        self.last_reason = ""
        self.combat_strafe_dir = 1
        self.strafe_switch_tic = 0
        self.use_cooldown = 0
        self.attack_tic = 0
        self.weapon_switch_cooldown = 0
        self._item_target = None
        self._item_target_tic = 0
        self._blacklisted_items = set()
        self._combat_start_tic = 0
        self._combat_start_kills = 0
        self._combat_start_pos = (0, 0)
        self._combat_flee_until = 0

    def decide(self, hs):
        """Produce action vector for the current tic.

        Args:
            hs: HexenState snapshot

        Returns:
            (action_vector, reason_string)
        """
        if hs.dead:
            return action_nothing(), "dead"

        # Update navigation state
        is_stuck = self.navigator.update(hs)
        hs.stuck = is_stuck
        hs.exploration_pct = self.navigator.exploration_pct(hs.map_id)

        # Tick cooldowns
        if self.use_cooldown > 0:
            self.use_cooldown -= 1
        if self.weapon_switch_cooldown > 0:
            self.weapon_switch_cooldown -= 1

        # === Layer 1: SURVIVAL ===
        action, reason = self._survival(hs)
        if action is not None:
            self.last_action = reason
            self.last_reason = reason
            return action, reason

        # === Layer 2: COMBAT ===
        action, reason = self._combat(hs)
        if action is not None:
            self.last_action = reason
            self.last_reason = reason
            return action, reason

        # === Layer 3: INTERACTION ===
        action, reason = self._interaction(hs)
        if action is not None:
            self.last_action = reason
            self.last_reason = reason
            return action, reason

        # === Layer 4: EXPLORATION ===
        action, reason = self.navigator.navigate(hs)
        self.last_action = reason
        self.last_reason = reason
        return action, reason

    def _survival(self, hs):
        """Layer 1: Stay alive.

        - HP < 15% → try to use Icon of Defender (invulnerability)
        - HP < 30% + not in combat → use Quartz Flask / Mystic Urn
        - Taking damage + critical HP → flee (turn away + run)
        """
        if hs.critical_hp and hs.damage_taken_this_tic > 0:
            # Critical HP and actively taking damage: FLEE
            # Turn away from nearest enemy and run
            if hs.enemies:
                nearest = hs.closest_enemy
                if nearest:
                    # Turn opposite to enemy
                    if nearest.angle > 0:
                        return action_turn_right(TURN_SPEED), "FLEE: turn from enemy"
                    else:
                        return action_turn_left(TURN_SPEED), "FLEE: turn from enemy"
            return action_run_forward(), "FLEE: critical HP, running"

        if hs.low_hp and not hs.in_combat:
            # Low HP and safe: press USE to try inventory healing items
            # (Hexen uses inventory system for artifacts)
            if self.use_cooldown <= 0:
                self.use_cooldown = 35  # 1 second cooldown
                # Note: in Hexen, artifacts are activated differently than USE
                # USE primarily opens doors/switches. Artifact use would need
                # specific button handling if ViZDoom exposes it.
                pass

        return None, ""

    def _combat(self, hs):
        """Layer 2: Fight enemies.

        Priority:
        1. Select best weapon for the engagement
        2. If enemy far → use ranged weapon, advance
        3. If enemy mid → attack while strafing
        4. If enemy close → melee + circle strafe
        """
        if not hs.in_combat:
            # Not in immediate combat, but check for nearby enemies to hunt
            # Only hunt if we're not stuck and no wall blocking us
            if hs.enemies and not hs.stuck and not hs.wall_ahead:
                nearest_any = min(hs.enemies, key=lambda e: e.distance)
                if nearest_any.distance < 500:
                    # Enemy nearby — turn toward them to engage
                    if abs(nearest_any.angle) > 30:
                        if nearest_any.angle > 0:
                            return action_turn_left(min(TURN_SPEED * 2, abs(nearest_any.angle))), f"hunting enemy ({nearest_any.distance:.0f})"
                        else:
                            return action_turn_right(min(TURN_SPEED * 2, abs(nearest_any.angle))), f"hunting enemy ({nearest_any.distance:.0f})"
                    return action_run_forward(), f"hunting enemy ({nearest_any.distance:.0f})"
            return None, ""

        nearest = hs.closest_enemy
        if not nearest:
            return None, ""

        # Combat timeout: if we've been fighting at same position for 5+ seconds
        # without getting kills, disengage and explore elsewhere
        dx = hs.x - self._combat_start_pos[0]
        dy = hs.y - self._combat_start_pos[1]
        pos_moved = (dx*dx + dy*dy) > 10000  # moved > 100 units
        kills_made = hs.kill_count > self._combat_start_kills

        if kills_made or pos_moved or not hs.in_combat:
            # Reset combat timer on kills, position change, or leaving combat
            self._combat_start_tic = hs.tic
            self._combat_start_kills = hs.kill_count
            self._combat_start_pos = (hs.x, hs.y)
            self._combat_flee_until = 0
        elif hs.tic - self._combat_start_tic > 175:  # 5 seconds stuck in same fight
            # Disengage — flee for 3 seconds, skip all combat during flee
            self._combat_start_tic = hs.tic
            self._combat_flee_until = hs.tic + 105  # 3 seconds of fleeing
            return action_turn_around(), "combat timeout: fleeing"

        # If in flee mode, ignore combat and run
        if hs.tic < self._combat_flee_until:
            return action_run_forward(), "fleeing combat"

        dist = nearest.distance
        angle = nearest.angle

        # If enemy is far AND we're blocked by a wall, skip combat — let navigator handle it
        if dist > 400 and hs.wall_ahead:
            return None, ""

        # Weapon selection (with cooldown to avoid spam)
        if self.weapon_switch_cooldown <= 0:
            desired_slot = self._choose_weapon(hs, dist)
            if desired_slot is not None and desired_slot != hs.selected_weapon:
                self.weapon_switch_cooldown = 15  # ~0.4 sec
                return action_select_weapon(desired_slot), f"switch to weapon {desired_slot}"

        # First: face the enemy (fast tracking)
        if abs(angle) > 15:
            speed = min(TURN_SPEED * 2, abs(angle) * 0.8)
            if angle > 0:
                return action_turn_left(max(8, speed)), f"turning to enemy ({angle:.0f}°)"
            else:
                return action_turn_right(max(8, speed)), f"turning to enemy ({angle:.0f}°)"

        # Check if enemy is melee-only (like Ettin) — be more aggressive
        from hexen_constants import ENEMIES as ENEMY_DATA
        enemy_info = ENEMY_DATA.get(nearest.name, {})
        enemy_ranged = enemy_info.get("ranged", False)

        # Facing enemy, decide by distance
        if dist > 400:
            # Far: rush in attacking with run speed
            if hs.attack_ready:
                v = action_forward_attack()
                v[Btn.SPEED] = 1
                return v, f"charge-close ({dist:.0f})"
            return action_run_forward(), f"closing distance ({dist:.0f})"

        elif dist > 128:
            # Mid range: close to melee range while attacking
            if hs.weapon_range() == "melee":
                # Need to get closer for melee — charge in with speed
                if hs.attack_ready:
                    v = action_forward_attack()
                    v[Btn.SPEED] = 1
                    return v, f"charge attack ({dist:.0f})"
                return action_run_forward(), f"charging ({dist:.0f})"
            else:
                # Ranged weapon: strafe and shoot
                if hs.attack_ready:
                    if hs.tic - self.strafe_switch_tic > 70:
                        self.combat_strafe_dir *= -1
                        self.strafe_switch_tic = hs.tic
                    if self.combat_strafe_dir > 0:
                        return action_circle_strafe_right(), f"strafe-fire R ({dist:.0f})"
                    else:
                        return action_circle_strafe_left(), f"strafe-fire L ({dist:.0f})"
                return action_forward(), f"advancing ({dist:.0f})"

        else:
            # Close range (< 128): melee territory
            if hs.attack_ready:
                # Against melee enemies: stand and fight, occasional strafe
                if not enemy_ranged:
                    if hs.tic % 6 < 4:
                        return action_attack(), f"melee ({dist:.0f})"
                    # Slight strafe to avoid being a stationary target
                    if self.combat_strafe_dir > 0:
                        return action_circle_strafe_right(), f"melee strafe R ({dist:.0f})"
                    else:
                        return action_circle_strafe_left(), f"melee strafe L ({dist:.0f})"
                else:
                    # Against ranged enemies: circle strafe aggressively
                    if hs.tic - self.strafe_switch_tic > 50:
                        self.combat_strafe_dir *= -1
                        self.strafe_switch_tic = hs.tic
                    if self.combat_strafe_dir > 0:
                        return action_circle_strafe_right(), f"cqc strafe R ({dist:.0f})"
                    else:
                        return action_circle_strafe_left(), f"cqc strafe L ({dist:.0f})"

            # Attack not ready — keep swinging and strafe
            # Press attack to queue next hit, strafe to dodge
            if dist < 200:
                # Close enough to melee — attack+strafe
                if self.combat_strafe_dir > 0:
                    return action_circle_strafe_right(), f"swing+strafe R ({dist:.0f})"
                else:
                    return action_circle_strafe_left(), f"swing+strafe L ({dist:.0f})"
            # Further away — rush in
            return action_run_forward(), f"closing ({dist:.0f})"

    def _choose_weapon(self, hs, distance):
        """Select best weapon for current engagement.

        Returns slot number or None to keep current.
        """
        cls_weapons = WEAPONS.get(hs.player_class, {})

        if distance > 300:
            # Ranged preference
            slot = hs.best_ranged_slot()
            if slot is not None:
                return slot
        else:
            # Melee/close range: prefer highest damage affordable weapon
            # In Hexen, higher slots = more powerful
            for slot in sorted(hs.weapons_available, reverse=True):
                wpn = cls_weapons.get(slot, {})
                mana_type = wpn.get("mana")
                cost = wpn.get("cost", 0)

                # Check affordability
                if mana_type is None:
                    return slot
                if mana_type == "blue" and hs.blue_mana >= cost * 3:  # 3x buffer
                    return slot
                if mana_type == "green" and hs.green_mana >= cost * 3:
                    return slot
                if mana_type == "both" and hs.blue_mana >= cost * 3 and hs.green_mana >= cost * 3:
                    return slot

            # Fallback: fist weapon (slot 1, no mana)
            if 1 in hs.weapons_available:
                return 1

        return None

    def _interaction(self, hs):
        """Layer 3: Pick up items, use switches/doors.

        - Walk toward nearby items (mana vials, health, weapons)
        - Press USE on walls periodically (finds switches and doors)
        - Blacklist items we can't reach after 2 seconds
        """
        # Skip interaction if we're in combat (let exploration handle movement)
        if hs.in_combat:
            return None, ""

        # Try to pick up nearby items
        if hs.items:
            # Sort by distance, try each until we find a reachable one
            for item in sorted(hs.items, key=lambda i: i.distance):
                if item.distance > 300:
                    break

                item_key = (item.name, int(item.x // 32), int(item.y // 32))

                # Skip blacklisted items
                if item_key in self._blacklisted_items:
                    continue

                # Track current target
                if self._item_target == item_key:
                    # Been targeting same item too long → blacklist it
                    if hs.tic - self._item_target_tic > 70:  # 2 seconds
                        self._blacklisted_items.add(item_key)
                        self._item_target = None
                        continue
                else:
                    self._item_target = item_key
                    self._item_target_tic = hs.tic

                action = self.navigator.approach_target(
                    hs, item.angle, item.distance
                )
                return action, f"pickup {item.name} ({item.distance:.0f})"

        # Periodically press USE when near walls (find doors/switches)
        if hs.wall_ahead and self.use_cooldown <= 0:
            self.use_cooldown = 35
            return action_forward_use(), "use: checking wall"

        return None, ""

    def get_telemetry(self, hs):
        """Return dict of bot state for display overlay."""
        layer = "EXPLORE"
        if hs.dead:
            layer = "DEAD"
        elif hs.critical_hp or (hs.low_hp and hs.damage_taken_this_tic > 0):
            layer = "SURVIVE"
        elif hs.in_combat:
            layer = "COMBAT"
        elif hs.items:
            layer = "INTERACT"

        return {
            "layer": layer,
            "action": self.last_action,
            "reason": self.last_reason,
            "nav_hand": self.navigator.follow_wall,
            "explore_pct": hs.exploration_pct,
            "stuck": hs.stuck,
            "weapon": hs.weapon_name(),
            "enemies": hs.num_enemies,
        }
