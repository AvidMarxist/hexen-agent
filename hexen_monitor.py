#!/usr/bin/env python3
"""
HEXEN AGENT MONITOR
====================
Live dashboard for watching Claude-powered Hexen agent games in real-time.
Reads JSONL events from ~/.hexen_agent.log and displays a curses-based
dashboard with game state, Claude decisions, and stats.

Usage:
    python3 hexen_monitor.py              # Live monitor (watches log file)
    python3 hexen_monitor.py --summary    # Print summary stats (no curses)

Run alongside:
    python3 hexen_agent.py --agent            # Visual mode (single game)
    python3 hexen_agent.py --agent --games 5  # Batch mode (multiple games)
"""

import curses
import json
import os
import sys
import time
import argparse
from collections import deque

LOG_PATH = os.path.expanduser("~/.hexen_agent.log")

# Color pair IDs
CP_TITLE = 1
CP_HEADER = 2
CP_NORMAL = 3
CP_GOOD = 4
CP_WARN = 5
CP_BAD = 6
CP_CLAUDE = 7
CP_DIM = 8
CP_HIGHLIGHT = 9


def init_colors():
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(CP_TITLE, curses.COLOR_MAGENTA, -1)
    curses.init_pair(CP_HEADER, curses.COLOR_CYAN, -1)
    curses.init_pair(CP_NORMAL, curses.COLOR_WHITE, -1)
    curses.init_pair(CP_GOOD, curses.COLOR_GREEN, -1)
    curses.init_pair(CP_WARN, curses.COLOR_YELLOW, -1)
    curses.init_pair(CP_BAD, curses.COLOR_RED, -1)
    curses.init_pair(CP_CLAUDE, curses.COLOR_MAGENTA, -1)
    curses.init_pair(CP_DIM, curses.COLOR_WHITE, -1)
    curses.init_pair(CP_HIGHLIGHT, curses.COLOR_BLACK, curses.COLOR_CYAN)


def safe_addstr(scr, y, x, text, attr=0):
    """Write text safely, truncating to screen width."""
    h, w = scr.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    text = str(text)[:w - x - 1]
    try:
        scr.addstr(y, x, text, attr)
    except curses.error:
        pass


class AgentMonitor:
    """Reads agent log and maintains dashboard state."""

    def __init__(self):
        self.events = []
        self.claude_decisions = deque(maxlen=20)  # Last 20 Claude calls
        self.snapshots = deque(maxlen=50)
        self.games = []  # Completed game results
        self.current_game = None
        self.file_pos = 0
        self.total_calls = 0
        self.total_latency = 0.0
        self.total_fallbacks = 0
        self.errors = 0
        self._last_snapshot = {}
        self._start_time = time.time()

    def read_new_events(self):
        """Read any new JSONL lines from the log file."""
        if not os.path.exists(LOG_PATH):
            return []

        new_events = []
        try:
            with open(LOG_PATH, 'r') as f:
                f.seek(self.file_pos)
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            event = json.loads(line)
                            new_events.append(event)
                            self._process_event(event)
                        except json.JSONDecodeError:
                            pass
                self.file_pos = f.tell()
        except OSError:
            pass

        return new_events

    def _process_event(self, event):
        """Update internal state from an event."""
        etype = event.get("event", "")

        if etype == "game_start":
            self.current_game = {
                "game_id": event.get("game", 1),
                "mode": event.get("mode", "unknown"),
                "map_id": event.get("map_id", "MAP01"),
                "map_name": event.get("map_name", ""),
                "hub": event.get("hub", 1),
                "player_class": event.get("player_class", "Fighter"),
                "skill": event.get("skill", "Normal"),
                "start_time": event.get("ts", time.time()),
                "calls": 0,
                "fallbacks": 0,
            }

        elif etype == "claude_call":
            self.total_calls += 1
            latency = event.get("latency", 0)
            self.total_latency += latency
            self.claude_decisions.append(event)
            if self.current_game:
                self.current_game["calls"] += 1

        elif etype == "claude_error":
            self.errors += 1

        elif etype == "fallback":
            self.total_fallbacks += 1
            if self.current_game:
                self.current_game["fallbacks"] += 1

        elif etype == "snapshot":
            self._last_snapshot = event
            self.snapshots.append(event)

        elif etype == "game_end":
            self.games.append(event)
            self.current_game = None

    def get_stats(self):
        """Return computed stats."""
        avg_latency = self.total_latency / self.total_calls if self.total_calls > 0 else 0
        return {
            "total_calls": self.total_calls,
            "avg_latency": avg_latency,
            "total_fallbacks": self.total_fallbacks,
            "errors": self.errors,
            "games_completed": len(self.games),
        }


def draw_dashboard(scr, monitor):
    """Draw the full monitoring dashboard."""
    scr.erase()
    h, w = scr.getmaxyx()
    stats = monitor.get_stats()

    # Title bar
    title = " HEXEN AGENT MONITOR "
    safe_addstr(scr, 0, 0, " " * min(w, 200), curses.color_pair(CP_HIGHLIGHT))
    safe_addstr(scr, 0, max(0, (w - len(title)) // 2), title,
               curses.color_pair(CP_HIGHLIGHT) | curses.A_BOLD)

    y = 2

    # === Game Status ===
    safe_addstr(scr, y, 1, "GAME STATUS", curses.color_pair(CP_HEADER) | curses.A_BOLD)
    y += 1

    if monitor.current_game:
        g = monitor.current_game
        elapsed = time.time() - g.get("start_time", time.time())
        m, s = divmod(int(elapsed), 60)
        map_id = g.get("map_id", "MAP01")
        map_name = g.get("map_name", "")
        hub = g.get("hub", 1)
        map_str = f"{map_id}"
        if map_name:
            map_str += f" {map_name}"
        safe_addstr(scr, y, 2,
                   f"Game #{g['game_id']}  Mode: {g['mode']}  "
                   f"Map: {map_str}  Hub: {hub}",
                   curses.color_pair(CP_NORMAL))
        y += 1
        safe_addstr(scr, y, 2,
                   f"Class: {g.get('player_class', '?')}  "
                   f"Skill: {g.get('skill', '?')}  "
                   f"Elapsed: {m}m{s:02d}s",
                   curses.color_pair(CP_NORMAL))
        y += 1
        safe_addstr(scr, y, 2,
                   f"Claude calls: {g['calls']}  "
                   f"Fallbacks: {g['fallbacks']}  "
                   f"Errors: {monitor.errors}",
                   curses.color_pair(CP_NORMAL))
    elif monitor.games:
        last = monitor.games[-1]
        status = "ALIVE" if not last.get("dead", True) else "DIED"
        cp = CP_GOOD if not last.get("dead", True) else CP_BAD
        safe_addstr(scr, y, 2,
                   f"Last result: {status}  Map: {last.get('map_id', '?')}  "
                   f"Kills: {last.get('kills', 0)}  "
                   f"Claude calls: {last.get('claude_calls', 0)}",
                   curses.color_pair(cp))
    else:
        safe_addstr(scr, y, 2, "Waiting for agent...",
                   curses.color_pair(CP_DIM) | curses.A_BLINK)
        y += 1
        safe_addstr(scr, y, 2, f"Watching: {LOG_PATH}", curses.color_pair(CP_DIM))
        y += 1
        safe_addstr(scr, y, 2, "Start a game: python3 hexen_agent.py --agent",
                   curses.color_pair(CP_DIM))

    y += 2

    # === Player State (from last snapshot) ===
    snap = monitor._last_snapshot
    if snap:
        safe_addstr(scr, y, 1, "PLAYER STATE",
                   curses.color_pair(CP_HEADER) | curses.A_BOLD)
        y += 1

        # Stats line
        safe_addstr(scr, y, 2,
                   f"Kills: {snap.get('kills', 0)}  "
                   f"Items: {snap.get('items', 0)}  "
                   f"Secrets: {snap.get('secrets', 0)}  "
                   f"Explore: {snap.get('explore_pct', 0):.0f}%",
                   curses.color_pair(CP_NORMAL))
        y += 1

        # HP bar
        hp = snap.get("health", 0)
        max_hp = 100
        hp_pct = min(hp / max_hp * 100, 100) if max_hp > 0 else 0
        hp_cp = CP_GOOD if hp_pct > 60 else (CP_WARN if hp_pct > 30 else CP_BAD)
        bar_width = 20
        filled = int(hp_pct / 100 * bar_width)
        hp_bar = "#" * filled + "-" * (bar_width - filled)
        safe_addstr(scr, y, 2, f"HP: [{hp_bar}] {hp}/{max_hp}",
                   curses.color_pair(hp_cp))
        y += 1

        # Armor + Mana
        armor = snap.get("armor", 0)
        blue_mana = snap.get("blue_mana", 0)
        green_mana = snap.get("green_mana", 0)
        safe_addstr(scr, y, 2,
                   f"Armor: {armor}  Blue Mana: {blue_mana}  Green Mana: {green_mana}",
                   curses.color_pair(CP_NORMAL))
        y += 1

        # Weapon + enemies
        weapon = snap.get("weapon", f"Weapon {snap.get('weapon_slot', '?')}")
        weapon_slot = snap.get("weapon_slot", "?")
        enemies_visible = snap.get("enemies_visible", 0)
        safe_addstr(scr, y, 2,
                   f"Weapon: {weapon} (slot {weapon_slot})",
                   curses.color_pair(CP_NORMAL))
        y += 1
        safe_addstr(scr, y, 2,
                   f"Enemies visible: {enemies_visible}",
                   curses.color_pair(CP_WARN if enemies_visible > 0 else CP_NORMAL))
        y += 2

    # === Claude Stats ===
    safe_addstr(scr, y, 1, "CLAUDE INFERENCE",
               curses.color_pair(CP_HEADER) | curses.A_BOLD)
    y += 1
    safe_addstr(scr, y, 2,
               f"Calls: {stats['total_calls']}  "
               f"Avg latency: {stats['avg_latency']:.2f}s  "
               f"Fallbacks: {stats['total_fallbacks']}  "
               f"Errors: {stats['errors']}",
               curses.color_pair(CP_CLAUDE))
    y += 1
    if monitor.total_latency > 0:
        safe_addstr(scr, y, 2,
                   f"Total inference: {monitor.total_latency:.1f}s  "
                   f"Session uptime: {time.time() - monitor._start_time:.0f}s",
                   curses.color_pair(CP_DIM))
    y += 2

    # === Recent Decisions ===
    safe_addstr(scr, y, 1, "RECENT CLAUDE DECISIONS",
               curses.color_pair(CP_HEADER) | curses.A_BOLD)
    y += 1

    col_action = 2
    col_lat = 24
    col_trigger = 33
    col_reason = 49
    safe_addstr(scr, y, col_action, "Action",
               curses.color_pair(CP_DIM) | curses.A_UNDERLINE)
    safe_addstr(scr, y, col_lat, "Latency",
               curses.color_pair(CP_DIM) | curses.A_UNDERLINE)
    safe_addstr(scr, y, col_trigger, "Trigger",
               curses.color_pair(CP_DIM) | curses.A_UNDERLINE)
    safe_addstr(scr, y, col_reason, "Reason",
               curses.color_pair(CP_DIM) | curses.A_UNDERLINE)
    y += 1

    decisions = list(monitor.claude_decisions)
    max_rows = max(0, min(len(decisions), h - y - 5))
    shown = list(reversed(decisions[-max_rows:])) if max_rows > 0 else []
    for i, d in enumerate(shown):
        action = d.get("action", "?")
        if action is None:
            action = "ERROR"
        action = action[:20]
        latency = d.get("latency", 0)
        trigger = (d.get("trigger") or "")[:14]
        reason = (d.get("reason") or "")[:w - col_reason - 2]
        lat_cp = CP_GOOD if latency < 2 else (CP_WARN if latency < 5 else CP_BAD)
        row_cp = CP_CLAUDE if i == 0 else CP_NORMAL  # Highlight newest

        safe_addstr(scr, y, col_action, action,
                   curses.color_pair(row_cp) | (curses.A_BOLD if i == 0 else 0))
        safe_addstr(scr, y, col_lat, f"{latency:>5.1f}s",
                   curses.color_pair(lat_cp))
        safe_addstr(scr, y, col_trigger, trigger,
                   curses.color_pair(CP_DIM))
        safe_addstr(scr, y, col_reason, reason,
                   curses.color_pair(CP_NORMAL))
        y += 1
        if y >= h - 5:
            break

    # === Completed Games (bottom section) ===
    if monitor.games and y < h - 2:
        y = max(y + 1, h - 2 - len(monitor.games[:5]))
        safe_addstr(scr, y - 1, 1, f"COMPLETED GAMES ({len(monitor.games)})",
                   curses.color_pair(CP_HEADER) | curses.A_BOLD)
        for g in monitor.games[-min(3, h - y - 1):]:
            if y >= h - 1:
                break
            status = "ALIVE" if not g.get("dead", True) else "DIED"
            cp = CP_GOOD if not g.get("dead", True) else CP_BAD
            map_id = g.get("map_id", "?")
            safe_addstr(scr, y, 2,
                       f"#{g.get('game', '?'):<3} {map_id:<6} {status:<5}  "
                       f"K:{g.get('kills', 0):>3}  I:{g.get('items', 0):>3}  "
                       f"Explore:{g.get('explore_pct', 0):>3.0f}%  "
                       f"Claude:{g.get('claude_calls', 0):>3}"
                       f"({g.get('avg_latency', 0):.1f}s)",
                       curses.color_pair(cp))
            y += 1

    # Footer
    safe_addstr(scr, h - 1, 0, " " * min(w, 200), curses.color_pair(CP_HIGHLIGHT))
    safe_addstr(scr, h - 1, 1, " [q] Quit  [c] Clear log  Refreshing every 500ms",
               curses.color_pair(CP_HIGHLIGHT))

    scr.refresh()


def run_monitor(scr):
    """Main monitoring loop."""
    curses.curs_set(0)
    scr.nodelay(True)
    scr.keypad(True)
    init_colors()

    monitor = AgentMonitor()

    while True:
        monitor.read_new_events()
        draw_dashboard(scr, monitor)

        # Handle input
        try:
            key = scr.getch()
        except curses.error:
            key = -1

        if key == ord('q'):
            break
        elif key == ord('c'):
            try:
                open(LOG_PATH, 'w').close()
            except OSError:
                pass
            monitor = AgentMonitor()

        curses.napms(500)


def print_summary():
    """Print summary stats from log file (no curses)."""
    if not os.path.exists(LOG_PATH):
        print(f"No agent log found at {LOG_PATH}")
        print("Run: python3 hexen_agent.py --agent --games N")
        return

    monitor = AgentMonitor()
    with open(LOG_PATH, 'r') as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    event = json.loads(line)
                    monitor._process_event(event)
                except json.JSONDecodeError:
                    pass

    stats = monitor.get_stats()

    print("=" * 60)
    print("HEXEN AGENT - Session Summary")
    print("=" * 60)
    print(f"  Claude calls:    {stats['total_calls']}")
    print(f"  Avg latency:     {stats['avg_latency']:.2f}s")
    print(f"  Fallbacks:       {stats['total_fallbacks']}")
    print(f"  Errors:          {stats['errors']}")
    print(f"  Games completed: {stats['games_completed']}")

    if monitor.games:
        print()
        print("GAME RESULTS:")
        print(f"  {'#':<4} {'Result':<8} {'Map':<8} {'Kills':>5} {'Items':>5} "
              f"{'Explore':>7} {'Calls':>6} {'Avg Lat':>8}")
        print("  " + "-" * 60)
        for g in monitor.games:
            status = "ALIVE" if not g.get("dead", True) else "DIED"
            print(f"  {g.get('game', '?'):<4} {status:<8} "
                  f"{g.get('map_id', '?'):<8} {g.get('kills', 0):>5} "
                  f"{g.get('items', 0):>5} {g.get('explore_pct', 0):>6.0f}% "
                  f"{g.get('claude_calls', 0):>6} {g.get('avg_latency', 0):>7.1f}s")

        if len(monitor.games) > 1:
            avg_kills = sum(g.get("kills", 0) for g in monitor.games) / len(monitor.games)
            avg_items = sum(g.get("items", 0) for g in monitor.games) / len(monitor.games)
            avg_explore = sum(g.get("explore_pct", 0) for g in monitor.games) / len(monitor.games)
            avg_calls = sum(g.get("claude_calls", 0) for g in monitor.games) / len(monitor.games)
            print("  " + "-" * 60)
            print(f"  {'AVG':<4} {'':>8} {'':>8} {avg_kills:>5.1f} "
                  f"{avg_items:>5.1f} {avg_explore:>6.0f}% {avg_calls:>6.0f}")

    if monitor.claude_decisions:
        print()
        print("LAST 10 CLAUDE DECISIONS:")
        for d in list(monitor.claude_decisions)[-10:]:
            action = d.get("action", "?")
            latency = d.get("latency", 0)
            trigger = d.get("trigger", "")
            reason = (d.get("reason") or "")[:50]
            print(f"  {action:<20} {latency:>5.1f}s  [{trigger:<14}] {reason}")


def main():
    parser = argparse.ArgumentParser(description="Hexen Agent Monitor")
    parser.add_argument("--summary", action="store_true",
                       help="Print summary stats (no curses)")
    args = parser.parse_args()

    if args.summary:
        print_summary()
    else:
        curses.wrapper(run_monitor)


if __name__ == "__main__":
    main()
