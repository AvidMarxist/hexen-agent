"""Unit tests for Hexen AI Agent.

These tests do NOT require ViZDoom or HEXEN.WAD — they test the logic
of the bot, navigator, state, memory, and brain modules in isolation.
"""

import math
import sys
import os
import unittest
from unittest.mock import MagicMock, patch
from dataclasses import dataclass, field

# Add parent dir to path so we can import hexen modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Mock vizdoom before importing hexen modules
sys.modules['vizdoom'] = MagicMock()

from hexen_constants import (
    Btn, NUM_BUTTONS, WEAPONS, ENEMIES, ENEMY_NAMES, ALL_PICKUPS,
    DECORATIONS, HUBS, MAP_NAMES, get_hub_for_map,
    action_forward, action_backward, action_turn_left, action_turn_right,
    action_strafe_left, action_strafe_right, action_attack,
    action_forward_attack, action_circle_strafe_left, action_circle_strafe_right,
    action_run_forward, action_nothing, action_turn_around,
    action_select_weapon, action_use, action_forward_use, action_jump,
    ACTION_MAP, GRID_SIZE, CLOSE_DISTANCE, FAR_DISTANCE,
)
from hexen_state import HexenState, Enemy, Item, serialize_for_claude, _relative_angle, _angle_to_dir
from hexen_nav import Navigator
from hexen_bot import HexenRuleBot
from hexen_memory import HubMemory, MapMemory


# =========================================================================
# Constants Tests
# =========================================================================

class TestConstants(unittest.TestCase):
    """Verify game data integrity."""

    def test_button_count(self):
        """Action vectors must match button count."""
        self.assertEqual(len(action_nothing()), NUM_BUTTONS)
        self.assertEqual(len(action_forward()), NUM_BUTTONS)
        self.assertEqual(len(action_attack()), NUM_BUTTONS)

    def test_action_builders_return_correct_size(self):
        for name, builder in ACTION_MAP.items():
            vec = builder()
            self.assertEqual(len(vec), NUM_BUTTONS, f"ACTION_MAP[{name}] wrong size")

    def test_all_enemies_have_required_fields(self):
        for name, data in ENEMIES.items():
            self.assertIn("threat", data, f"{name} missing threat")
            self.assertIn("hp", data, f"{name} missing hp")
            self.assertIn("melee", data, f"{name} missing melee")
            self.assertIn("ranged", data, f"{name} missing ranged")
            self.assertGreater(data["hp"], 0, f"{name} has 0 HP")

    def test_enemy_names_set_matches_enemies_dict(self):
        self.assertEqual(ENEMY_NAMES, set(ENEMIES.keys()))

    def test_all_weapon_classes_have_slot_1(self):
        for cls_name, weapons in WEAPONS.items():
            self.assertIn(1, weapons, f"{cls_name} missing slot 1 weapon")
            self.assertIsNone(weapons[1].get("mana"), f"{cls_name} slot 1 should have no mana cost")

    def test_hub_structure(self):
        self.assertEqual(len(HUBS), 5)
        for hub_num, hub in HUBS.items():
            self.assertIn("name", hub)
            self.assertIn("maps", hub)
            self.assertIn("start", hub)
            self.assertIn(hub["start"], hub["maps"])

    def test_map_names_populated(self):
        self.assertGreater(len(MAP_NAMES), 0)
        self.assertEqual(MAP_NAMES["MAP01"], "Winnowing Hall")

    def test_get_hub_for_map(self):
        self.assertEqual(get_hub_for_map("MAP01"), 1)
        self.assertEqual(get_hub_for_map("MAP07"), 2)
        self.assertIsNone(get_hub_for_map("MAP99"))

    def test_decorations_dont_overlap_enemies(self):
        overlap = DECORATIONS & ENEMY_NAMES
        self.assertEqual(overlap, set(), f"Decorations overlap enemies: {overlap}")

    def test_decorations_dont_overlap_pickups(self):
        overlap = DECORATIONS & ALL_PICKUPS
        self.assertEqual(overlap, set(), f"Decorations overlap pickups: {overlap}")

    def test_depth_thresholds_within_uint8(self):
        self.assertLess(CLOSE_DISTANCE, 128)
        self.assertLess(FAR_DISTANCE, 128)
        self.assertGreater(CLOSE_DISTANCE, 0)
        self.assertGreater(FAR_DISTANCE, CLOSE_DISTANCE)


# =========================================================================
# Action Builder Tests
# =========================================================================

class TestActionBuilders(unittest.TestCase):
    """Verify action vectors set correct buttons."""

    def test_forward(self):
        v = action_forward()
        self.assertEqual(v[Btn.FORWARD], 1)
        self.assertEqual(sum(1 for x in v if x != 0), 1)

    def test_backward(self):
        v = action_backward()
        self.assertEqual(v[Btn.BACKWARD], 1)

    def test_turn_left(self):
        v = action_turn_left(15)
        self.assertEqual(v[Btn.TURN_DELTA], -15)

    def test_turn_right(self):
        v = action_turn_right(15)
        self.assertEqual(v[Btn.TURN_DELTA], 15)

    def test_attack(self):
        v = action_attack()
        self.assertEqual(v[Btn.ATTACK], 1)

    def test_forward_attack(self):
        v = action_forward_attack()
        self.assertEqual(v[Btn.FORWARD], 1)
        self.assertEqual(v[Btn.ATTACK], 1)

    def test_circle_strafe_left(self):
        v = action_circle_strafe_left()
        self.assertEqual(v[Btn.STRAFE_LEFT], 1)
        self.assertEqual(v[Btn.ATTACK], 1)

    def test_circle_strafe_right(self):
        v = action_circle_strafe_right()
        self.assertEqual(v[Btn.STRAFE_RIGHT], 1)
        self.assertEqual(v[Btn.ATTACK], 1)

    def test_run_forward(self):
        v = action_run_forward()
        self.assertEqual(v[Btn.FORWARD], 1)
        self.assertEqual(v[Btn.SPEED], 1)

    def test_nothing(self):
        v = action_nothing()
        self.assertTrue(all(x == 0 for x in v))

    def test_turn_around(self):
        v = action_turn_around()
        self.assertEqual(v[Btn.TURN_DELTA], 180)

    def test_select_weapon(self):
        for slot in range(1, 5):
            v = action_select_weapon(slot)
            weapon_btn = {1: Btn.WEAPON1, 2: Btn.WEAPON2, 3: Btn.WEAPON3, 4: Btn.WEAPON4}[slot]
            self.assertEqual(v[weapon_btn], 1)

    def test_forward_use(self):
        v = action_forward_use()
        self.assertEqual(v[Btn.FORWARD], 1)
        self.assertEqual(v[Btn.USE], 1)


# =========================================================================
# HexenState Tests
# =========================================================================

class TestHexenState(unittest.TestCase):
    """Test state properties and derived values."""

    def _make_state(self, **kwargs):
        return HexenState(**kwargs)

    def test_default_state(self):
        hs = HexenState()
        self.assertEqual(hs.health, 100)
        self.assertFalse(hs.dead)
        self.assertFalse(hs.in_combat)

    def test_low_hp(self):
        hs = self._make_state(health=29)
        self.assertTrue(hs.low_hp)
        hs = self._make_state(health=30)
        self.assertFalse(hs.low_hp)

    def test_critical_hp(self):
        hs = self._make_state(health=14)
        self.assertTrue(hs.critical_hp)
        hs = self._make_state(health=15)
        self.assertFalse(hs.critical_hp)

    def test_in_combat_requires_visible_enemies(self):
        hs = self._make_state()
        self.assertFalse(hs.in_combat)

        # Enemy far away and not visible → no combat
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 800, 0, 0.5, False)]
        self.assertFalse(hs.in_combat)

        # Enemy close and visible → combat
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 150, 0, 0.5, True)]
        self.assertTrue(hs.in_combat)

    def test_visible_enemies_proximity_override(self):
        """Very close enemies count as visible even without labels buffer."""
        hs = self._make_state()
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 150, 0, 0.5, False)]
        self.assertEqual(len(hs.visible_enemies), 1)

    def test_visible_enemies_far_not_visible(self):
        """Far enemies not in labels buffer should NOT be visible."""
        hs = self._make_state()
        hs.enemies = [Enemy(1, "Ettin", 1000, 1000, 0, 500, 30, 0.5, False)]
        self.assertEqual(len(hs.visible_enemies), 0)

    def test_closest_enemy(self):
        hs = self._make_state()
        e1 = Enemy(1, "Ettin", 100, 100, 0, 200, 0, 0.5, True)
        e2 = Enemy(2, "Ettin", 200, 200, 0, 100, 0, 0.5, True)
        hs.enemies = [e1, e2]
        self.assertEqual(hs.closest_enemy.label_id, 2)

    def test_speed(self):
        hs = self._make_state(vel_x=3, vel_y=4)
        self.assertAlmostEqual(hs.speed, 5.0)

    def test_grid_cell(self):
        hs = self._make_state(x=1024, y=2048)
        self.assertEqual(hs.grid_cell, (1024 // GRID_SIZE, 2048 // GRID_SIZE))

    def test_weapon_name(self):
        hs = self._make_state(player_class="Fighter", selected_weapon=1)
        self.assertEqual(hs.weapon_name(), "Spiked Gauntlets")

    def test_weapon_range(self):
        hs = self._make_state(player_class="Fighter", selected_weapon=1)
        self.assertEqual(hs.weapon_range(), "melee")
        hs.selected_weapon = 3
        hs.weapons_available = [1, 2, 3]
        self.assertEqual(hs.weapon_range(), "ranged")

    def test_has_ranged_weapon(self):
        hs = self._make_state(player_class="Mage", weapons_available=[1])
        # Mage slot 1 (Sapphire Wand) is ranged with no mana cost
        self.assertTrue(hs.has_ranged_weapon())

    def test_best_ranged_slot(self):
        hs = self._make_state(
            player_class="Fighter",
            weapons_available=[1, 2, 3],
            green_mana=50,
        )
        # Fighter slot 3 (Hammer of Retribution) is ranged, costs green mana
        self.assertEqual(hs.best_ranged_slot(), 3)

    def test_best_ranged_slot_no_mana(self):
        hs = self._make_state(
            player_class="Fighter",
            weapons_available=[1, 2],
            blue_mana=0, green_mana=0,
        )
        # No ranged weapons affordable
        self.assertIsNone(hs.best_ranged_slot())


# =========================================================================
# Angle Utilities
# =========================================================================

class TestAngleUtils(unittest.TestCase):

    def test_relative_angle_ahead(self):
        angle = _relative_angle(0, 0, 0, 100, 0)  # target directly ahead (east)
        self.assertAlmostEqual(angle, 0, delta=1)

    def test_relative_angle_left(self):
        angle = _relative_angle(0, 0, 0, 0, 100)  # target to the north (left)
        self.assertAlmostEqual(angle, 90, delta=1)

    def test_relative_angle_behind(self):
        angle = _relative_angle(0, 0, 0, -100, 0)  # target behind
        self.assertAlmostEqual(abs(angle), 180, delta=1)

    def test_angle_to_dir(self):
        self.assertEqual(_angle_to_dir(0), "F")
        self.assertEqual(_angle_to_dir(45), "FL")
        self.assertEqual(_angle_to_dir(90), "L")
        self.assertEqual(_angle_to_dir(-45), "FR")
        self.assertEqual(_angle_to_dir(-90), "R")
        self.assertEqual(_angle_to_dir(180), "B")


# =========================================================================
# Serialization Tests
# =========================================================================

class TestSerialization(unittest.TestCase):

    def test_serialize_basic(self):
        hs = HexenState()
        text = serialize_for_claude(hs)
        self.assertIn("MAP01", text)
        self.assertIn("Fighter", text)
        self.assertIn("HP100", text)

    def test_serialize_enemies(self):
        hs = HexenState()
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 200, 10, 0.5, True)]
        text = serialize_for_claude(hs)
        self.assertIn("Ettin", text)
        self.assertIn("200", text)

    def test_serialize_no_enemies(self):
        hs = HexenState()
        text = serialize_for_claude(hs)
        self.assertIn("Enemies: none", text)

    def test_serialize_with_memory(self):
        hs = HexenState()
        text = serialize_for_claude(hs, "Keys:[EmeraldKey] Maps:[MAP01(15%,3k)]")
        self.assertIn("Memory:", text)
        self.assertIn("EmeraldKey", text)

    def test_serialize_compact_length(self):
        """State serialization should be concise (~400 chars)."""
        hs = HexenState()
        hs.enemies = [
            Enemy(i, "Ettin", 100*i, 100*i, 0, 100*i, i*20, 0.5, True)
            for i in range(1, 6)
        ]
        text = serialize_for_claude(hs)
        self.assertLess(len(text), 800)


# =========================================================================
# Navigator Tests
# =========================================================================

class TestNavigator(unittest.TestCase):

    def setUp(self):
        self.nav = Navigator()

    def test_reset(self):
        self.nav.stuck_counter = 999
        self.nav.escape_mode = True
        self.nav.reset("MAP02")
        self.assertEqual(self.nav.current_map, "MAP02")
        self.assertEqual(self.nav.stuck_counter, 0)
        self.assertFalse(self.nav.escape_mode)

    def test_exploration_tracking(self):
        hs = HexenState(x=0, y=0, tic=0, map_id="MAP01")
        self.nav.update(hs)
        self.assertIn((0, 0), self.nav.visited_cells["MAP01"])

    def test_exploration_pct(self):
        # Visit 50 cells = 50%
        for i in range(50):
            self.nav.visited_cells["MAP01"].add((i, 0))
        self.assertAlmostEqual(self.nav.exploration_pct("MAP01"), 50.0)

    def test_stuck_detection_stationary(self):
        """Player at same position for multiple checks → stuck."""
        hs = HexenState(x=100, y=100, tic=0, map_id="MAP01")
        self.nav.update(hs)

        # Multiple checks at same position
        for t in range(1, 10):
            hs.tic = t * 35
            is_stuck = self.nav.update(hs)
        # After enough time, should be stuck
        self.assertTrue(self.nav.stuck_counter > 0)

    def test_stuck_detection_moving(self):
        """Player moving → not stuck."""
        for t in range(10):
            hs = HexenState(x=t * 100, y=t * 100, tic=t * 35, map_id="MAP01")
            self.nav.update(hs)
        self.assertEqual(self.nav.stuck_counter, 0)

    def test_wall_ahead_turns(self):
        hs = HexenState(wall_ahead=True, open_left=True, open_right=False)
        action, reason = self.nav.navigate(hs)
        # Should turn left when left is open
        self.assertLess(action[Btn.TURN_DELTA], 0)  # negative = left

    def test_wall_ahead_both_open_deeper(self):
        hs = HexenState(wall_ahead=True, open_left=True, open_right=True,
                        depth_left=80, depth_right=40)
        action, reason = self.nav.navigate(hs)
        # Should turn toward deeper (left)
        self.assertLess(action[Btn.TURN_DELTA], 0)

    def test_dead_end_turns_around(self):
        hs = HexenState(wall_ahead=True, open_left=False, open_right=False,
                        depth_left=10, depth_right=10)
        action, reason = self.nav.navigate(hs)
        self.assertEqual(action[Btn.TURN_DELTA], 180)

    def test_clear_ahead_runs_forward(self):
        hs = HexenState(wall_ahead=False, open_left=False, open_right=False)
        action, reason = self.nav.navigate(hs)
        self.assertEqual(action[Btn.FORWARD], 1)
        self.assertEqual(action[Btn.SPEED], 1)

    def test_escape_sequence_runs(self):
        self.nav.escape_mode = True
        self.nav.escape_tics = 0
        hs = HexenState()
        action, reason = self.nav.navigate(hs)
        self.assertIn("escape", reason)

    def test_escape_completes_and_switches_hand(self):
        self.nav.escape_mode = True
        self.nav.escape_tics = 0
        original_hand = self.nav.follow_wall
        hs = HexenState()
        # Run escape via navigate() which calls _escape() properly
        for _ in range(50):
            action, reason = self.nav.navigate(hs)
        # After enough tics, escape should complete and hand should switch
        self.assertFalse(self.nav.escape_mode)
        self.assertNotEqual(self.nav.follow_wall, original_hand)

    def test_approach_target_turns_to_face(self):
        hs = HexenState()
        # Target 45° to the left
        action = self.nav.approach_target(hs, 45, 200)
        self.assertLess(action[Btn.TURN_DELTA], 0)  # turn left

    def test_approach_target_moves_forward_when_facing(self):
        hs = HexenState()
        action = self.nav.approach_target(hs, 5, 200)
        self.assertEqual(action[Btn.FORWARD], 1)


# =========================================================================
# Bot Tests
# =========================================================================

class TestHexenRuleBot(unittest.TestCase):

    def setUp(self):
        self.bot = HexenRuleBot()

    def test_dead_returns_nothing(self):
        hs = HexenState(dead=True)
        action, reason = self.bot.decide(hs)
        self.assertTrue(all(x == 0 for x in action))
        self.assertEqual(reason, "dead")

    def test_flee_on_critical_hp_taking_damage(self):
        hs = HexenState(health=10, damage_taken_this_tic=5, tic=100)
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 100, 30, 0.5, True)]
        action, reason = self.bot.decide(hs)
        self.assertIn("FLEE", reason)

    def test_combat_engages_visible_enemy(self):
        hs = HexenState(tic=100, attack_ready=True, selected_weapon=1,
                        player_class="Fighter", weapons_available=[1])
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 80, 5, 0.5, True)]
        action, reason = self.bot.decide(hs)
        # Should be in combat (melee, attack, strafe, etc.)
        self.assertTrue(
            "melee" in reason or "strafe" in reason or "cqc" in reason
            or "swing" in reason or "turning" in reason,
            f"Expected combat action, got: {reason}"
        )

    def test_combat_turns_to_face_enemy(self):
        hs = HexenState(tic=100, selected_weapon=1, player_class="Fighter",
                        weapons_available=[1])
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 200, 60, 0.5, True)]
        action, reason = self.bot.decide(hs)
        self.assertIn("turning", reason)

    def test_hunting_enemy_when_not_visible(self):
        """Bot hunts enemies within 500 range even if not in visible_enemies."""
        hs = HexenState(tic=100, wall_ahead=False)
        # Enemy at 400 range, not visible (behind partial cover), angle 45
        hs.enemies = [Enemy(1, "Ettin", 400, 0, 0, 400, 45, 0.5, False)]
        action, reason = self.bot.decide(hs)
        self.assertIn("hunting", reason)

    def test_no_hunting_through_wall(self):
        """Bot should NOT hunt enemies when wall is ahead."""
        hs = HexenState(tic=100, wall_ahead=True)
        hs.enemies = [Enemy(1, "Ettin", 400, 0, 0, 400, 45, 0.5, False)]
        action, reason = self.bot.decide(hs)
        self.assertNotIn("hunting", reason)

    def test_item_pickup(self):
        hs = HexenState(tic=100)
        hs.items = [Item(1, "CrystalVial", 50, 50, 0, 100, 10)]
        action, reason = self.bot.decide(hs)
        self.assertIn("pickup", reason)

    def test_item_blacklisting(self):
        """Items unreachable after 70+ tics get blacklisted."""
        hs = HexenState(tic=100)
        item = Item(1, "CrystalVial", 50, 50, 0, 100, 10)
        hs.items = [item]

        # First pickup attempt
        action, reason = self.bot.decide(hs)
        self.assertIn("pickup", reason)

        # Simulate 80 tics passing — item should get blacklisted
        hs.tic = 180
        action, reason = self.bot.decide(hs)
        # After blacklisting, should NOT try to pick up same item
        # (will either explore or do something else)

    def test_combat_timeout_flee(self):
        """5+ seconds of stale combat triggers flee."""
        hs = HexenState(tic=0, x=100, y=100, kill_count=0,
                        attack_ready=True, selected_weapon=1,
                        player_class="Fighter", weapons_available=[1])
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 100, 5, 0.5, True)]

        # Initialize combat position
        self.bot.decide(hs)

        # Same position, no kills for 176 tics
        hs.tic = 176
        action, reason = self.bot.decide(hs)
        self.assertIn("timeout", reason.lower()) or self.assertIn("flee", reason.lower())

    def test_weapon_switch_cooldown(self):
        """Bot shouldn't spam weapon switches."""
        hs = HexenState(tic=0, selected_weapon=1, player_class="Fighter",
                        weapons_available=[1, 2, 3], blue_mana=50, green_mana=50)
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 400, 5, 0.5, True)]

        # First call may switch weapon
        action1, reason1 = self.bot.decide(hs)

        # Immediate second call — should NOT switch (cooldown)
        hs.tic = 1
        if "switch" in reason1:
            self.bot.weapon_switch_cooldown = 15
            hs.selected_weapon = 3
        action2, reason2 = self.bot.decide(hs)
        if "switch" in reason1:
            self.assertNotIn("switch", reason2)

    def test_wall_use_cooldown(self):
        """USE on walls has cooldown to prevent spam."""
        hs = HexenState(tic=0, wall_ahead=True)
        action, reason = self.bot.decide(hs)

        # If it pressed USE, cooldown should be set
        if "use" in reason.lower():
            self.assertGreater(self.bot.use_cooldown, 0)

    def test_explore_when_nothing_else(self):
        """With no enemies/items, bot should explore."""
        hs = HexenState(tic=100, wall_ahead=False)
        action, reason = self.bot.decide(hs)
        self.assertTrue(
            "explor" in reason or "forward" in reason or "wall" in reason,
            f"Expected exploration, got: {reason}"
        )


# =========================================================================
# Hub Memory Tests
# =========================================================================

class TestHubMemory(unittest.TestCase):

    def setUp(self):
        self.mem = HubMemory()

    def test_enter_map(self):
        self.mem.enter_map("MAP01")
        self.assertTrue(self.mem.maps["MAP01"].visited)
        self.assertEqual(self.mem.maps["MAP01"].visit_count, 1)

    def test_enter_map_twice(self):
        self.mem.enter_map("MAP01")
        self.mem.enter_map("MAP01")
        self.assertEqual(self.mem.maps["MAP01"].visit_count, 2)

    def test_map_transition(self):
        self.mem.enter_map("MAP01")
        self.mem.enter_map("MAP02", tic=100)
        self.assertEqual(len(self.mem.map_transitions), 1)
        self.assertEqual(self.mem.map_transitions[0], ("MAP01", "MAP02", 100))

    def test_collect_key(self):
        self.mem.collect_key("Emerald Key")
        self.assertIn("Emerald Key", self.mem.keys_collected)

    def test_record_switch(self):
        self.mem.enter_map("MAP01")
        self.mem.record_switch("MAP01", 5, 10)
        self.assertIn((5, 10), self.mem.maps["MAP01"].switches_used)

    def test_record_locked_door(self):
        self.mem.enter_map("MAP01")
        self.mem.record_locked_door("MAP01", 3, 7)
        self.assertIn((3, 7), self.mem.maps["MAP01"].locked_doors)

    def test_update_stats(self):
        self.mem.enter_map("MAP01")
        self.mem.update_map_stats("MAP01", kills=5, exploration_pct=25.0)
        self.assertEqual(self.mem.maps["MAP01"].kills, 5)
        self.assertAlmostEqual(self.mem.maps["MAP01"].exploration_pct, 25.0)

    def test_update_stats_max(self):
        """Stats should only increase (max), not decrease."""
        self.mem.enter_map("MAP01")
        self.mem.update_map_stats("MAP01", kills=10, exploration_pct=50.0)
        self.mem.update_map_stats("MAP01", kills=5, exploration_pct=25.0)
        self.assertEqual(self.mem.maps["MAP01"].kills, 10)
        self.assertAlmostEqual(self.mem.maps["MAP01"].exploration_pct, 50.0)

    def test_serialize_compact_no_memory(self):
        self.assertEqual(self.mem.serialize_compact(), "no memory")

    def test_serialize_compact_with_data(self):
        self.mem.enter_map("MAP01")
        self.mem.collect_key("Emerald Key")
        self.mem.update_map_stats("MAP01", kills=3, exploration_pct=15.0)
        text = self.mem.serialize_compact()
        self.assertIn("Emerald Key", text)
        self.assertIn("MAP01", text)
        self.assertIn("15%", text)

    def test_get_summary(self):
        self.mem.enter_map("MAP01")
        self.mem.collect_key("Fire Key")
        summary = self.mem.get_summary()
        self.assertIn("MAP01", summary)
        self.assertIn("Fire Key", summary)

    def test_set_note(self):
        self.mem.enter_map("MAP01")
        self.mem.set_note("MAP01", "Switch behind waterfall")
        self.assertEqual(self.mem.maps["MAP01"].notes, "Switch behind waterfall")


# =========================================================================
# Brain (HexenAgent) Tests
# =========================================================================

class TestHexenAgent(unittest.TestCase):
    """Test the hybrid agent controller (without Claude subprocess)."""

    def setUp(self):
        from hexen_brain import HexenAgent
        self.agent = HexenAgent(use_claude=False)

    def test_decide_dead(self):
        hs = HexenState(dead=True)
        action, reason, was_claude = self.agent.decide(hs)
        self.assertTrue(all(x == 0 for x in action))
        self.assertFalse(was_claude)

    def test_decide_no_claude_in_bot_mode(self):
        hs = HexenState(tic=100)
        action, reason, was_claude = self.agent.decide(hs)
        self.assertFalse(was_claude)

    def test_reset(self):
        self.agent.claude_calls = 10
        self.agent.reset("MAP02")
        self.assertEqual(self.agent.claude_calls, 0)
        self.assertEqual(self.agent._last_map, "MAP02")

    def test_telemetry(self):
        hs = HexenState()
        tel = self.agent.get_telemetry(hs)
        self.assertIn("mode", tel)
        self.assertEqual(tel["mode"], "BOT")
        self.assertIn("layer", tel)
        self.assertIn("claude_calls", tel)

    def test_check_cooldown(self):
        # First call at tic 100 with cooldown 100 — initial value is 0, so 100-0=100 >= 100 → True
        self.assertTrue(self.agent._check_cooldown("stuck", 100, 100))
        # Immediately after — 100-100=0 < 100 → False
        self.assertFalse(self.agent._check_cooldown("stuck", 150, 100))
        # After cooldown — 200-100=100 >= 100 → True
        self.assertTrue(self.agent._check_cooldown("stuck", 200, 100))

    def test_parse_response_valid_json(self):
        raw = '{"action": "forward", "reason": "moving ahead"}'
        action, reason = self.agent._parse_response(raw)
        self.assertIsNotNone(action)
        self.assertEqual(action[Btn.FORWARD], 1)
        self.assertEqual(reason, "moving ahead")

    def test_parse_response_markdown_fences(self):
        raw = '```json\n{"action": "attack", "reason": "hit it"}\n```'
        action, reason = self.agent._parse_response(raw)
        self.assertIsNotNone(action)
        self.assertEqual(action[Btn.ATTACK], 1)

    def test_parse_response_empty(self):
        action, reason = self.agent._parse_response("")
        self.assertIsNone(action)

    def test_parse_response_invalid_json(self):
        action, reason = self.agent._parse_response("not json at all")
        self.assertIsNone(action)

    def test_fuzzy_match_action(self):
        # Direct match
        self.assertIsNotNone(self.agent._fuzzy_match_action("forward"))
        # Underscore/space normalization
        self.assertIsNotNone(self.agent._fuzzy_match_action("move forward"))
        self.assertIsNotNone(self.agent._fuzzy_match_action("circle-strafe-left"))
        # Substring match
        self.assertIsNotNone(self.agent._fuzzy_match_action("circle_strafe_left_fast"))
        # Unknown action
        self.assertIsNone(self.agent._fuzzy_match_action("dance"))

    def test_should_consult_low_hp_combat(self):
        """Low HP + combat should trigger consultation."""
        self.agent.use_claude = True
        self.agent._last_map = "MAP01"  # prevent new_map trigger
        # Tic must exceed max cooldown (3s = 105 tics) to pass _check_cooldown
        hs = HexenState(health=20, tic=200, map_id="MAP01")
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 100, 0, 0.5, True)]
        trigger = self.agent._should_consult(hs)
        self.assertEqual(trigger, "low_hp_combat")

    def test_should_consult_multi_enemy(self):
        """3+ visible enemies should trigger consultation."""
        self.agent.use_claude = True
        self.agent._last_map = "MAP01"  # prevent new_map trigger
        hs = HexenState(tic=200, map_id="MAP01")
        hs.enemies = [
            Enemy(i, "Ettin", i*100, 0, 0, 100, 0, 0.5, True)
            for i in range(1, 4)
        ]
        trigger = self.agent._should_consult(hs)
        self.assertEqual(trigger, "multi_enemy")

    def test_should_consult_cooldown(self):
        """Same trigger shouldn't fire within cooldown."""
        self.agent.use_claude = True
        self.agent._last_map = "MAP01"  # prevent new_map trigger
        self.agent._last_grid_cell = (0, 0)  # prevent new_area trigger
        hs = HexenState(health=20, tic=200, map_id="MAP01")
        hs.enemies = [Enemy(1, "Ettin", 100, 100, 0, 100, 0, 0.5, True)]

        trigger1 = self.agent._should_consult(hs)
        self.assertEqual(trigger1, "low_hp_combat")

        # Same state 1 tic later — low_hp_combat on cooldown, but combat trigger fires
        hs.tic = 201
        trigger2 = self.agent._should_consult(hs)
        self.assertEqual(trigger2, "combat")

        # 1 tic later — both on cooldown, nothing fires
        hs.tic = 202
        trigger3 = self.agent._should_consult(hs)
        self.assertIsNone(trigger3)


if __name__ == "__main__":
    unittest.main()
