#!/usr/bin/env python3
"""Hexen AI Agent — CLI entry point, ViZDoom game creation, game loops.

Usage:
    python3 hexen_agent.py                     # Bot mode, visual + panel
    python3 hexen_agent.py --agent             # Hybrid Claude mode, visual + panel
    python3 hexen_agent.py --no-panel          # Visual mode, scrolling telemetry
    python3 hexen_agent.py --bot --games 5     # Bot batch (headless)
    python3 hexen_agent.py --agent --games 3   # Agent batch (headless)
    python3 hexen_agent.py --class mage        # Play as Mage
    python3 hexen_agent.py --map MAP06         # Start on specific map
    python3 hexen_agent.py --skill 5           # Nightmare difficulty
"""

import argparse
import os
import select
import sys
import termios
import time
import tty

import vizdoom as vzd

from hexen_constants import (
    BUTTONS, GAME_VARS, NUM_BUTTONS, TICS_PER_SECOND,
    SKILL_LEVELS, DEFAULT_SKILL, PLAYER_CLASSES,
    action_nothing,
)
from hexen_state import HexenState
from hexen_bot import HexenRuleBot
from hexen_brain import HexenAgent
from hexen_panel import TerminalPanel

# Paths
VZD_DIR = os.path.dirname(vzd.__file__)
VZD_BINARY = os.path.join(VZD_DIR, "vizdoom")
# hexen.wad must be the only .wad in the ViZDoom package directory.
# Setup: copy HEXEN.WAD there and remove/rename the freedoom WADs.
# See README or run: cp "/path/to/HEXEN.WAD" "$(python3 -c 'import vizdoom,os;print(os.path.dirname(vizdoom.__file__))')/hexen.wad"
HEXEN_WAD_IN_VZD = os.path.join(VZD_DIR, "hexen.wad")


def _check_quit_key():
    """Non-blocking check if 'q' or ESC was pressed in the terminal.

    Returns True if a quit key was detected. Requires stdin to be in
    raw/cbreak mode (set up by the game loop caller).
    """
    if select.select([sys.stdin], [], [], 0)[0]:
        ch = sys.stdin.read(1)
        return ch in ('q', 'Q', '\x1b')  # q, Q, or ESC
    return False


def create_game(map_id="MAP01", skill=DEFAULT_SKILL, visible=True,
                screen_res=vzd.ScreenResolution.RES_640X480):
    """Create and configure a ViZDoom game instance for Hexen.

    hexen.wad must be the sole IWAD in the ViZDoom package directory.
    Returns configured DoomGame (not yet init'd).
    """
    game = vzd.DoomGame()
    game.set_doom_game_path(VZD_BINARY)
    # No set_doom_scenario_path or -iwad needed — engine auto-detects
    # hexen.wad as the only IWAD in its package directory.
    game.set_doom_map(map_id)

    # Display
    game.set_window_visible(visible)
    game.set_screen_resolution(screen_res)
    game.set_screen_format(vzd.ScreenFormat.RGB24)
    game.set_render_hud(True)
    game.set_render_crosshair(True)
    game.set_render_weapon(True)

    # Buffers
    game.set_depth_buffer_enabled(True)
    game.set_labels_buffer_enabled(True)
    game.set_objects_info_enabled(True)
    game.set_sectors_info_enabled(True)

    # Game variables
    for gv in GAME_VARS:
        game.add_available_game_variable(gv)

    # Buttons
    for btn in BUTTONS:
        game.add_available_button(btn)

    # Game settings
    game.set_mode(vzd.Mode.PLAYER)
    game.set_doom_skill(skill)
    game.set_episode_timeout(0)  # no timeout

    return game


def visual_game_loop(game, agent, map_id="MAP01", player_class="Fighter",
                     speed=1.0, use_panel=True):
    """Run a visual game with the ViZDoom window open.

    Displays telemetry in the terminal alongside the game window.
    When use_panel=True, shows a rich ANSI terminal panel (default).
    When use_panel=False, falls back to scrolling one-line telemetry.
    """
    agent.reset(map_id)
    game.new_episode()

    tic = 0
    start_time = time.time()
    last_print_tic = 0

    # Panel setup
    panel = None
    if use_panel:
        mode = "AGENT" if agent.use_claude else "BOT"
        panel = TerminalPanel(
            player_class=player_class, map_id=map_id, mode=mode,
        )
        panel.start()
        agent._panel = panel  # wire panel for THINKING indicator
    else:
        print(f"\n{'='*60}")
        print(f"  HEXEN AGENT — {agent.get_telemetry(HexenState()).get('mode', 'BOT')} mode")
        print(f"  Class: {player_class} | Map: {map_id} | Skill: {game.get_doom_skill()}")
        print(f"{'='*60}\n")

    # Put terminal in cbreak mode so we can detect quit key without blocking
    old_term_settings = None
    quit_by_key = False
    try:
        old_term_settings = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
    except (termios.error, OSError):
        pass  # not a TTY (e.g. piped input) — skip key detection

    try:
        while not game.is_episode_finished():
            # Check for quit key (q or ESC in terminal)
            if old_term_settings and _check_quit_key():
                quit_by_key = True
                break

            state = game.get_state()
            if state is None:
                break

            # Build HexenState
            hs = HexenState.from_vizdoom(
                state, map_id=map_id, player_class=player_class, tic=tic,
            )

            if hs.dead:
                if panel:
                    # Show final panel state before death message
                    elapsed = time.time() - start_time
                    panel.update(hs, agent, tic, elapsed)
                else:
                    print(f"\n  DIED at tic {tic} ({tic/TICS_PER_SECOND:.1f}s)")
                break

            # Get action
            action, reason, was_claude = agent.decide(hs)

            # Execute
            reward = game.make_action(action)
            tic += 1

            # Update display every ~1 second
            if tic - last_print_tic >= TICS_PER_SECOND:
                elapsed = time.time() - start_time
                if panel:
                    panel.update(hs, agent, tic, elapsed)
                else:
                    tel = agent.get_telemetry(hs)
                    _print_telemetry(hs, tel, tic, elapsed)
                last_print_tic = tic

            # Record Claude consultations
            if was_claude:
                if panel:
                    # Extract action name and trigger from the reason string
                    # Reason format: "[CLAUDE/trigger] actual reason text"
                    action_name = ""
                    trigger = ""
                    claude_reason = reason
                    if reason.startswith("[CLAUDE/"):
                        bracket_end = reason.find("]")
                        if bracket_end > 0:
                            trigger = reason[8:bracket_end]
                            claude_reason = reason[bracket_end + 2:]
                            # Try to extract action name from the claude_reason
                            action_name = claude_reason.split()[0] if claude_reason else ""
                    panel.record_claude_decision(
                        action=action_name,
                        trigger=trigger,
                        latency=agent.last_claude_latency,
                        reason=claude_reason,
                    )
                    # Force panel refresh to show Claude decision immediately
                    elapsed = time.time() - start_time
                    panel.update(hs, agent, tic, elapsed)
                else:
                    print(f"  [CLAUDE] {reason}")

            # Speed control
            if speed < 10:
                time.sleep(max(0, (1.0 / TICS_PER_SECOND / speed) - 0.001))

    except KeyboardInterrupt:
        if not panel:
            print("\n  Interrupted by user.")
    finally:
        # Restore terminal settings
        if old_term_settings:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_term_settings)

    # Stop panel and show summary
    if panel:
        panel.stop()

    elapsed = time.time() - start_time
    final_hs = hs if not game.is_episode_finished() else None
    agent.log_game_end(final_hs)
    _print_game_summary(final_hs, agent, tic, elapsed)
    return tic


def batch_game_loop(game, agent, map_id="MAP01", player_class="Fighter",
                    max_tics=35000):
    """Run a headless game. Returns stats dict."""
    agent.reset(map_id)
    game.new_episode()

    tic = 0
    start_time = time.time()

    while not game.is_episode_finished() and tic < max_tics:
        state = game.get_state()
        if state is None:
            break

        hs = HexenState.from_vizdoom(
            state, map_id=map_id, player_class=player_class, tic=tic,
        )

        if hs.dead:
            break

        action, reason, was_claude = agent.decide(hs)
        game.make_action(action)
        tic += 1

    elapsed = time.time() - start_time

    # Final state
    final_state = game.get_state()
    final_hs = HexenState.from_vizdoom(
        final_state, map_id=map_id, player_class=player_class, tic=tic,
    ) if final_state else HexenState(dead=True, tic=tic)

    agent.log_game_end(final_hs)

    return {
        "tics": tic,
        "game_seconds": tic / TICS_PER_SECOND,
        "real_seconds": elapsed,
        "kills": final_hs.kill_count,
        "items": final_hs.item_count,
        "secrets": final_hs.secret_count,
        "health": final_hs.health,
        "dead": final_hs.dead or game.is_episode_finished(),
        "explore_pct": agent.bot.navigator.exploration_pct(map_id) if hasattr(agent, 'bot') else 0,
        "claude_calls": getattr(agent, 'claude_calls', 0),
        "claude_avg_latency": getattr(agent, 'avg_claude_latency', 0),
        "claude_fallbacks": getattr(agent, 'claude_fallbacks', 0),
    }


def run_batch(num_games, agent_mode=False, map_id="MAP01", player_class="Fighter",
              skill=DEFAULT_SKILL, max_tics=35000):
    """Run multiple headless games and print statistics."""
    mode_name = "AGENT" if agent_mode else "BOT"
    print(f"\n{'='*60}")
    print(f"  HEXEN BATCH — {mode_name} mode × {num_games} games")
    print(f"  Class: {player_class} | Map: {map_id} | Skill: {skill}")
    print(f"{'='*60}\n")

    all_stats = []

    for i in range(num_games):
        game = create_game(
            map_id=map_id, skill=skill, visible=False,
            screen_res=vzd.ScreenResolution.RES_320X240,
        )
        game.init()

        if agent_mode:
            agent = HexenAgent(player_class=player_class, use_claude=True)
        else:
            agent = HexenAgent(player_class=player_class, use_claude=False)

        stats = batch_game_loop(game, agent, map_id=map_id,
                                player_class=player_class, max_tics=max_tics)
        game.close()

        all_stats.append(stats)
        status = "DIED" if stats["dead"] else "ALIVE"
        print(f"  Game {i+1}/{num_games}: {status} | "
              f"Tics:{stats['tics']} ({stats['game_seconds']:.1f}s) | "
              f"Kills:{stats['kills']} Items:{stats['items']} | "
              f"Explore:{stats['explore_pct']:.0f}% | "
              f"Real:{stats['real_seconds']:.1f}s", end="")
        if agent_mode:
            print(f" | Claude:{stats['claude_calls']}({stats['claude_avg_latency']:.1f}s) "
                  f"Falls:{stats['claude_fallbacks']}", end="")
        print()

    # Summary
    if all_stats:
        print(f"\n{'─'*60}")
        avg_kills = sum(s["kills"] for s in all_stats) / len(all_stats)
        avg_tics = sum(s["tics"] for s in all_stats) / len(all_stats)
        avg_explore = sum(s["explore_pct"] for s in all_stats) / len(all_stats)
        avg_real = sum(s["real_seconds"] for s in all_stats) / len(all_stats)
        deaths = sum(1 for s in all_stats if s["dead"])
        print(f"  SUMMARY ({num_games} games):")
        print(f"    Avg kills: {avg_kills:.1f}")
        print(f"    Avg tics: {avg_tics:.0f} ({avg_tics/TICS_PER_SECOND:.1f}s game time)")
        print(f"    Avg explore: {avg_explore:.0f}%")
        print(f"    Deaths: {deaths}/{num_games}")
        print(f"    Avg real time: {avg_real:.1f}s")
        if agent_mode:
            avg_calls = sum(s["claude_calls"] for s in all_stats) / len(all_stats)
            avg_lat = sum(s["claude_avg_latency"] for s in all_stats) / max(1, sum(1 for s in all_stats if s["claude_calls"] > 0))
            avg_falls = sum(s["claude_fallbacks"] for s in all_stats) / len(all_stats)
            print(f"    Avg Claude calls: {avg_calls:.1f}")
            print(f"    Avg Claude latency: {avg_lat:.1f}s")
            print(f"    Avg fallbacks: {avg_falls:.1f}")
        print(f"{'─'*60}\n")


def _print_telemetry(hs, tel, tic, elapsed):
    """Print one-line telemetry to terminal."""
    print(f"  [{tic/TICS_PER_SECOND:6.1f}s] HP:{hs.health:3d} Armor:{hs.armor:2d} "
          f"Mana:{hs.blue_mana:2d}B/{hs.green_mana:2d}G "
          f"K:{hs.kill_count:2d} Wpn:{hs.weapon_name():15s} "
          f"Layer:{tel['layer']:8s} {tel['reason'][:40]}")


def _print_game_summary(hs, agent, tic, elapsed):
    """Print end-of-game summary."""
    print(f"\n{'─'*60}")
    print(f"  GAME OVER")
    print(f"  Tics: {tic} ({tic/TICS_PER_SECOND:.1f}s game, {elapsed:.1f}s real)")
    if hs:
        print(f"  HP: {hs.health} | Kills: {hs.kill_count} | Items: {hs.item_count}")
    tel = agent.get_telemetry(hs or HexenState())
    if tel.get("claude_calls", 0) > 0:
        print(f"  Claude: {tel['claude_calls']} calls, "
              f"{tel['claude_avg_latency']} avg, "
              f"{tel['claude_fallbacks']} fallbacks")
    print(f"  Hub memory: {tel.get('hub_memory', 'none')}")
    print(f"{'─'*60}\n")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Hexen AI Agent — plays Hexen via ViZDoom",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 hexen_agent.py                     # Bot mode, visual
  python3 hexen_agent.py --agent             # Claude hybrid mode, visual
  python3 hexen_agent.py --bot --games 5     # Bot batch (headless)
  python3 hexen_agent.py --agent --games 3   # Agent batch (headless)
  python3 hexen_agent.py --class mage        # Play as Mage
  python3 hexen_agent.py --map MAP06         # Start on Hub 2
  python3 hexen_agent.py --skill 5           # Nightmare difficulty
""",
    )
    parser.add_argument("--agent", action="store_true",
                        help="Use Claude hybrid mode (bot + Claude for tactical decisions)")
    parser.add_argument("--bot", action="store_true",
                        help="Bot-only mode (no Claude, default)")
    parser.add_argument("--games", type=int, default=0,
                        help="Number of games for batch mode (headless)")
    parser.add_argument("--class", dest="player_class", default="Fighter",
                        choices=["Fighter", "Cleric", "Mage", "fighter", "cleric", "mage"],
                        help="Player class (default: Fighter)")
    parser.add_argument("--map", default="MAP01",
                        help="Starting map (default: MAP01)")
    parser.add_argument("--skill", type=int, default=DEFAULT_SKILL,
                        choices=[1, 2, 3, 4, 5],
                        help=f"Difficulty 1-5 (default: {DEFAULT_SKILL})")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="Visual mode speed multiplier (default: 1.0)")
    parser.add_argument("--max-tics", type=int, default=35000,
                        help="Max tics per game in batch mode (default: 35000 = ~17 min)")
    parser.add_argument("--no-panel", action="store_true",
                        help="Disable rich terminal panel, use scrolling telemetry instead")
    return parser.parse_args()


def main():
    args = parse_args()

    # Normalize class name
    player_class = args.player_class.capitalize()
    if player_class not in ("Fighter", "Cleric", "Mage"):
        print(f"Unknown class: {player_class}. Using Fighter.")
        player_class = "Fighter"

    # Check WAD exists in ViZDoom directory
    if not os.path.exists(HEXEN_WAD_IN_VZD):
        print(f"ERROR: hexen.wad not found at {HEXEN_WAD_IN_VZD}")
        print("Setup: copy HEXEN.WAD into the ViZDoom package directory:")
        print(f'  cp "/path/to/HEXEN.WAD" "{HEXEN_WAD_IN_VZD}"')
        print("And remove/rename the freedoom WADs in that directory.")
        sys.exit(1)

    # Batch mode
    if args.games > 0:
        run_batch(
            num_games=args.games,
            agent_mode=args.agent,
            map_id=args.map,
            player_class=player_class,
            skill=args.skill,
            max_tics=args.max_tics,
        )
        return

    # Visual mode
    game = create_game(
        map_id=args.map,
        skill=args.skill,
        visible=True,
        screen_res=vzd.ScreenResolution.RES_640X480,
    )

    try:
        game.init()
    except Exception as e:
        print(f"ERROR initializing ViZDoom: {e}")
        print("Make sure ViZDoom is properly installed: pip install vizdoom")
        sys.exit(1)

    use_claude = args.agent
    agent = HexenAgent(player_class=player_class, use_claude=use_claude)

    try:
        visual_game_loop(
            game, agent,
            map_id=args.map,
            player_class=player_class,
            speed=args.speed,
            use_panel=not args.no_panel,
        )
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        game.close()


if __name__ == "__main__":
    main()
