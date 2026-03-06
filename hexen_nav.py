"""Navigator: depth-buffer reactive navigation, stuck detection, exploration tracking."""

import math
import random
import numpy as np
from collections import defaultdict

from hexen_constants import (
    Btn, NUM_BUTTONS, GRID_SIZE, STUCK_THRESHOLD, STUCK_TICS,
    TURN_SPEED, CLOSE_DISTANCE, FAR_DISTANCE,
    action_forward, action_turn_left, action_turn_right,
    action_strafe_left, action_strafe_right, action_backward,
    action_run_forward, action_turn_around, action_jump,
    action_forward_use, action_nothing, action_use,
)


class Navigator:
    """Depth-buffer reactive navigation with wall-following and exploration tracking.

    Not a pathfinder — reacts to what's immediately visible via the depth buffer.
    Uses wall-following (left-hand or right-hand rule) for systematic exploration.
    """

    def __init__(self):
        # Exploration grid: map_id → set of visited (gx, gy) cells
        self.visited_cells = defaultdict(set)
        self.current_map = "MAP01"

        # Stuck detection
        self.last_x = 0.0
        self.last_y = 0.0
        self.last_check_tic = 0
        self.stuck_counter = 0

        # Wall-following state
        self.follow_wall = "left"  # "left" or "right" hand rule
        self.turning = False
        self.turn_tics_remaining = 0

        # Escape mode when stuck
        self.escape_mode = False
        self.escape_tics = 0
        self.escape_action_idx = 0

        # Last navigation decision (for telemetry)
        self.last_nav_reason = ""

    def reset(self, map_id="MAP01"):
        """Reset for a new map."""
        self.current_map = map_id
        self.last_x = 0.0
        self.last_y = 0.0
        self.last_check_tic = 0
        self.stuck_counter = 0
        self.turning = False
        self.turn_tics_remaining = 0
        self.escape_mode = False
        self.escape_tics = 0

    def update(self, hs):
        """Update exploration tracking and stuck detection from HexenState.

        Call this every tic before deciding an action.
        Returns True if the player is stuck.
        """
        # Track exploration
        if hs.map_id != self.current_map:
            self.current_map = hs.map_id
            self.stuck_counter = 0
            self.escape_mode = False

        cell = hs.grid_cell
        self.visited_cells[hs.map_id].add(cell)

        # Stuck detection: check every ~1 second (35 tics)
        if hs.tic - self.last_check_tic >= 35:
            dx = hs.x - self.last_x
            dy = hs.y - self.last_y
            dist_moved = math.sqrt(dx*dx + dy*dy)

            if dist_moved < STUCK_THRESHOLD:
                self.stuck_counter += 35
            else:
                self.stuck_counter = max(0, self.stuck_counter - 17)

            self.last_x = hs.x
            self.last_y = hs.y
            self.last_check_tic = hs.tic

        is_stuck = self.stuck_counter >= STUCK_TICS
        return is_stuck

    def exploration_pct(self, map_id=None):
        """Estimated exploration percentage for a map.

        Since we don't know total cells, we normalize against a reasonable
        estimate. Most Hexen maps have 50-200 meaningful grid cells at 512u.
        """
        mid = map_id or self.current_map
        visited = len(self.visited_cells.get(mid, set()))
        # Estimate: ~100 cells per map on average
        return min(100.0, (visited / 100.0) * 100.0)

    def navigate(self, hs):
        """Produce an exploration action vector based on current state.

        Called when there's nothing higher-priority (no combat, no items).
        Returns (action_vector, reason_string).
        """
        # Escape mode: if stuck, do random escape maneuvers
        if self.escape_mode:
            return self._escape(hs)

        if self.stuck_counter >= STUCK_TICS:
            self.escape_mode = True
            self.escape_tics = 0
            self.escape_action_idx = 0
            self.last_nav_reason = "stuck → escape"
            return self._escape(hs)

        # Wall following navigation
        return self._wall_follow(hs)

    def _wall_follow(self, hs):
        """Wall-following navigation using depth buffer."""

        # If there's a wall directly ahead, turn away (fast turns to not waste time)
        if hs.wall_ahead:
            turn_speed = TURN_SPEED * 2  # fast turn when blocked
            if hs.open_left and not hs.open_right:
                self.last_nav_reason = "wall ahead, turning left"
                return action_turn_left(turn_speed), self.last_nav_reason
            elif hs.open_right and not hs.open_left:
                self.last_nav_reason = "wall ahead, turning right"
                return action_turn_right(turn_speed), self.last_nav_reason
            elif hs.open_left and hs.open_right:
                # Both open: turn toward the deeper side
                if hs.depth_left >= hs.depth_right:
                    self.last_nav_reason = "wall→left (deeper)"
                    return action_turn_left(turn_speed), self.last_nav_reason
                else:
                    self.last_nav_reason = "wall→right (deeper)"
                    return action_turn_right(turn_speed), self.last_nav_reason
            else:
                # Both sides blocked too — narrow corridor or dead end
                # Turn toward whichever side has MORE depth (even if < threshold)
                if hs.depth_left > hs.depth_right + 20:
                    self.last_nav_reason = "narrow→left"
                    return action_turn_left(turn_speed), self.last_nav_reason
                elif hs.depth_right > hs.depth_left + 20:
                    self.last_nav_reason = "narrow→right"
                    return action_turn_right(turn_speed), self.last_nav_reason
                else:
                    # True dead end — turn around
                    self.last_nav_reason = "dead end→180"
                    return action_turn_around(), self.last_nav_reason

        # No wall ahead: check if we should keep wall contact
        if self.follow_wall == "left":
            # Left-hand rule: if left is open, turn left to keep wall on left
            if hs.open_left and hs.depth_left > FAR_DISTANCE:
                self.last_nav_reason = "left open, turning to explore"
                return action_turn_left(TURN_SPEED), self.last_nav_reason
        else:
            if hs.open_right and hs.depth_right > FAR_DISTANCE:
                self.last_nav_reason = "right open, turning to explore"
                return action_turn_right(TURN_SPEED), self.last_nav_reason

        # Clear ahead: RUN forward to cover ground fast
        self.last_nav_reason = "exploring forward"
        return action_run_forward(), self.last_nav_reason

    def _escape(self, hs):
        """Escape sequence when stuck: turn, strafe, jump, try USE."""
        ESCAPE_SEQUENCE = [
            (action_forward_use(), "escape: use (door/switch)", 3),
            (action_turn_right(90), "escape: turn right 90°", 2),
            (action_run_forward(), "escape: run forward", 7),
            (action_jump(), "escape: jump", 2),
            (action_turn_left(135), "escape: turn left 135°", 2),
            (action_run_forward(), "escape: run forward", 7),
            (action_turn_around(), "escape: 180°", 2),
            (action_run_forward(), "escape: run forward", 7),
        ]

        self.escape_tics += 1

        # Find current action in sequence
        cumulative = 0
        for action, reason, duration in ESCAPE_SEQUENCE:
            cumulative += duration
            if self.escape_tics <= cumulative:
                self.last_nav_reason = reason
                return action, reason

        # Finished escape sequence
        self.escape_mode = False
        self.escape_tics = 0
        self.stuck_counter = 0
        # Switch wall-following hand to explore different paths
        self.follow_wall = "right" if self.follow_wall == "left" else "left"
        self.last_nav_reason = f"escape done, now following {self.follow_wall}"
        return action_forward(), self.last_nav_reason

    def approach_target(self, hs, target_angle, target_distance):
        """Navigate toward a specific target given its relative angle and distance.

        Used by bot to approach items, switches, doors.
        Returns action vector.
        """
        # Turn to face target first
        if abs(target_angle) > 15:
            if target_angle > 0:
                speed = min(TURN_SPEED, abs(target_angle))
                return action_turn_left(speed)
            else:
                speed = min(TURN_SPEED, abs(target_angle))
                return action_turn_right(speed)

        # Facing target, move forward
        if target_distance > 64:
            if hs.wall_ahead and target_distance > 200:
                # Wall between us and target, try jumping or using
                return action_forward_use()
            return action_forward()

        # Very close — use/activate
        return action_forward_use()

    def get_visited_cells(self, map_id=None):
        """Return set of visited grid cells for a map."""
        mid = map_id or self.current_map
        return self.visited_cells.get(mid, set())

    def mark_visited(self, map_id, gx, gy):
        """Manually mark a cell as visited."""
        self.visited_cells[map_id].add((gx, gy))
