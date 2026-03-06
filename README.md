# Hexen AI Agent

AI agent that plays Hexen (1995) via ViZDoom. Uses the same hybrid architecture as [Depths of Dread](~/Scripts/dungeon.py) — a rule-based bot handles ~90% of tics, Claude Haiku provides tactical decisions for the remaining ~10%.

## Architecture

```
ViZDoom (HEXEN.WAD, sync mode)
    ↓ state every tic (35/sec)
HexenState.from_vizdoom() → structured dataclass
    ↓
HexenAgent._should_consult() → trigger check
    ├─ No trigger → HexenRuleBot.decide() [instant, ~90% of tics]
    └─ Triggered → serialize_for_claude() → claude -p --model haiku → parse → action
                   fallback to bot on failure
```

## Files

| File | Lines | Purpose |
|------|-------|---------|
| `hexen_constants.py` | 589 | Hexen game data: enemies, weapons, artifacts, hubs, button mapping, action builders |
| `hexen_state.py` | 437 | `HexenState` dataclass, ViZDoom extraction, depth buffer analysis, Claude serialization |
| `hexen_nav.py` | 238 | `Navigator`: depth-buffer reactive navigation, wall-following, stuck detection, exploration tracking |
| `hexen_bot.py` | 392 | `HexenRuleBot`: 4-layer priority decision tree (survival → combat → interaction → exploration) |
| `hexen_brain.py` | 358 | `HexenAgent`: hybrid controller, trigger conditions, Claude integration, fuzzy action parsing |
| `hexen_memory.py` | 132 | `HubMemory`: cross-map state persistence (visited maps, keys, switches, locked doors) |
| `hexen_agent.py` | 378 | CLI entry point, ViZDoom game creation, visual + batch game loops |
| `tests/test_hexen.py` | ~350 | Unit tests (no ViZDoom dependency required) |

## Setup

### Prerequisites
- Python 3.9+
- ViZDoom 1.3.0: `pip install vizdoom`
- HEXEN.WAD (from GOG or original CD)
- Claude CLI (for `--agent` mode): `/Users/will/.local/bin/claude`

### WAD Installation
HEXEN.WAD must be the **sole IWAD** in the ViZDoom package directory:

```bash
# Find ViZDoom directory
VZD_DIR=$(python3 -c 'import vizdoom,os;print(os.path.dirname(vizdoom.__file__))')

# Back up freedoom WADs
cd "$VZD_DIR"
for f in freedoom*.wad; do mv "$f" "${f}.bak"; done

# Copy Hexen WAD
cp "/path/to/HEXEN.WAD" "$VZD_DIR/hexen.wad"
```

## Usage

```bash
# Bot mode (visual, ViZDoom window)
python3 hexen_agent.py

# Claude hybrid mode (visual)
python3 hexen_agent.py --agent

# Bot batch (headless, 5 games)
python3 hexen_agent.py --bot --games 5

# Agent batch
python3 hexen_agent.py --agent --games 3

# Options
python3 hexen_agent.py --class mage        # Play as Mage (Fighter/Cleric/Mage)
python3 hexen_agent.py --map MAP06         # Start on Hub 2
python3 hexen_agent.py --skill 5           # Nightmare difficulty
python3 hexen_agent.py --speed 2.0         # 2x visual speed
python3 hexen_agent.py --max-tics 10500    # 5 minutes per game (batch)
```

## Bot Architecture

### 4-Layer Priority Decision Tree

1. **SURVIVAL** (Layer 1): HP < 15% + taking damage → flee (turn away + run)
2. **COMBAT** (Layer 2): Weapon selection, enemy tracking, circle-strafing, combat timeout/flee
3. **INTERACTION** (Layer 3): Item pickup with blacklisting, USE on walls for doors/switches
4. **EXPLORATION** (Layer 4): Depth-buffer wall-following, stuck detection + escape sequences

### Combat System
- **Weapon selection**: Highest-damage affordable weapon for distance (melee < 300, ranged > 300)
- **Enemy tracking**: 2x turn speed, 0.8° proportional tracking
- **Circle strafing**: Attack + strafe simultaneously (not pure dodge)
- **Combat timeout**: 5s stale combat → 180° turn + 3s forced flee
- **Enemy-type awareness**: Adjusts strafe behavior for melee vs ranged enemies

### Navigation
- **Depth buffer**: uint8 (0-127). Wall < 25, open > 35, far > 60
- **Wall-following**: Turns toward deeper side. Handles narrow corridors, dead ends
- **Stuck detection**: < 15 map units movement over 3 seconds
- **Escape**: USE → turn → run → jump → turn → run → 180° → run (32 tics total)

## Claude Integration (Agent Mode)

### Trigger Conditions

| Trigger | Condition | Cooldown |
|---------|-----------|----------|
| `new_map` | Map changed | Once per transition |
| `low_hp_combat` | HP < 25% + enemies | 3 sec |
| `multi_enemy` | 3+ enemies visible | 3 sec |
| `stuck` | No movement 3+ sec | 10 sec |
| `new_area` | Unvisited grid cell (< 30% explored) | 5 sec |

### Response Format
Claude returns: `{"action": "circle_strafe_left", "reason": "dodging Afrit fireballs"}`

Fuzzy action matching handles variations (e.g., "move forward" → "forward", "strafe left" → "strafe_left").

## Current Performance

**5-game average (MAP01, 300s, Fighter, Normal difficulty):**

| Metric | Average | Best |
|--------|---------|------|
| Kills | 3.6 | 6 |
| Exploration | 11% | 15% |
| Deaths | 0/5 | — |
| Health | 100 | 100 |

MAP01 ceiling is ~15% exploration with starter equipment (Spiked Gauntlets only). Further progress requires keys/doors.

## Key Technical Discoveries

1. **Depth buffer is uint8 (0-127)**, not map units. All thresholds must be calibrated to this range.
2. **`objects_info` returns ALL objects on the map**, not just visible ones. Must use labels buffer for true line-of-sight.
3. **Hexen Fighter starts with only Spiked Gauntlets (slot 1) and 0 mana.** Timon's Axe must be found on the map.
4. **`attack_ready` has significant cooldown** — weapons have wind-up animations. Must keep attacking during cooldown, not idle.
5. **ViZDoom can segfault** when running many sequential games across maps. Test maps individually.
