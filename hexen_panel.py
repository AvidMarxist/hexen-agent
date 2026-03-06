"""TerminalPanel: rich ANSI terminal display for Hexen agent monitoring.

Renders a fixed-position panel alongside the ViZDoom game window using
ANSI escape codes. NOT curses — curses conflicts with ViZDoom's window.

Refreshes every second with agent state, navigation, enemies, Claude
activity, and hub memory.
"""

import sys
import os
import time
from collections import deque


# ─────────────────────────────────────────────────────────────────────
# ANSI escape sequences
# ─────────────────────────────────────────────────────────────────────
ESC = "\033"
CLEAR_SCREEN = f"{ESC}[2J"
CURSOR_HOME = f"{ESC}[H"
CURSOR_HIDE = f"{ESC}[?25l"
CURSOR_SHOW = f"{ESC}[?25h"
RESET = f"{ESC}[0m"

# Colors
RED = f"{ESC}[31m"
GREEN = f"{ESC}[32m"
YELLOW = f"{ESC}[33m"
BLUE = f"{ESC}[34m"
MAGENTA = f"{ESC}[35m"
CYAN = f"{ESC}[36m"
WHITE = f"{ESC}[37m"
BOLD = f"{ESC}[1m"
DIM = f"{ESC}[2m"

# Box-drawing
TOP_LEFT = "╔"
TOP_RIGHT = "╗"
BOT_LEFT = "╚"
BOT_RIGHT = "╝"
VERT = "║"
HORIZ = "═"
T_LEFT = "╠"
T_RIGHT = "╣"

# Panel geometry
PANEL_WIDTH = 62
INNER_WIDTH = PANEL_WIDTH - 2  # inside the ║ borders


def _pos(row, col=1):
    """ANSI cursor position (1-indexed)."""
    return f"{ESC}[{row};{col}H"


def _bar(value, max_val, width):
    """Build a block bar: █ for filled, ░ for empty."""
    if max_val <= 0:
        return "░" * width
    ratio = max(0.0, min(1.0, value / max_val))
    filled = int(ratio * width)
    empty = width - filled
    return "█" * filled + "░" * empty


def _hp_color(hp):
    """Color code for health value."""
    if hp >= 60:
        return GREEN
    elif hp >= 30:
        return YELLOW
    else:
        return RED


def _truncate(s, width):
    """Truncate string to width, adding ellipsis if needed."""
    if len(s) <= width:
        return s
    return s[:width - 1] + "…"


def _pad_line(content, width=INNER_WIDTH):
    """Pad content to fill the inner panel width."""
    # Strip ANSI codes for length calculation
    visible_len = _visible_len(content)
    if visible_len >= width:
        return content
    return content + " " * (width - visible_len)


def _visible_len(s):
    """Length of string excluding ANSI escape sequences."""
    length = 0
    i = 0
    while i < len(s):
        if s[i] == '\033':
            # Skip until we hit a letter (end of escape sequence)
            while i < len(s) and not s[i].isalpha():
                i += 1
            i += 1  # skip the letter
        else:
            length += 1
            i += 1
    return length


def _box_top():
    return TOP_LEFT + HORIZ * INNER_WIDTH + TOP_RIGHT


def _box_bottom():
    return BOT_LEFT + HORIZ * INNER_WIDTH + BOT_RIGHT


def _box_divider():
    return T_LEFT + HORIZ * INNER_WIDTH + T_RIGHT


def _box_line(content):
    """Wrap content in box borders, padding to fill width."""
    padded = _pad_line(content)
    return VERT + padded + RESET + VERT


class ClaudeDecision:
    """Record of a single Claude consultation."""
    __slots__ = ("action", "trigger", "latency", "reason")

    def __init__(self, action, trigger, latency, reason):
        self.action = action
        self.trigger = trigger
        self.latency = latency
        self.reason = reason


class TerminalPanel:
    """Rich terminal panel for Hexen agent monitoring.

    Uses ANSI escape codes to draw a fixed-position panel that refreshes
    every second. Tracks Claude decision history for display.
    """

    def __init__(self, player_class="Fighter", map_id="MAP01", mode="BOT"):
        self.player_class = player_class
        self.map_id = map_id
        self.mode = mode
        self.started = False

        # Claude decision history (last 5)
        self.claude_history = deque(maxlen=5)
        self.claude_thinking = False

        # Stats
        self.claude_calls = 0
        self.claude_avg_latency = 0.0
        self.claude_fallbacks = 0

    def start(self):
        """Initialize the panel display."""
        sys.stdout.write(CURSOR_HIDE)
        sys.stdout.write(CLEAR_SCREEN)
        sys.stdout.write(CURSOR_HOME)
        sys.stdout.flush()
        self.started = True

    def stop(self):
        """Restore terminal state."""
        if self.started:
            # Move cursor below the panel
            sys.stdout.write(_pos(40, 1))
            sys.stdout.write(CURSOR_SHOW)
            sys.stdout.write(RESET)
            sys.stdout.flush()
            self.started = False

    def record_claude_decision(self, action, trigger, latency, reason):
        """Record a Claude consultation for display in the panel."""
        self.claude_history.appendleft(
            ClaudeDecision(action, trigger, latency, reason)
        )

    def set_thinking(self, thinking):
        """Set whether Claude is currently thinking."""
        self.claude_thinking = thinking

    def update(self, hs, agent, tic, elapsed):
        """Redraw the entire panel with current state.

        Args:
            hs: HexenState snapshot
            agent: HexenAgent instance
            tic: current tic count
            elapsed: real-time seconds since start
        """
        try:
            tel = agent.get_telemetry(hs)
            lines = self._build_panel(hs, tel, agent, tic, elapsed)
            output = CURSOR_HOME
            for i, line in enumerate(lines):
                output += _pos(i + 1, 1) + line
            sys.stdout.write(output)
            sys.stdout.flush()
        except Exception:
            # Never crash the game loop on display errors
            pass

    def _build_panel(self, hs, tel, agent, tic, elapsed):
        """Build all panel lines."""
        lines = []
        from hexen_constants import TICS_PER_SECOND, ENEMIES as ENEMY_DATA

        game_seconds = tic / TICS_PER_SECOND

        # ── Header ──────────────────────────────────────────────────
        lines.append(_box_top())
        header = (
            f"  {CYAN}{BOLD}HEXEN AGENT{RESET} — "
            f"{WHITE}{BOLD}{hs.player_class.upper()}{RESET} | "
            f"{hs.map_id} {hs.map_name} | Hub {hs.hub}"
        )
        lines.append(_box_line(header))
        lines.append(_box_divider())

        # ── Vitals ──────────────────────────────────────────────────
        hp_color = _hp_color(hs.health)
        hp_bar = _bar(hs.health, 100, 20)
        lines.append(_box_line(
            f"  {hp_color}HP: {hp_bar} {hs.health:3d}{RESET}   "
            f"Armor: {hs.armor}"
        ))

        blue_bar = _bar(hs.blue_mana, 99, 10)
        green_bar = _bar(hs.green_mana, 99, 10)
        lines.append(_box_line(
            f"  {BLUE}Blue Mana: {blue_bar} {hs.blue_mana:2d}/99{RESET}  "
            f"  {GREEN}Green: {green_bar} {hs.green_mana:2d}/99{RESET}"
        ))

        atk = f"{GREEN}READY{RESET}" if hs.attack_ready else f"{RED}WAIT{RESET}"
        lines.append(_box_line(
            f"  Weapon: {hs.weapon_name()} [{hs.selected_weapon}]   "
            f"Attack: {atk}"
        ))

        lines.append(_box_line(
            f"  Kills: {hs.kill_count}   Items: {hs.item_count}   "
            f"Secrets: {hs.secret_count}"
        ))
        lines.append(_box_divider())

        # ── Navigation ──────────────────────────────────────────────
        layer_color = {
            "SURVIVE": RED, "COMBAT": YELLOW,
            "INTERACT": CYAN, "EXPLORE": GREEN, "DEAD": RED,
        }.get(tel["layer"], WHITE)

        lines.append(_box_line(
            f"  {CYAN}NAVIGATION{RESET}          "
            f"Explore: {hs.exploration_pct:.0f}%   "
            f"Layer: {layer_color}{tel['layer']}{RESET}"
        ))

        wall_str = f"{RED}YES{RESET}" if hs.wall_ahead else f"{GREEN}NO{RESET}"
        stuck_str = f"{RED}YES{RESET}" if hs.stuck else f"{GREEN}NO{RESET}"
        lines.append(_box_line(
            f"  Depth: L:{hs.depth_left:.0f} C:{hs.depth_center:.0f} "
            f"R:{hs.depth_right:.0f}  "
            f"Wall: {wall_str}  Stuck: {stuck_str}"
        ))

        follow = tel.get("nav_hand", "left")
        reason = _truncate(tel.get("reason", ""), 40)
        lines.append(_box_line(
            f"  Follow: {follow}-hand   {DIM}{reason}{RESET}"
        ))
        lines.append(_box_divider())

        # ── Enemies ─────────────────────────────────────────────────
        visible = hs.visible_enemies
        n_vis = len(visible)
        if n_vis > 0:
            lines.append(_box_line(
                f"  {YELLOW}ENEMIES ({n_vis} visible){RESET}"
            ))
            for e in sorted(visible, key=lambda e: e.distance)[:4]:
                direction = _angle_to_dir_short(e.angle)
                vis_tag = f"{GREEN}visible{RESET}" if e.is_visible else f"{DIM}nearby{RESET}"
                lines.append(_box_line(
                    f"  {YELLOW}•{RESET} {e.name:<14s} {e.distance:4.0f}u  "
                    f"{direction:<3s} {vis_tag}"
                ))
        else:
            lines.append(_box_line(
                f"  {DIM}ENEMIES (none visible){RESET}"
            ))
        lines.append(_box_divider())

        # ── Claude ──────────────────────────────────────────────────
        calls = agent.claude_calls
        avg_lat = agent.avg_claude_latency
        falls = agent.claude_fallbacks

        if agent.use_claude:
            claude_header = (
                f"  {MAGENTA}CLAUDE{RESET} "
                f"({calls} calls, {avg_lat:.1f}s avg, {falls} fallbacks)"
            )
        else:
            claude_header = f"  {DIM}CLAUDE (disabled — bot only){RESET}"

        lines.append(_box_line(claude_header))

        if self.claude_thinking:
            lines.append(_box_line(
                f"  {MAGENTA}{BOLD}>>> THINKING...{RESET}"
            ))
        elif self.claude_history:
            last = self.claude_history[0]
            lines.append(_box_line(
                f"  Last: {MAGENTA}{last.action}{RESET} "
                f"[{last.trigger}] {last.latency:.1f}s"
            ))
            reason_display = _truncate(last.reason, 50)
            lines.append(_box_line(
                f"    {DIM}\"{reason_display}\"{RESET}"
            ))

            if len(self.claude_history) > 1:
                lines.append(_box_line(f"  {'─' * 50}"))
                lines.append(_box_line(f"  {DIM}History:{RESET}"))
                for dec in list(self.claude_history)[1:4]:
                    lines.append(_box_line(
                        f"   {dec.action:<18s} {dec.latency:.1f}s  "
                        f"{DIM}{dec.trigger}{RESET}"
                    ))
        else:
            lines.append(_box_line(
                f"  {DIM}No decisions yet{RESET}"
            ))
        lines.append(_box_divider())

        # ── Hub Memory ──────────────────────────────────────────────
        lines.append(_box_line(f"  {CYAN}HUB MEMORY{RESET}"))

        mem = agent.memory
        # Map summary
        map_parts = []
        for mid, mm in sorted(mem.maps.items()):
            if mm.visited:
                map_parts.append(
                    f"{mid}({mm.exploration_pct:.0f}%, {mm.kills}k)"
                )
        maps_str = _truncate(", ".join(map_parts) if map_parts else "none", 50)
        lines.append(_box_line(f"  Maps: {maps_str}"))

        keys_str = ", ".join(sorted(mem.keys_collected)) if mem.keys_collected else "none"
        lines.append(_box_line(
            f"  Keys: {_truncate(keys_str, 50)}"
        ))
        lines.append(_box_divider())

        # ── Footer ──────────────────────────────────────────────────
        lines.append(_box_line(
            f"  Time: {game_seconds:.0f}s game / {elapsed:.0f}s real   "
            f"Tic: {tic}"
        ))
        lines.append(_box_line(
            f"  {DIM}Press [q] or [ESC] in terminal to quit{RESET}"
        ))
        lines.append(_box_bottom())

        return lines


def _angle_to_dir_short(angle):
    """Convert relative angle to compact 2-char direction string."""
    if -22.5 < angle <= 22.5:
        return "F"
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
        return "B"
