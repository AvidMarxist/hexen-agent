"""HexenAgent: hybrid controller — bot for routine tics, Claude for tactical decisions.

Ports the Depths of Dread AgentPlayer architecture to 3D FPS via ViZDoom.
"""

import json
import os
import subprocess
import sys
import time

from hexen_constants import (
    ACTION_MAP, TICS_PER_SECOND, NUM_BUTTONS,
    action_nothing, action_forward,
)
from hexen_state import HexenState, serialize_for_claude
from hexen_bot import HexenRuleBot
from hexen_memory import HubMemory

# Agent-commons: universal agentic testing framework (optional)
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'agent-commons'))
    from agent_commons import (
        ProgressStallDetector, ActionRepetitionDetector, ResourceBudgetMonitor,
        DecisionTrace, StateSnapshotManager, ActionDistribution,
        StructuredOutputValidator, StallRecoveryManager,
        FeatureCoverageTracker, NoveltySeekerBias, HEXEN_FEATURES,
        PostRunSummaryReport, DeathAutopsy,
        CallBudgetManager, TriggerDeduplicator,
    )
    HAS_AGENT_COMMONS = True
except ImportError:
    HAS_AGENT_COMMONS = False


# Claude binary path
CLAUDE_BIN = "/Users/will/.local/bin/claude"

# JSONL event log
LOG_PATH = os.path.expanduser("~/.hexen_agent.log")
SNAPSHOT_INTERVAL = 175  # ~5 seconds at 35 tics/sec

# System prompt for Claude — tactical advisor for Hexen
SYSTEM_PROMPT = """You play Hexen (1995 FPS). You're a tactical AI advisor.

Given game state, return ONE action as JSON: {"action": "<name>", "reason": "<1 sentence>"}

ACTIONS (pick exactly one):
Movement: forward, backward, strafe_left, strafe_right, turn_left, turn_right, turn_around, run_forward, jump
Combat: attack, forward_attack, circle_strafe_left, circle_strafe_right, retreat_attack, kite
Weapons: weapon1 (fist), weapon2 (basic), weapon3 (advanced), weapon4 (ultimate)
Interact: use, open_door, press_switch
Idle: wait

HEXEN TIPS:
- Centaurs block frontal attacks — circle strafe them
- Dark Bishops teleport — close distance fast
- Afrits fly and shoot fireballs — strafe to dodge, use ranged
- Save mana for tough fights; fist weapons cost nothing
- USE on walls to find secrets and switches
- Hub system: maps interconnect, backtrack with keys"""


class HexenAgent:
    """Hybrid AI: HexenRuleBot for routine tics, Claude Haiku for tactical decisions."""

    # Class-level game counter for log clearing
    _game_number = 0

    def __init__(self, player_class="Fighter", use_claude=True):
        self.bot = HexenRuleBot()
        self.memory = HubMemory()
        self.player_class = player_class
        self.use_claude = use_claude

        # Claude call tracking
        self.claude_calls = 0
        self.claude_total_latency = 0.0
        self.claude_fallbacks = 0
        self.claude_errors = 0
        self.last_claude_action = ""
        self.last_claude_reason = ""
        self.last_claude_latency = 0.0

        # Trigger cooldowns (tic of last trigger)
        self._cooldowns = {
            "boss": 0,
            "new_map": 0,
            "low_hp_combat": 0,
            "multi_enemy": 0,
            "combat": 0,
            "high_threat": 0,
            "stuck": 0,
            "new_area": 0,
        }

        # State tracking
        self._last_map = None
        self._last_grid_cell = None
        self._trigger_reason = ""

        # Terminal panel reference (set externally for THINKING indicator)
        self._panel = None

        # JSONL logging
        self._log_initialized = False
        self._last_snapshot_tic = 0

        # --- Agent-commons integration ---
        if HAS_AGENT_COMMONS:
            log_dir = os.path.expanduser("~/.hexen_agent_traces")
            os.makedirs(log_dir, exist_ok=True)
            trace_path = os.path.join(log_dir, f"game_{HexenAgent._game_number}.jsonl")
            self._ac_trace = DecisionTrace(trace_path)
            self._ac_snapshots = StateSnapshotManager(
                snapshot_dir=log_dir, every_n_turns=50)
            self._ac_actions = ActionDistribution()
            self._ac_stall = ProgressStallDetector(threshold=300)  # ~8.5s of no progress
            self._ac_rep = ActionRepetitionDetector(window=30, repeat_threshold=8)
            self._ac_coverage = FeatureCoverageTracker()
            self._ac_coverage.register_features(HEXEN_FEATURES)
            self._ac_novelty = NoveltySeekerBias(weight=0.3)
            self._ac_budget = CallBudgetManager(per_game=300, per_batch=1800)
            self._ac_validator = StructuredOutputValidator()
            self._ac_recovery = StallRecoveryManager(
                valid_actions=["forward", "backward", "strafe_left", "strafe_right",
                               "turn_left", "turn_right", "turn_around", "run_forward",
                               "attack", "use", "jump", "wait"])
            self._ac_dedup = TriggerDeduplicator()
            for trig, cd, crit in [
                ("new_map", 0, True), ("low_hp_combat", 3, True),
                ("multi_enemy", 3, True), ("combat", 5, False),
                ("stuck", 0, True), ("new_area", 8, False),
                ("high_threat", 3, True), ("boss", 0, True),
            ]:
                self._ac_dedup.register_trigger(trig, cooldown_turns=cd, critical=crit)
        else:
            self._ac_trace = None

    def _log_event(self, event_dict):
        """Append a JSONL event to the log file."""
        try:
            with open(LOG_PATH, 'a') as f:
                f.write(json.dumps(event_dict) + '\n')
        except OSError:
            pass

    def log_game_end(self, hs):
        """Log game_end event. Called from hexen_agent.py."""
        report = {
            "event": "game_end",
            "ts": time.time(),
            "game": HexenAgent._game_number,
            "tic": hs.tic if hs else 0,
            "kills": hs.kill_count if hs else 0,
            "items": hs.item_count if hs else 0,
            "secrets": hs.secret_count if hs else 0,
            "health": hs.health if hs else 0,
            "dead": hs.dead if hs else True,
            "exploration_pct": hs.exploration_pct if hs else 0,
            "map_id": hs.map_id if hs else "?",
            "claude_calls": self.claude_calls,
            "avg_latency": round(self.avg_claude_latency, 2),
            "fallbacks": self.claude_fallbacks,
            "errors": self.claude_errors,
            "game_seconds": round((hs.tic if hs else 0) / TICS_PER_SECOND, 1),
        }
        self._log_event(report)

        # Agent-commons: generate detailed summary, autopsy, and coverage
        if HAS_AGENT_COMMONS and self._ac_trace is not None:
            try:
                game_stats = {
                    "tic": hs.tic if hs else 0,
                    "kills": hs.kill_count if hs else 0,
                    "items": hs.item_count if hs else 0,
                    "secrets": hs.secret_count if hs else 0,
                    "outcome": "death" if (hs.dead if hs else True) else "alive",
                    "cause": "killed" if (hs.dead if hs else True) else "survived",
                    "hp": hs.health if hs else 0,
                    "duration_s": round((hs.tic if hs else 0) / TICS_PER_SECOND, 1),
                    "exploration_pct": hs.exploration_pct if hs else 0,
                    "stalls_recovered": self._ac_recovery.total_recoveries if hasattr(self, '_ac_recovery') else 0,
                }

                # Post-run summary
                summary_gen = PostRunSummaryReport()
                summary_text = summary_gen.generate(
                    trace=self._ac_trace, coverage=self._ac_coverage,
                    actions=self._ac_actions, game_stats=game_stats)
                self._log_event({"event": "ac_summary", "text": summary_text})
                report["ac_summary"] = summary_text

                # Coverage report
                report["ac_coverage_pct"] = round(self._ac_coverage.coverage_pct(), 1)
                report["ac_covered"] = self._ac_coverage.covered()
                report["ac_uncovered"] = self._ac_coverage.uncovered()

                # Action distribution
                report["ac_action_dist"] = self._ac_actions.percentages()

                # Death autopsy if dead
                if hs and hs.dead:
                    autopsy_gen = DeathAutopsy()
                    autopsy_text = autopsy_gen.generate(
                        trace=self._ac_trace,
                        final_state={
                            "cause": "killed",
                            "hp": hs.health,
                            "blue_mana": hs.blue_mana,
                            "green_mana": hs.green_mana,
                            "armor": hs.armor,
                        })
                    self._log_event({"event": "ac_autopsy", "text": autopsy_text})
                    report["ac_autopsy"] = autopsy_text

                # Save coverage for cross-run analysis
                cov_path = os.path.expanduser(
                    f"~/.hexen_agent_traces/coverage_game_{HexenAgent._game_number}.json")
                self._ac_coverage.save(cov_path)
            except Exception as e:
                self._log_event({"event": "ac_error", "error": str(e)[:200]})

    def reset(self, map_id="MAP01"):
        """Reset for new episode."""
        self.bot.reset(map_id)
        self.memory = HubMemory()
        self.memory.enter_map(map_id)
        self._last_map = map_id
        self._last_grid_cell = None
        self.claude_calls = 0
        self.claude_total_latency = 0.0
        self.claude_fallbacks = 0
        self.claude_errors = 0
        self.last_claude_action = ""
        self.last_claude_reason = ""

        # Log: clear on first game of session, then game_start
        if not self._log_initialized:
            try:
                open(LOG_PATH, 'w').close()
            except OSError:
                pass
            self._log_initialized = True
        HexenAgent._game_number += 1
        self._last_snapshot_tic = 0
        self._log_event({
            "event": "game_start",
            "ts": time.time(),
            "game": HexenAgent._game_number,
            "map_id": map_id,
            "player_class": self.player_class,
            "mode": "AGENT" if self.use_claude else "BOT",
        })

        # Reset agent-commons for new game
        if HAS_AGENT_COMMONS and self._ac_trace is not None:
            log_dir = os.path.expanduser("~/.hexen_agent_traces")
            os.makedirs(log_dir, exist_ok=True)
            trace_path = os.path.join(log_dir, f"game_{HexenAgent._game_number}.jsonl")
            self._ac_trace = DecisionTrace(trace_path)
            self._ac_stall = ProgressStallDetector(threshold=300)
            self._ac_rep = ActionRepetitionDetector(window=30, repeat_threshold=8)
            self._ac_actions = ActionDistribution()
            self._ac_coverage = FeatureCoverageTracker()
            self._ac_coverage.register_features(HEXEN_FEATURES)
            self._ac_budget.new_game()

    def decide(self, hs):
        """Main decision function. Called every tic.

        Returns (action_vector, reason_string, was_claude_consulted).
        """
        if hs.dead:
            return action_nothing(), "dead", False

        # Update memory on map change
        if hs.map_id != self._last_map:
            self.memory.enter_map(hs.map_id, hs.tic)
            self.bot.reset(hs.map_id)
            self._last_map = hs.map_id

        # Update memory stats
        self.memory.update_map_stats(hs.map_id, hs.kill_count, hs.exploration_pct)

        # Periodic snapshot logging
        if hs.tic - self._last_snapshot_tic >= SNAPSHOT_INTERVAL:
            self._last_snapshot_tic = hs.tic
            self._log_event({
                "event": "snapshot",
                "ts": time.time(),
                "tic": hs.tic,
                "health": hs.health,
                "armor": hs.armor,
                "blue_mana": hs.blue_mana,
                "green_mana": hs.green_mana,
                "kills": hs.kill_count,
                "items": hs.item_count,
                "secrets": hs.secret_count,
                "exploration_pct": round(hs.exploration_pct, 1),
                "weapon": hs.weapon_name(),
                "enemies_visible": hs.num_enemies,
                "map_id": hs.map_id,
                "hub": hs.hub,
            })
            # Agent-commons: periodic state snapshots
            if HAS_AGENT_COMMONS and self._ac_trace is not None:
                if self._ac_snapshots.should_snapshot("periodic", hs.tic):
                    self._ac_snapshots.save_snapshot({
                        "tic": hs.tic, "health": hs.health, "armor": hs.armor,
                        "blue_mana": hs.blue_mana, "green_mana": hs.green_mana,
                        "kills": hs.kill_count, "items": hs.item_count,
                        "secrets": hs.secret_count,
                        "exploration_pct": round(hs.exploration_pct, 1),
                        "weapon": hs.weapon_name(), "map_id": hs.map_id,
                    }, "periodic", hs.tic)

        # Agent-commons: stall detection (progress = kills * 100 + items + secrets)
        ac_stalled = False
        ac_repeated = False
        if HAS_AGENT_COMMONS and self._ac_trace is not None:
            progress = hs.kill_count * 100 + hs.item_count + hs.secret_count
            ac_stalled = self._ac_stall.update(progress)

        # Check triggers
        trigger = self._should_consult(hs)
        if trigger and self.use_claude:
            self._trigger_reason = trigger

            # Agent-commons: check call budget before consulting Claude
            if HAS_AGENT_COMMONS and self._ac_trace is not None:
                if not self._ac_budget.spend():
                    self._log_event({"event": "budget_exhausted", "ts": time.time(), "tic": hs.tic})
                    bot_action, bot_reason = self.bot.decide(hs)
                    if HAS_AGENT_COMMONS and self._ac_trace is not None:
                        self._ac_actions.record(bot_reason.split(":")[0] if ":" in bot_reason else "BOT")
                    return bot_action, bot_reason, False

            state_text = serialize_for_claude(hs, self.memory.serialize_compact())
            # Agent-commons: append novelty hint if coverage is low
            if HAS_AGENT_COMMONS and self._ac_trace is not None:
                hint = self._ac_novelty.generate_exploration_hint(self._ac_coverage)
                if self._ac_coverage.coverage_pct() < 60:
                    state_text += f"\n{hint}"

            action, reason = self._consult_claude(hs, trigger, state_text=state_text)
            if action is not None:
                # Agent-commons: record action + coverage
                if HAS_AGENT_COMMONS and self._ac_trace is not None:
                    strategy = "COMBAT" if trigger in ("combat", "low_hp_combat", "multi_enemy") else "CLAUDE"
                    self._ac_actions.record(strategy)
                    ac_repeated = self._ac_rep.record(strategy)
                    self._track_coverage(hs, reason)
                return action, reason, True
            # Claude failed → fallback to bot
            self.claude_fallbacks += 1
            bot_action, bot_reason = self.bot.decide(hs)
            self._log_event({
                "event": "fallback",
                "ts": time.time(),
                "tic": hs.tic,
                "trigger": trigger,
                "bot_action": bot_reason,
            })
            return bot_action, bot_reason, False

        # Agent-commons: attempt stall recovery if stalled or repeating
        if HAS_AGENT_COMMONS and self._ac_trace is not None and (ac_stalled or ac_repeated):
            recovery_action = self._ac_recovery.attempt_recovery(
                state_text=serialize_for_claude(hs, self.memory.serialize_compact()),
                action_history=self._ac_rep.history,
                call_fn=None,  # Skip LLM reflection — use random valid action
            )
            if recovery_action:
                action_vec = self._fuzzy_match_action(recovery_action)
                if action_vec is not None:
                    self._log_event({"event": "ac_recovery", "ts": time.time(),
                                     "tic": hs.tic, "action": recovery_action})
                    return action_vec, f"[RECOVERY] {recovery_action}", False

        # No trigger or Claude failed: use bot
        action, reason = self.bot.decide(hs)
        # Agent-commons: record bot action
        if HAS_AGENT_COMMONS and self._ac_trace is not None:
            strategy = reason.split(":")[0] if ":" in reason else "BOT"
            self._ac_actions.record(strategy)
            self._ac_rep.record(strategy)
        return action, reason, False

    def _track_coverage(self, hs, action_or_reason=""):
        """Track feature coverage events from game state and action."""
        if not HAS_AGENT_COMMONS or self._ac_trace is None:
            return
        cov = self._ac_coverage
        a = action_or_reason.lower()
        # Action-based coverage
        if "attack" in a or "fire" in a or "shoot" in a:
            if hs.weapon == 0:
                cov.mark("used_fist_weapon")
            elif hs.weapon == 1:
                cov.mark("used_basic_weapon")
            elif hs.weapon == 2:
                cov.mark("used_advanced_weapon")
            elif hs.weapon == 3:
                cov.mark("used_ultimate_weapon")
        if "circle" in a or "strafe" in a:
            cov.mark("circle_strafed")
        if "retreat" in a or "kite" in a or "backup" in a:
            cov.mark("retreated")
        if "jump" in a:
            cov.mark("jumped")
        if "use" in a or "door" in a or "switch" in a:
            cov.mark("opened_door")
        if "switch" in a:
            cov.mark("pressed_switch")
        # State-based coverage
        if hs.kill_count > 0:
            cov.mark("killed_enemy")
        if hs.item_count > 0:
            cov.mark("found_item")
        if hs.secret_count > 0:
            cov.mark("found_secret")
        if hs.health < 30 and not hs.dead:
            cov.mark("survived_low_hp")
        if hs.exploration_pct >= 50:
            cov.mark("explored_50pct")
        if hs.exploration_pct >= 75:
            cov.mark("explored_75pct")
        if hs.blue_mana < getattr(hs, '_prev_blue_mana', hs.blue_mana):
            cov.mark("used_blue_mana")
        if hs.green_mana < getattr(hs, '_prev_green_mana', hs.green_mana):
            cov.mark("used_green_mana")
        if hs.map_id != self._last_map:
            cov.mark("changed_map")

    def _should_consult(self, hs):
        """Check if we should consult Claude this tic.

        Returns trigger name string, or None.
        Triggers have cooldowns to prevent over-consultation.
        """
        tic = hs.tic

        # Map changed (once per transition)
        if hs.map_id != self._last_map:
            if self._check_cooldown("new_map", tic, 0):
                return "new_map"

        # Low HP + enemies present (cooldown: 3 sec)
        if hs.health < 50 and hs.in_combat:
            if self._check_cooldown("low_hp_combat", tic, 3 * TICS_PER_SECOND):
                return "low_hp_combat"

        # 3+ enemies visible (cooldown: 3 sec)
        if hs.num_enemies >= 3:
            if self._check_cooldown("multi_enemy", tic, 3 * TICS_PER_SECOND):
                return "multi_enemy"

        # Combat: any enemies visible (cooldown: 5 sec)
        if hs.num_enemies >= 1 and hs.in_combat:
            if self._check_cooldown("combat", tic, 5 * TICS_PER_SECOND):
                return "combat"

        # Stuck (cooldown: 5 sec — faster response to stuck state)
        if hs.stuck:
            if self._check_cooldown("stuck", tic, 5 * TICS_PER_SECOND):
                return "stuck"

        # New grid cell — consult for tactical awareness
        cell = hs.grid_cell
        if cell != self._last_grid_cell:
            self._last_grid_cell = cell
            if self._check_cooldown("new_area", tic, 8 * TICS_PER_SECOND):
                return "new_area"

        return None

    def _check_cooldown(self, trigger_name, current_tic, cooldown_tics):
        """Return True and reset cooldown if enough time has passed."""
        last = self._cooldowns.get(trigger_name, 0)
        if current_tic - last >= cooldown_tics:
            self._cooldowns[trigger_name] = current_tic
            return True
        return False

    def _consult_claude(self, hs, trigger, state_text=None):
        """Call Claude via `claude -p` and parse response.

        Returns (action_vector, reason_string) or (None, None) on failure.
        """
        if state_text is None:
            state_text = serialize_for_claude(hs, self.memory.serialize_compact())
        prompt = f"TRIGGER: {trigger}\n{state_text}\nAction?"

        # Signal thinking to panel
        if self._panel:
            self._panel.set_thinking(True)

        # Try twice: 30s then 20s
        for attempt, timeout in enumerate([30, 20]):
            try:
                start = time.time()
                result = subprocess.run(
                    [CLAUDE_BIN, "-p", "-",
                     "--output-format", "json",
                     "--model", "haiku",
                     "--max-turns", "1",
                     "--setting-sources", ""],
                    input=f"System: {SYSTEM_PROMPT}\n\n{prompt}",
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env=_clean_env(),
                )
                elapsed = time.time() - start
                self.claude_calls += 1
                self.claude_total_latency += elapsed
                self.last_claude_latency = elapsed

                if result.returncode != 0:
                    self.claude_errors += 1
                    self._log_event({
                        "event": "claude_error",
                        "ts": time.time(),
                        "tic": hs.tic,
                        "trigger": trigger,
                        "error": f"returncode={result.returncode}",
                        "attempt": attempt + 1,
                    })
                    continue

                # Use agent-commons validator if available, else legacy parser
                if HAS_AGENT_COMMONS and self._ac_trace is not None:
                    from agent_commons.reliability import ACTION_SCHEMA
                    val_parsed, val_errors = self._ac_validator.validate(result.stdout, ACTION_SCHEMA)
                    if val_parsed and not val_errors:
                        action_name = val_parsed.get("action", "").strip().lower()
                        reason = val_parsed.get("reason", "no reason")
                        action = self._fuzzy_match_action(action_name)
                    elif val_parsed and val_errors:
                        # Partial parse — try legacy as fallback
                        action, reason = self._parse_response(result.stdout)
                    else:
                        action, reason = self._parse_response(result.stdout)
                else:
                    action, reason = self._parse_response(result.stdout)

                if action is not None:
                    self.last_claude_action = reason
                    self.last_claude_reason = reason
                    # Agent-commons: log decision trace
                    if HAS_AGENT_COMMONS and self._ac_trace is not None:
                        self._ac_trace.record({
                            "tic": hs.tic, "trigger": trigger,
                            "action": reason[:60], "latency": round(elapsed, 2),
                        })
                    self._log_event({
                        "event": "claude_call",
                        "ts": time.time(),
                        "tic": hs.tic,
                        "trigger": trigger,
                        "action": reason[:60],
                        "reason": reason,
                        "latency": round(elapsed, 2),
                        "attempt": attempt + 1,
                    })
                    if self._panel:
                        self._panel.set_thinking(False)
                    return action, f"[CLAUDE/{trigger}] {reason}"

            except subprocess.TimeoutExpired:
                self.claude_errors += 1
                self._log_event({
                    "event": "claude_error",
                    "ts": time.time(),
                    "tic": hs.tic,
                    "trigger": trigger,
                    "error": f"timeout={timeout}s",
                    "attempt": attempt + 1,
                })
                continue
            except Exception as e:
                self.claude_errors += 1
                self._log_event({
                    "event": "claude_error",
                    "ts": time.time(),
                    "tic": hs.tic,
                    "trigger": trigger,
                    "error": str(e)[:80],
                    "attempt": attempt + 1,
                })
                continue

        if self._panel:
            self._panel.set_thinking(False)
        return None, None

    def _parse_response(self, raw_output):
        """Parse Claude's JSON response into an action vector.

        Handles: raw JSON, JSON in markdown fences, nested result objects.
        Returns (action_vector, reason_string) or (None, None).
        """
        text = raw_output.strip()
        if not text:
            return None, None

        # Try to extract JSON from the output
        json_str = None

        # Handle claude -p --output-format json envelope
        try:
            envelope = json.loads(text)
            if isinstance(envelope, dict):
                # Look for result or content
                if "result" in envelope:
                    text = envelope["result"]
                elif "content" in envelope:
                    # Content might be a list of blocks
                    content = envelope["content"]
                    if isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                text = block["text"]
                                break
                    elif isinstance(content, str):
                        text = content
        except (json.JSONDecodeError, TypeError):
            pass

        # Strip markdown fences
        if "```" in text:
            lines = text.split("\n")
            inside = False
            json_lines = []
            for line in lines:
                if line.strip().startswith("```"):
                    inside = not inside
                    continue
                if inside:
                    json_lines.append(line)
            if json_lines:
                text = "\n".join(json_lines)

        # Parse the action JSON
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            # Try to find JSON in text
            for i, ch in enumerate(text):
                if ch == '{':
                    try:
                        data = json.loads(text[i:])
                        break
                    except json.JSONDecodeError:
                        continue
            else:
                return None, None

        if not isinstance(data, dict):
            return None, None

        action_name = data.get("action", "").strip().lower()
        reason = data.get("reason", "no reason")

        if not action_name:
            return None, None

        # Map action name to vector
        action_vec = self._fuzzy_match_action(action_name)
        if action_vec is not None:
            return action_vec, reason

        return None, None

    def _fuzzy_match_action(self, action_name):
        """Match action name to vector, with fuzzy matching.

        Handles variations like "move forward" → "forward",
        "strafe left" → "strafe_left", etc.
        """
        # Normalize
        name = action_name.replace(" ", "_").replace("-", "_").lower()

        # Direct match
        if name in ACTION_MAP:
            builder = ACTION_MAP[name]
            return builder()

        # Fuzzy: check if any key is a substring of the input or vice versa
        for key, builder in ACTION_MAP.items():
            if key in name or name in key:
                return builder()

        # Last resort: check individual words
        words = name.split("_")
        for word in words:
            if word in ACTION_MAP:
                return ACTION_MAP[word]()

        return None

    @property
    def avg_claude_latency(self):
        if self.claude_calls == 0:
            return 0.0
        return self.claude_total_latency / self.claude_calls

    def get_telemetry(self, hs):
        """Return combined bot + agent telemetry dict."""
        bot_tel = self.bot.get_telemetry(hs)
        bot_tel.update({
            "mode": "AGENT" if self.use_claude else "BOT",
            "claude_calls": self.claude_calls,
            "claude_avg_latency": f"{self.avg_claude_latency:.1f}s",
            "claude_fallbacks": self.claude_fallbacks,
            "claude_errors": self.claude_errors,
            "last_claude": self.last_claude_reason or "(none)",
            "last_claude_latency": f"{self.last_claude_latency:.1f}s",
            "trigger": self._trigger_reason,
            "hub_memory": self.memory.serialize_compact(),
        })
        # Agent-commons: append coverage and action distribution
        if HAS_AGENT_COMMONS and self._ac_trace is not None:
            bot_tel["ac_coverage_pct"] = f"{self._ac_coverage.coverage_pct():.0f}%"
            bot_tel["ac_action_dist"] = self._ac_actions.percentages()
            bot_tel["ac_budget_remaining"] = self._ac_budget.remaining()
        return bot_tel


def _clean_env():
    """Return os.environ without CLAUDECODE to avoid nested-session errors."""
    env = os.environ.copy()
    env.pop("CLAUDECODE", None)
    env.pop("CLAUDE_CODE_ENTRYPOINT", None)
    return env
