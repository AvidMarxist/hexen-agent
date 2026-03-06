"""HubMemory: cross-map state persistence for Hexen hub system.

Hexen's hub system means the agent revisits maps. This tracks:
- Which maps have been visited
- Keys collected
- Switches activated (approximate, by position)
- Locked doors encountered (for backtracking when keys found)
- Kill counts per map
- Exploration % per map
"""

from dataclasses import dataclass, field
from typing import Dict, Set, Tuple


@dataclass
class MapMemory:
    """State for a single map."""
    visited: bool = False
    visit_count: int = 0
    kills: int = 0
    exploration_pct: float = 0.0
    switches_used: Set[Tuple[int, int]] = field(default_factory=set)  # (grid_x, grid_y)
    locked_doors: Set[Tuple[int, int]] = field(default_factory=set)
    notes: str = ""  # Claude can write freeform notes


class HubMemory:
    """Cross-map persistent memory for hub navigation."""

    def __init__(self):
        self.maps: Dict[str, MapMemory] = {}
        self.keys_collected: Set[str] = set()
        self.current_map: str = "MAP01"
        self.map_transitions: list = []  # [(from_map, to_map, tic)]
        self.total_kills: int = 0
        self.total_tics: int = 0

    def enter_map(self, map_id, tic=0):
        """Record entering a map."""
        if map_id not in self.maps:
            self.maps[map_id] = MapMemory()

        mm = self.maps[map_id]
        mm.visited = True
        mm.visit_count += 1

        if self.current_map != map_id:
            self.map_transitions.append((self.current_map, map_id, tic))
        self.current_map = map_id

    def update_map_stats(self, map_id, kills=0, exploration_pct=0.0):
        """Update running stats for a map."""
        if map_id not in self.maps:
            self.maps[map_id] = MapMemory()
        mm = self.maps[map_id]
        mm.kills = max(mm.kills, kills)
        mm.exploration_pct = max(mm.exploration_pct, exploration_pct)

    def record_switch(self, map_id, grid_x, grid_y):
        """Record activating a switch at approximate grid position."""
        if map_id not in self.maps:
            self.maps[map_id] = MapMemory()
        self.maps[map_id].switches_used.add((grid_x, grid_y))

    def record_locked_door(self, map_id, grid_x, grid_y):
        """Record a locked door location for later backtracking."""
        if map_id not in self.maps:
            self.maps[map_id] = MapMemory()
        self.maps[map_id].locked_doors.add((grid_x, grid_y))

    def collect_key(self, key_name):
        """Record collecting a key."""
        self.keys_collected.add(key_name)

    def set_note(self, map_id, note):
        """Claude can write freeform notes about a map."""
        if map_id not in self.maps:
            self.maps[map_id] = MapMemory()
        self.maps[map_id].notes = note

    def serialize_compact(self):
        """Compact serialization for Claude context (~100-200 chars).

        Focus on actionable information:
        - Maps visited and their status
        - Keys held
        - Known locked doors
        """
        parts = []

        # Keys
        if self.keys_collected:
            parts.append(f"Keys:[{','.join(sorted(self.keys_collected))}]")

        # Map summary: only visited maps
        map_strs = []
        for mid, mm in sorted(self.maps.items()):
            if not mm.visited:
                continue
            status = f"{mid}({mm.exploration_pct:.0f}%"
            if mm.kills > 0:
                status += f",{mm.kills}k"
            if mm.locked_doors:
                status += f",{len(mm.locked_doors)}locked"
            status += ")"
            map_strs.append(status)

        if map_strs:
            parts.append(f"Maps:[{' '.join(map_strs)}]")

        # Recent transitions
        if len(self.map_transitions) > 0:
            last = self.map_transitions[-1]
            parts.append(f"From:{last[0]}")

        return " ".join(parts) if parts else "no memory"

    def get_summary(self):
        """Detailed summary for terminal output."""
        lines = []
        lines.append(f"Hub Memory: {len(self.maps)} maps visited, {len(self.keys_collected)} keys")
        for mid, mm in sorted(self.maps.items()):
            if mm.visited:
                lines.append(
                    f"  {mid}: visits={mm.visit_count}, kills={mm.kills}, "
                    f"explore={mm.exploration_pct:.0f}%, "
                    f"switches={len(mm.switches_used)}, locks={len(mm.locked_doors)}"
                )
        if self.keys_collected:
            lines.append(f"  Keys: {', '.join(sorted(self.keys_collected))}")
        return "\n".join(lines)
