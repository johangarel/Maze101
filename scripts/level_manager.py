import random
from math import isfinite
from .entities import Player, Key, Door, Enemy, Shadow, Heal, Gift
from .maze import Maze
from .utils import load_map, generate_custom_maze, load_level_meta, load_levels_config
from .settings import (
    NB_LEVELS, TILE_SIZE, VISION_RADIUS, ENEMY_SPEED_PATROL, ENEMY_SPEED_CHASE, ENEMY_DETECTION_RADIUS
)


class LevelManager:

    def __init__(self, player, level_configs: dict = None):
        self._player : Player = player
        # Load configs from central file
        self.level_configs = level_configs if level_configs else load_levels_config()
        
        # Data per level (0-based indexed lists, level N → index N-1)
        self.wall_list         = [[] for _ in range(NB_LEVELS)]
        self.special_objs_list = [[] for _ in range(NB_LEVELS)]
        self.level_map_list    = [None for _ in range(NB_LEVELS)]
        self.enemy_list        = [[] for _ in range(NB_LEVELS)]
        self._generated_layouts = {}

        self.vision_radius = VISION_RADIUS
        self.shadow = None  # Shadow entity
        self.shadow_enabled = False  # Whether shadow is enabled for current level
        self.wind = None

        # Doors unlocked
        self.opened_doors: dict = {}
        # Heal pickups
        self.collected_heals: dict = {}

    # ------------------------------------------------------------------
    # Current access
    # ------------------------------------------------------------------

    def walls(self, maze_id: int) -> list:
        return self.wall_list[maze_id - 1]

    def special_objs(self, maze_id: int) -> list:
        return self.special_objs_list[maze_id - 1]

    def has_fow(self, maze_id: int, map_index: int = None) -> bool:
        cfg = self.level_configs.get(maze_id)
        if not cfg:
            return False

        submap_fow = cfg.get("fow", {})
        if isinstance(submap_fow, dict):
            if str(map_index) in submap_fow:
                return bool(submap_fow[str(map_index)])

        if not submap_fow:
            meta_filename = f"level{maze_id}_meta.json"
            meta_data = load_level_meta(meta_filename)
            submap_fow = meta_data.get("fow", {})
            if isinstance(submap_fow, dict) and str(map_index) in submap_fow:
                return bool(submap_fow[str(map_index)])

        return submap_fow
    
    def get_shadow_count(self, maze_id: int, map_index: int = 0) -> int:
        """Return the number of shadows enabled for a given sub-map."""
        meta_filename = f"level{maze_id}_meta.json"
        meta_data = load_level_meta(meta_filename)
        shadow_value = meta_data.get("shadow", 0)

        if isinstance(shadow_value, bool):
            return 1 if shadow_value else 0

        if isinstance(shadow_value, (list, tuple)):
            if 0 <= map_index < len(shadow_value):
                sub_value = shadow_value[map_index]
                if isinstance(sub_value, bool):
                    return 1 if sub_value else 0
                try:
                    return int(sub_value)
                except (TypeError, ValueError):
                    return 0
            return 0

        try:
            return int(shadow_value)
        except (TypeError, ValueError):
            return 0

    def has_shadow(self, maze_id: int, map_index: int = 0) -> bool:
        return self.get_shadow_count(maze_id, map_index) > 0

    def enemies(self, maze_id):
        return self.enemy_list[maze_id - 1]

    # ------------------------------------------------------------------
    # Door memory
    # ------------------------------------------------------------------

    def record_door_opened(self, maze_id: int, map_index: int, door_id: str) -> None:
        level_doors = self.opened_doors.setdefault(maze_id, {})
        level_doors.setdefault(map_index, set()).add(door_id)

    def reset_opened_doors(self, maze_id: int) -> None:
        self.opened_doors.pop(maze_id, None)

    def _restore_opened_doors(self, maze_id: int, map_index: int) -> None:
        remembered = self.opened_doors.get(maze_id, {}).get(map_index)
        if not remembered:
            return
        for obj in self.special_objs_list[maze_id - 1]:
            if isinstance(obj, Door) and obj.id in remembered:
                obj.open()

    # ------------------------------------------------------------------
    # Heal memory
    # ------------------------------------------------------------------

    def record_heal_collected(self, maze_id: int, map_index: int, x, y) -> None:
        level_heals = self.collected_heals.setdefault(maze_id, {})
        level_heals.setdefault(map_index, set()).add((x, y))

    def reset_collected_heals(self, maze_id: int) -> None:
        self.collected_heals.pop(maze_id, None)

    def _restore_collected_heals(self, maze_id: int, map_index: int) -> None:
        remembered = self.collected_heals.get(maze_id, {}).get(map_index)
        if not remembered:
            return
        self.special_objs_list[maze_id - 1] = [
            obj for obj in self.special_objs_list[maze_id - 1]
            if not (isinstance(obj, Heal) and (obj.x, obj.y) in remembered)
        ]

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load_sub_map(self, maze_id: int, map_index: int, game, first_map: bool) -> None:
        """Load a sub-map and update internal lists."""
        config = self.level_configs[maze_id]
        if first_map and maze_id == 8 and map_index == 0:
            self._generated_layouts.pop((maze_id, 3), None)
        layout, spawn_override, gift_positions = self._build_layout(
            maze_id, map_index
        )
        
        # Load submap routes from meta JSON
        meta_filename = f"level{maze_id}_meta.json"
        meta_data = load_level_meta(meta_filename)
        submap_routes = meta_data.get("submap_routes", {})
        self.wind = self._get_submap_wind(meta_data, map_index)

        current_maze = Maze(layout, config["tps"], self._player, game, map_index=map_index, submap_routes=submap_routes)
        self._add_gifts(current_maze, gift_positions, game)
        
        # Load enemies only for this specific submap
        submap_enemies = self._load_submap_enemies(maze_id, map_index, current_maze.enemy_spawns, game)
        self.enemy_list[maze_id - 1] = submap_enemies
        
        spawn = spawn_override or current_maze.spawn_point

        self.level_map_list[maze_id - 1]    = layout
        self.wall_list[maze_id - 1]         = current_maze.walls
        self.special_objs_list[maze_id - 1] = current_maze.special_objs
        self.vision_radius = VISION_RADIUS
        self._restore_opened_doors(maze_id, map_index)

        # Remove keys the player already picked up (persisted via player.keys).
        self.special_objs_list[maze_id - 1] = [
            obj for obj in self.special_objs_list[maze_id - 1]
            if not (isinstance(obj, Key) and obj.door_id in self._player.keys)
        ]
        # Remove Heal pickups already consumed in this sub-map this run.
        self._restore_collected_heals(maze_id, map_index)

        if first_map :
            self._player.move_spawn(spawn[0], spawn[1])
            self._player.respawn()
        return layout  # returned so Game can recalculate dimensions

    def load_level(self, maze_id: int, game) -> None:
        """Load the complete level (sub-map 0) and mark the level as loaded."""
        if maze_id == 8:
            self._generated_layouts.pop((maze_id, 3), None)
        config = self.level_configs[maze_id]
        layout, spawn_override, gift_positions = self._build_layout(maze_id, 0)
        
        # Load submap routes from meta JSON
        meta_filename = f"level{maze_id}_meta.json"
        meta_data = load_level_meta(meta_filename)
        submap_routes = meta_data.get("submap_routes", {})
        self.wind = self._get_submap_wind(meta_data, 0)

        current_maze = Maze(layout, config["tps"], self._player, game, map_index=0, submap_routes=submap_routes)
        self._add_gifts(current_maze, gift_positions, game)
        
        # Load enemies only for this specific submap (submap 0)
        submap_enemies = self._load_submap_enemies(maze_id, 0, current_maze.enemy_spawns, game)
        self.enemy_list[maze_id - 1] = submap_enemies
        
        spawn = spawn_override or current_maze.spawn_point

        self.level_map_list[maze_id - 1]    = layout
        self.wall_list[maze_id - 1]         = current_maze.walls
        self.special_objs_list[maze_id - 1] = current_maze.special_objs
        config["loaded"] = True
        self._restore_opened_doors(maze_id, 0)
        self._restore_collected_heals(maze_id, 0)

        self._player.move_spawn(spawn[0], spawn[1])
        self._player.respawn()
        self.vision_radius = VISION_RADIUS

        return layout

    # ------------------------------------------------------------------
    # Reset
    # ------------------------------------------------------------------

    def reset_objects(self, maze_id: int) -> None:
        """Reset keys and doors of the level (player death)."""
        for obj in self.special_objs_list[maze_id - 1]:
            if isinstance(obj, (Key, Door)):
                obj.reset()

    def reset_vision(self) -> None:
        self.vision_radius = VISION_RADIUS

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _build_layout(self, maze_id: int, map_index: int) -> tuple:
        """Generates or reads the grid according to the level."""
        # Level 3: procedural generation
        if maze_id == 3:
            layout, spawn_override = self._generate_level3(map_index)
        elif maze_id == 8 and map_index == 3:
            key = (maze_id, map_index)
            if key not in self._generated_layouts:
                self._generated_layouts[key] = self._generate_level8_4()
            layout, spawn_override = self._generated_layouts[key]
        else:
            config = self.level_configs[maze_id]
            layout = load_map(config["file"][map_index])
            spawn_override = None

        gift_positions = []
        if maze_id == 26 and map_index == 0:
            layout, gift_positions = self._randomize_level_26(layout)

        return layout, spawn_override, gift_positions

    @staticmethod
    def _randomize_level_26(layout: list) -> tuple:
        tiles = [list(row) for row in layout]
        gift_candidates = [
            (col, row)
            for row, line in enumerate(tiles)
            for col, tile in enumerate(line)
            if tile == " "
        ]
        snow_candidates = [
            (col, row)
            for row, line in enumerate(tiles)
            for col, tile in enumerate(line)
            if tile in (" ", "W")
        ]
        if len(gift_candidates) < 25 or len(snow_candidates) < 50:
            raise ValueError("Level 26 does not have enough eligible tiles")

        gift_positions = random.sample(gift_candidates, 25)
        for col, row in random.sample(snow_candidates, 50):
            tiles[row][col] = "N" if tiles[row][col] == "W" else "n"

        return ["".join(row) for row in tiles], gift_positions

    @staticmethod
    def _add_gifts(maze: Maze, positions: list, game) -> None:
        maze.special_objs.extend(
            Gift(col * game.tile_size, row * game.tile_size, game.assets["gift"])
            for col, row in positions
        )

    def _generate_level8_4(self) -> tuple:
        layout = generate_custom_maze(31, 21, ("@", 0, 19), ("!", 30, 1))
        layout = [
            "".join("%" if tile == " " else tile for tile in row)
            for row in layout
        ]
        open_tiles = [
            (col, row)
            for row, line in enumerate(layout)
            for col, tile in enumerate(line)
            if tile == "%"
        ]
        for col, row in random.sample(open_tiles, 10):
            line = list(layout[row])
            line[col] = ";"
            layout[row] = "".join(line)

        spawn_offset = (TILE_SIZE - self._player.width) / 2
        spawn_override = (spawn_offset, 19 * TILE_SIZE + spawn_offset)
        return layout, spawn_override

    def _generate_level3(self, map_index: int) -> list:
        spawn_offset = (TILE_SIZE - self._player.width) / 2
        spawn_override = (spawn_offset, TILE_SIZE + spawn_offset)

        if map_index == 0:
            layout = generate_custom_maze(31, 21, ("P", 0, 1), ("S", 30, 19))

        elif map_index == 1:
            layout = generate_custom_maze(31, 21, (" ", 0, 1), ("S", 30, 1))
            # Add a second 'S' exit at the bottom-right corner
            row_list       = list(layout[19])
            row_list[30]   = "S"
            layout[19]     = "".join(row_list)

        else:  # map_index == 2
            layout = generate_custom_maze(31, 21, (" ", 0, 1), ("!", 30, 19))

        return layout, spawn_override

    def _load_submap_enemies(self, maze_id: int, map_index: int, spawns, game):
        """Load enemies for a specific submap."""
        enemies = []
        
        # Load enemy data from meta JSON file
        meta_filename = f"level{maze_id}_meta.json"
        meta_data = load_level_meta(meta_filename)
        meta_enemies_all = meta_data.get("enemies", [])
        
        # Get enemies for this specific submap
        # meta_enemies_all is now a list of lists: [[enemies_for_map_0], [enemies_for_map_1], ...]
        meta_enemies = []
        if map_index < len(meta_enemies_all):
            meta_enemies = meta_enemies_all[map_index]
        
        # Build enemies from spawns combined with patrol data from meta
        for i, (sx, sy) in enumerate(spawns):
            # Get patrol data from JSON if available
            patrol_path = [(sx, sy)]  # Default: stay at spawn
            
            if i < len(meta_enemies):
                enemy_config = meta_enemies[i]
                if "patrol" in enemy_config:
                    # Convert grid coordinates to pixels
                    patrol_grid = enemy_config["patrol"]
                    patrol_path = [
                        (waypoint[0] * TILE_SIZE, waypoint[1] * TILE_SIZE)
                        for waypoint in patrol_grid
                    ]
            
            enemies.append(Enemy(
                sx, sy, patrol_path,
                ENEMY_SPEED_PATROL, ENEMY_SPEED_CHASE, ENEMY_DETECTION_RADIUS,
                game.assets["enemy"], map_index
            ))
        
        return enemies

    @staticmethod
    def _get_submap_wind(meta_data: dict, map_index: int):
        wind_by_submap = meta_data.get("wind", {})
        if not isinstance(wind_by_submap, dict):
            raise ValueError("'wind' must be an object keyed by sub-map index")

        wind = wind_by_submap.get(str(map_index))
        if wind is None or wind is False:
            return None
        if not isinstance(wind, dict):
            raise ValueError("Each 'wind' sub-map entry must be an object or false")
        if wind.get("enabled", True) is False:
            return None

        direction = wind.get("direction")
        speed = wind.get("speed")
        if direction not in ("left", "right", "up", "down"):
            raise ValueError("Enabled wind requires direction: left, right, up, or down")
        if (
            isinstance(speed, bool)
            or not isinstance(speed, (int, float))
            or not isfinite(speed)
            or speed < 0
        ):
            raise ValueError("Enabled wind requires a non-negative numeric speed")
        return {"direction": direction, "speed": float(speed)}

