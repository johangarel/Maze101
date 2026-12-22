import os
import random
import pygame
from pygame.locals import *

from .entities import (Player, Door, Key, Trap, Winpad, Portal, ButtonUI, 
                       Light, Torch, SubMapPortal, Checkpoint, TextUI, Shadow, Heal, Speed,
                       DynamicWall, Shield, Gift)
from .utils import invert_color
from .settings import (
    WIDTH, HEIGHT, NB_LEVELS, TILE_SIZE, FPS,
    PLAYER_SPEED, PLAYER_WIDTH, PLAYER_DEFAULT_POS, 
    FADE_SPEED,
    TORCH_EFFECT, TORCH_TIME,
    GAME_NAME, GAME_VERSION, START_TEXT, 
    PLAY_TEXT, RECORD_TEXT1, RECORD_TEXT2,
    VICTORY_TEXT, LOADING_TEXT, TUTORIAL_FR_TEXT, TUTORIAL_EN_TEXT,
    KEY_COLORS, DEFAULT_KEY_COLOR, SETTINGS_TITLE, FPS_PRESETS,
    HEIGHT_SETTINGS, SAVE_TEXT, RESET_TEXT,
    DEFAULT_MUSIC_VOL, DEFAULT_SFX_VOL, HEAL_EFFECT, PLAYER_HEALTH,
    SPEED_TIME, SPEED_EFFECT, SHIELD_TIME, SHADOW_DELAY,
    SNOW_SPEED_MULTIPLIER, GIFT_FREEZE_TIME
)
from .assets_manager import AssetsManager
from .audio_manager import AudioManager
from .level_manager import LevelManager
from .progress_manager import ProgressManager
from .game_state import GameState


class Game:
    """
    Main coordinator.

    Responsibilities here:
      - Main loop (run)
      - Window construction and UI widgets
      - Event dispatch to managers
      - Final rendering (relies on data exposed by managers)
    """

    def __init__(self):
        # --- Pygame ---
        pygame.init()

        # --- Dimensions ---
        self.width = WIDTH
        self.height = HEIGHT
        self.default_window_size = (WIDTH, HEIGHT)
        self.tile_size = TILE_SIZE
        self.screen = pygame.display.set_mode((self.width, self.height))
        pygame.display.set_caption(GAME_NAME)
        self.center_x = self.screen.get_rect().centerx
        self.center_y = self.screen.get_rect().centery

        # --- Loading screen ---
        self.loading_text = TextUI(self.center_x, self.center_y, pygame.font.Font(None,144), LOADING_TEXT, (255, 255, 255))
        self.screen.blit(self.loading_text.txt, self.loading_text.pos)
        pygame.display.flip()

        # --- Assets ---
        self.assets = AssetsManager()._assets
        self.debug_overlay_font = pygame.font.Font(None, 24)
        pygame.display.set_icon(self.assets["logo"])
        self._fog_surface = None
        self._fog_masks = {}

        # --- Managers ---
        self.progress  = ProgressManager(NB_LEVELS)
        self.audio     = AudioManager(self.assets, {"music": self.progress.music_on, "music_vol": self.progress.music_vol, "sfx_vol": self.progress.sfx_vol})
        self.levels    = LevelManager(
            player=Player(PLAYER_DEFAULT_POS, PLAYER_SPEED, PLAYER_WIDTH, self.assets["player"])
        )
        self.player: Player = self.levels._player   # convenient shortcut
        
        # --- Shadow system ---
        self.shadows = []
        self.levels.shadows = self.shadows
        self.shadow_start_time = 0.0
        self.player_has_moved = False

        # --- Game state ---
        self.state      = GameState.MAIN_MENU
        self.maze       = 0      # active level (1-based, 0 = menu)
        self.level_menu = 0
        self.current_map_index = 0  # indice de la sous-carte active
        self.checkpoint = None
        self.level_start_spawn = None
        self.active     = True
        self.binding_action = None

        # --- Timing ---
        self.clock      = pygame.time.Clock()
        self.fps        = FPS
        self.dt         = 0.0
        self._stats_save_timer = 0.0
        self.timer      = 0
        self.seconds    = 0.0
        self.pause_elapsed_ms = None
        self.walk_timer = 0.0

        # --- UI Colors ---
        self.font_color        = (0, 0, 0)
        self.second_font_color = (255, 255, 255)
        self.fade_speed        = FADE_SPEED
        self.level_colors      = {
            level_id: cfg.get("color", (255, 255, 255))
            for level_id, cfg in self.levels.level_configs.items()
        }
        self.level_names       = {
            level_id: cfg.get("name", f"Level {level_id}")
            for level_id, cfg in self.levels.level_configs.items()
        }
        self.level_stars       = {
            level_id: cfg.get("reward", 0)
            for level_id, cfg in self.levels.level_configs.items()
        }
        self.nb_levels         = NB_LEVELS

        # --- Text & buttons ---
        self._build_ui()

        # --- End of loading ---
        self.fade_to_black(self.width, self.height, self.fade_speed["normal"])

    # ==================================================================
    # Main loop
    # ==================================================================

    def run(self):
        while self.active:
            self.handle_events()
            self.update()
            self.render()
        self.progress.save_stats()
        pygame.quit()

    # ==================================================================
    # Events
    # ==================================================================

    def handle_events(self):
        for event in pygame.event.get():
            if event.type == QUIT:
                self.active = False

            elif event.type == KEYDOWN:
                if self.binding_action and event.key not in self.progress.keys.values():
                    self.progress.keys[self.binding_action] = event.key
                    self.binding_action = None # On arrête l'écoute
                    return
                
                # Mute [E]
                if event.key == self.progress.keys["mute"]:
                    music_on = self.audio.toggle()
                    self.progress.save_music_pref(music_on)

                # Escape pauses an active level and returns to the main menu from pause.
                elif event.key == self.progress.keys["menu"] and self.state != GameState.MAIN_MENU:
                    if self.state == GameState.MAZE:
                        self._pause_level()
                    elif self.state in (GameState.FRENCH_TUTORIAL, GameState.ENGLISH_TUTORIAL, GameState.STATS_MENU):
                        self.state = GameState.MAIN_MENU
                    else:
                        self._go_to_menu()

                elif self.state == GameState.PAUSE_MENU:
                    if event.key == self.progress.keys["resume"]:
                        self._resume_level()
                    elif event.key == self.progress.keys["reset"]:
                        self._restart_level()

                # Level menu navigation
                elif self.state == GameState.LEVEL_MENU:
                    if event.key == self.progress.keys["right"]:
                        self._press_right()
                    elif event.key == self.progress.keys["left"]:
                        self._press_left()

            elif event.type == MOUSEBUTTONDOWN and event.button == 1:
                mx, my = pygame.mouse.get_pos()
                self._handle_click(mx, my)

    def _handle_click(self, mx, my):
        if self.state == GameState.PAUSE_MENU:
            _, home_rect, resume_rect, restart_rect = self._pause_layout()
            if home_rect.collidepoint(mx, my):
                self._go_to_menu()
            elif resume_rect.collidepoint(mx, my):
                self._resume_level()
            elif restart_rect.collidepoint(mx, my):
                self._restart_level()

        elif self.state == GameState.LEVEL_MENU:
            btn = self.button_levels[self.level_menu - 1]
            # Only allow starting level if it has a valid configuration
            if btn.is_pressed(mx, my) and not self._is_level_empty(self.level_menu):
                self._start_level(self.level_menu)

            if self.button_left_arrow.is_pressed(mx, my):
                self._press_left()
            if self.button_right_arrow.is_pressed(mx, my):
                self._press_right()
            if self.button_left_arrow2.is_pressed(mx, my):
                self._jump_left()
            if self.button_right_arrow2.is_pressed(mx, my):
                self._jump_right()

        elif self.state in (GameState.FRENCH_TUTORIAL, GameState.ENGLISH_TUTORIAL):
            _, home_rect, _, _ = self._pause_layout()
            if home_rect.collidepoint(mx, my):
                self.state = GameState.MAIN_MENU

        elif self.state == GameState.STATS_MENU:
            _, home_rect, _, _ = self._pause_layout()
            if home_rect.collidepoint(mx, my):
                self.state = GameState.MAIN_MENU

        elif self.state == GameState.VICTORY_MENU:
            if self.button_home.is_pressed(mx, my):
                self._go_to_menu()

        elif self.state == GameState.MAIN_MENU:
            if self.button_start.is_pressed(mx, my):
                self.state = GameState.LEVEL_MENU
                self.level_menu = 1
                self.fade_to_black(self.width, self.height, self.fade_speed["normal"])
            if self.button_book_fr.is_pressed(mx, my):
                self.state = GameState.FRENCH_TUTORIAL
            if self.button_book_en.is_pressed(mx, my):
                self.state = GameState.ENGLISH_TUTORIAL
            if self.button_stats.is_pressed(mx, my):
                self.state = GameState.STATS_MENU
            if self.button_settings.is_pressed(mx, my):
                self.state = GameState.SETTINGS_MENU
                self.fade_to_black(self.width, self.height, self.fade_speed["normal"])
                self.height = HEIGHT_SETTINGS
                os.environ["SDL_VIDEO_WINDOW_POS"] = "center"
                self.screen = pygame.display.set_mode((self.width, self.height))
            
        elif self.state == GameState.SETTINGS_MENU:
            if self.button_home.is_pressed(mx, my): # Home
                self._go_to_menu()

            if self.debug_mode_button.is_pressed(mx, my):
                self.progress.debug_mode = not self.progress.debug_mode
                self.display_save_settings_img = False

            # FPS
            if self.button_fps_arrow_left.is_pressed(mx, my):
                i = FPS_PRESETS.index(self.fps)
                self.fps = FPS_PRESETS[len(FPS_PRESETS)-1] if i == 0 else FPS_PRESETS[i-1]
                self.fps_value = TextUI(
                    self.button_fps_arrow_right.centerx - 125, self.button_fps_arrow_left.centery, self.assets["font_medium"], str(self.fps), (255, 255, 255)
                )
                self.display_save_settings_img = False
            if self.button_fps_arrow_right.is_pressed(mx, my):
                i = FPS_PRESETS.index(self.fps)
                self.fps = FPS_PRESETS[0] if i == len(FPS_PRESETS)-1 else FPS_PRESETS[i+1]
                self.fps_value = TextUI(
                    self.button_fps_arrow_right.centerx - 125, self.button_fps_arrow_left.centery, self.assets["font_medium"], str(self.fps), (255, 255, 255)
                )
                self.display_save_settings_img = False
            
            # Music
            if self.button_vol_music_left.is_pressed(mx, my) and self.audio.music_vol > 0:
                self.audio.music_vol = round(self.audio.music_vol - 0.1, 1)
                self.audio.update_volume()
                self.music_vol = TextUI(
                    self.button_vol_music_right.centerx - 125, self.button_vol_music_left.centery, self.assets["font_medium"], str(int(100*self.audio.music_vol))+" %", (255, 255, 255)
                )
                self.display_save_settings_img = False
            if self.button_vol_music_right.is_pressed(mx, my) and self.audio.music_vol < 1:
                self.audio.music_vol = round(self.audio.music_vol + 0.1, 1)
                self.audio.update_volume()
                self.music_vol = TextUI(
                    self.button_vol_music_right.centerx - 125, self.button_vol_music_left.centery, self.assets["font_medium"], str(int(100*self.audio.music_vol))+" %", (255, 255, 255)
                )
                self.display_save_settings_img = False
            
            # SFX
            if self.button_vol_sfx_left.is_pressed(mx, my) and self.audio.sfx_vol > 0:
                self.audio.sfx_vol = round(self.audio.sfx_vol - 0.1, 1)
                self.sfx_vol = TextUI(
                    self.button_vol_sfx_right.centerx - 125, self.button_vol_sfx_left.centery, self.assets["font_medium"], str(int(100*self.audio.sfx_vol))+" %", (255, 255, 255)
                )
                self.display_save_settings_img = False
            if self.button_vol_sfx_right.is_pressed(mx, my) and self.audio.sfx_vol < 1:
                self.audio.sfx_vol = round(self.audio.sfx_vol + 0.1, 1)
                self.sfx_vol = TextUI(
                    self.button_vol_sfx_right.centerx - 125, self.button_vol_sfx_left.centery, self.assets["font_medium"], str(int(100*self.audio.sfx_vol))+" %", (255, 255, 255)
                )
                self.display_save_settings_img = False
            
            # Key bindings
            if self.button_key_bindings["up"].is_pressed(mx, my):
                self.binding_action = "up"
                self.display_save_settings_img = False
            if self.button_key_bindings["down"].is_pressed(mx, my):
                self.binding_action = "down"
                self.display_save_settings_img = False
            if self.button_key_bindings["left"].is_pressed(mx, my):
                self.binding_action = "left"
                self.display_save_settings_img = False
            if self.button_key_bindings["right"].is_pressed(mx, my):
                self.binding_action = "right"
                self.display_save_settings_img = False
            if self.button_key_bindings["reset"].is_pressed(mx, my):
                self.binding_action = "reset"
                self.display_save_settings_img = False
            if self.button_key_bindings["menu"].is_pressed(mx, my):
                self.binding_action = "menu"
                self.display_save_settings_img = False
            if self.button_key_bindings["mute"].is_pressed(mx, my):
                self.binding_action = "mute"
                self.display_save_settings_img = False
            if self.button_key_bindings["resume"].is_pressed(mx, my):
                self.binding_action = "resume"
                self.display_save_settings_img = False
            
            if self.button_save_settings.is_pressed(mx, my):
                self.progress.save_settings(
                    self.progress.keys,
                    self.fps,
                    self.audio.music_vol,
                    self.audio.sfx_vol,
                    self.progress.debug_mode,
                )
                self.display_save_settings_img = True

            if self.button_reset_settings.is_pressed(mx, my):
                self.fps = FPS
                self.audio.music_vol = DEFAULT_MUSIC_VOL
                self.audio.sfx_vol = DEFAULT_SFX_VOL
                self.progress.debug_mode = False
                self.audio.update_volume()
                self.progress.keys = {
                    "up": K_z,
                    "down": K_s,
                    "left": K_q,
                    "right": K_d,
                    "reset": K_r,
                    "mute": K_e,
                    "menu": K_ESCAPE,
                    "resume": K_SPACE,
                }
                self.display_save_settings_img = False

                # Texts
                self.sfx_vol = TextUI(
                    self.button_vol_sfx_right.centerx - 125, self.button_vol_sfx_left.centery, self.assets["font_medium"], str(int(100*self.audio.sfx_vol))+" %", (255, 255, 255)
                )
                self.music_vol = TextUI(
                    self.button_vol_music_right.centerx - 125, self.button_vol_music_left.centery, self.assets["font_medium"], str(int(100*self.audio.music_vol))+" %", (255, 255, 255)
                )
                self.fps_value = TextUI(
                    self.button_fps_arrow_right.centerx - 125, self.button_fps_arrow_left.centery, self.assets["font_medium"], str(self.fps), (255, 255, 255)
                )
            
    # ==================================================================
    # Update
    # ==================================================================

    def update(self):
        raw_dt = self.clock.tick(self.fps) / 1000.0
        self.dt = min(raw_dt, 0.05)
        self.progress.add_play_time(raw_dt)
        self._stats_save_timer += raw_dt
        if self._stats_save_timer >= 10.0:
            self.progress.save_stats()
            self._stats_save_timer = 0.0
        x,y = self.player.x, self.player.y

        self.audio.update(self.dt)

        if self.state != GameState.MAZE:
            return

        self.seconds = round((pygame.time.get_ticks() - self.timer) / 1000, 2)
        keys = pygame.key.get_pressed()

        dx, dy = 0.0, 0.0
        input_x = int(keys[self.progress.keys["right"]]) - int(keys[self.progress.keys["left"]])
        input_y = int(keys[self.progress.keys["down"]]) - int(keys[self.progress.keys["up"]])
        if self.player.freeze_timer > 0.0:
            input_x = 0
            input_y = 0
            self.player.ice_velocity = [0.0, 0.0]
        layout = self.levels.level_map_list[self.maze - 1]
        icy_checkpoint_map = self.maze == 8 and self.current_map_index == 3
        on_ice = (
            self.player.touches_tile(layout, self.tile_size, "%")
            or self.player.touches_tile(layout, self.tile_size, "$")
            or (
                icy_checkpoint_map
                and (
                    self.player.touches_tile(layout, self.tile_size, "@")
                    or self.player.touches_tile(layout, self.tile_size, "!")
                    or self.player.touches_tile(layout, self.tile_size, ";")
                )
            )
        )
        on_snow = (
            self.player.touches_tile(layout, self.tile_size, "N")
            or self.player.touches_tile(layout, self.tile_size, "n")
        )
        had_ice_momentum = on_ice and any(self.player.ice_velocity)
        level_speed_multiplier = 0.05 if self.maze == 67 else 1.0
        speed = (
            self.player.speed
            * level_speed_multiplier
            * (SNOW_SPEED_MULTIPLIER if on_snow else 1.0)
        )

        if on_ice:
            self.player.update_ice_velocity(input_x, input_y, self.dt, speed)
            dx = self.player.ice_velocity[0] * self.dt
            dy = self.player.ice_velocity[1] * self.dt
        else:
            self.player.ice_velocity = [0.0, 0.0]
            dist = speed * self.dt
            dx = input_x * dist
            dy = input_y * dist

        wind = self.levels.wind
        if wind and self.player_has_moved:
            wind_speed = wind["speed"] * self.dt
            if wind["direction"] == "left":
                dx -= wind_speed
            elif wind["direction"] == "right":
                dx += wind_speed
            elif wind["direction"] == "up":
                dy -= wind_speed
            else:
                dy += wind_speed

        # Obstacles = walls + closed doors (traps handled separately)
        walls = list(self.levels.walls(self.maze))
        for obj in self.levels.special_objs(self.maze):
            if isinstance(obj, Door) and not obj.opened:
                walls.append(obj)

        self.player.move(dx, dy, walls, self)
        player_moved = x != self.player.x or y != self.player.y
        player_motion = player_moved and (
            input_x or input_y or had_ice_momentum
        )
        if (
            not self.player_has_moved
            and player_moved
            and (input_x or input_y)
        ):
            self.player_has_moved = True
            if self.shadows:
                self.levels.shadow_enabled = True
        if self.player.spawn_protected and player_motion and (input_x or input_y):
            self.player.spawn_protected = False

        now_on_ice = (
            self.player.touches_tile(layout, self.tile_size, "%")
            or self.player.touches_tile(layout, self.tile_size, "$")
            or (
                icy_checkpoint_map
                and (
                    self.player.touches_tile(layout, self.tile_size, "@")
                    or self.player.touches_tile(layout, self.tile_size, "!")
                    or self.player.touches_tile(layout, self.tile_size, ";")
                )
            )
        )
        now_on_snow = (
            self.player.touches_tile(layout, self.tile_size, "N")
            or self.player.touches_tile(layout, self.tile_size, "n")
        )
        if on_ice and not now_on_ice:
            self.player.ice_velocity = [0.0, 0.0]
        elif not on_ice and now_on_ice and (input_x or input_y):
            input_length = (input_x ** 2 + input_y ** 2) ** 0.5
            self.player.ice_velocity = [
                input_x * speed / input_length,
                input_y * speed / input_length,
            ]

        # Update invincibility timers
        self.player.update_invincibility(self.dt)

        # Shadow system - Record player movement and update shadows
        if self.levels.shadow_enabled:
            current_time = self.seconds
            for shadow in self.shadows:
                shadow.record_player_movement(self.player, current_time)
                shadow.update(current_time)
                shadow.update_invincibility(self.dt)

        # Walking sfx
        if self.audio.music_play :
            if self.walk_timer <= 0.0 :
                if player_motion:
                    if now_on_snow:
                        self.audio.play_walk_sfx("snow")
                    elif now_on_ice:
                        self.audio.play_walk_sfx("ice")
                    else:
                        self.audio.play_walk_sfx()
                    self.walk_timer = 0.3
            else :
                self.walk_timer -= self.dt

        # Update dynamic walls and handle push mechanics
        self._update_dynamic_walls()
        if self.player.is_dead():
            self._respawn()
            return

        self._process_objects()
        self.player.update_gift_effects(self.dt)
        if self.player.is_dead():
            self._respawn()
            return
        self._process_enemies()
        
        # Process shadow collision with player
        if self.levels.shadow_enabled:
            for shadow in self.shadows:
                if shadow.is_touching(self.player) and shadow.can_damage_player():
                    self.player.take_enemy_damage()
                    shadow.apply_damage()
                    break
        
        # Check if player is stuck (boxed in on all 4 sides) or dead
        if self.state == GameState.MAZE:
            softlock_walls = list(self.levels.walls(self.maze))
            for obj in self.levels.special_objs(self.maze):
                if isinstance(obj, Door) and not obj.opened:
                    softlock_walls.append(obj)
            if self._is_player_softlocked(softlock_walls):
                self._respawn()
        if self.state == GameState.MAZE and self.player.is_dead():
            self._respawn()

    def _is_player_softlocked(self, walls) -> bool:
        special_objects = self.levels.special_objs(self.maze)
        traps = [obj for obj in special_objects if isinstance(obj, Trap)]
        dynamic_walls = [
            obj for obj in special_objects if isinstance(obj, DynamicWall)
        ]

        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            future_rect = pygame.Rect(
                self.player.x + dx,
                self.player.y + dy,
                self.player.width,
                self.player.width,
            )
            blocked = any(future_rect.colliderect(wall.rect) for wall in walls)
            if not blocked:
                trap_rect = future_rect.inflate(-2, -2)
                blocked = any(trap.rect.colliderect(trap_rect) for trap in traps)
            if not blocked:
                blocked = any(
                    wall.rect.colliderect(future_rect) for wall in dynamic_walls
                )
            if not blocked:
                blocked = (
                    not self.player.is_in_bounds_horizontal(dx, self)
                    or not self.player.is_in_bounds_vertical(dy, self)
                )

            if not blocked:
                return False 

        return True

    def _process_objects(self):
        portal_contact = False

        for obj in list(self.levels.special_objs(self.maze)):
            # Portal
            if isinstance(obj, Portal) and obj.is_touched(self.player):
                portal_contact = True
                if self.player.can_teleport:
                    if obj.dest_id is not None and obj.id != obj.dest_id and self.audio.music_play :
                        self.audio.play_sfx("sfx_teleport")
                    destination_offset = (
                        (0, -self.tile_size)
                        if self.maze == 69 and obj.id != 0 and obj.dest_id == 0
                        else (0, 0)
                    )
                    self.player.use_portal(
                        obj,
                        self.levels.special_objs(self.maze),
                        destination_offset,
                    )
                    self.player.can_teleport = False
                    break

            # Victory
            elif isinstance(obj, Winpad) and obj.is_touched(self.player) and not self.player.win:
                self._handle_victory()
                break

            # Key
            elif isinstance(obj, Key) and not obj.collected and obj.is_touched(self.player):
                if self.audio.music_play :
                    self.audio.play_sfx("sfx_key")
                self.player.pick_up_key(obj)

            # Door
            elif isinstance(obj, Door) and not obj.opened:
                if obj.rect.inflate(10, 10).colliderect(self.player.rect):
                    if obj.id in self.player.keys:
                        if self.audio.music_play :
                            self.audio.play_sfx("sfx_unlock")
                        obj.open()
                        self.levels.record_door_opened(self.maze, self.current_map_index, obj.id)

            # Trap
            elif isinstance(obj, Trap):
                if obj.rect.colliderect(self.player.rect):
                    self.player.take_trap_damage()

            # Light
            elif isinstance(obj, Light):
                if obj.is_touched(self.player) and obj.cooldown == 0.0:
                    obj.collect()
                    if self.audio.music_play :
                        self.audio.play_sfx("sfx_light")
                    obj.cooldown = TORCH_TIME
                    self.levels.vision_radius += TORCH_EFFECT
                if 0.0 < obj.cooldown <= TORCH_TIME:
                    obj.cooldown -= self.dt
                    if obj.cooldown <= 0.0:
                        obj.cooldown = 0.0
                        self.levels.vision_radius -= TORCH_EFFECT
                        obj.respawn()
            
            # Heal
            elif isinstance(obj, Heal):
                if obj.is_touched(self.player) and self.player.health < PLAYER_HEALTH and not obj.collected:
                    obj.collect()
                    self.levels.record_heal_collected(self.maze, self.current_map_index, obj.x, obj.y)
                    if self.audio.music_play :
                        self.audio.play_sfx("sfx_heal")
                    if self.player.health + HEAL_EFFECT <= 100:
                        self.player.health += HEAL_EFFECT
                    else :
                        self.player.health = PLAYER_HEALTH
            
            # Speed
            elif isinstance(obj, Speed):
                if obj.is_touched(self.player) and obj.cooldown == 0.0:
                    obj.collect()
                    if self.audio.music_play :
                        self.audio.play_sfx("sfx_speed")
                    obj.cooldown = 2*SPEED_TIME
                    self.player.speed_cooldown = SPEED_TIME                
                    if self.player.speed < PLAYER_SPEED+SPEED_EFFECT:
                        self.player.speed += SPEED_EFFECT
                if 0.0 < obj.cooldown <= 2*SPEED_TIME:
                    obj.cooldown -= self.dt
                    if obj.cooldown <= 0.0:
                        obj.cooldown = 0.0
                        obj.respawn()
            
            # Shield
            elif isinstance(obj, Shield):
                if obj.is_touched(self.player) and obj.cooldown == 0.0 and not self.player.invicible:
                    obj.collect()
                    if self.audio.music_play :
                        self.audio.play_sfx("sfx_shield")
                    obj.cooldown = 2*SHIELD_TIME
                    self.player.shield_cooldown = SHIELD_TIME
                    self.player.invicible = True
                if 0.0 < obj.cooldown <= 2*SHIELD_TIME:
                    obj.cooldown -= self.dt
                    if obj.cooldown <= 0.0:
                        obj.cooldown = 0.0
                        obj.respawn()

            # Random gift
            elif isinstance(obj, Gift):
                if obj.is_touched(self.player) and not obj.collected:
                    obj.collect()
                    self._apply_gift_effect(random.choice((
                        "speed", "heal", "shield", "damage",
                        "freeze", "poison",
                    )))

            # Checkpoint
            elif (
                isinstance(obj, Checkpoint)
                and not self.player.is_dead()
                and obj.is_touched(self.player)
            ):
                self._activate_checkpoint(obj)
                        
            # Sub-map
            elif isinstance(obj, SubMapPortal) and obj.is_touched(self.player):
                self.current_map_index = obj.target_map_index
                layout = self.levels.load_sub_map(self.maze, obj.target_map_index, self, False)
                self.audio.set_wind_active(self.levels.wind is not None)
                spawn_offset = (self.tile_size - self.player.width) / 2
                self.player.teleport(
                    obj.spawn_pos[0] + spawn_offset,
                    obj.spawn_pos[1] + spawn_offset,
                )
                self.player_has_moved = False
                self.player.invicible = False
                self.player.shield_cooldown = 0.0
                self.player.speed = PLAYER_SPEED
                self.player.speed_cooldown = 0.0
                self._resize_window(layout)
                self._init_shadows_for_submap(self.current_map_index)
                if self.audio.music_play :
                    self.audio.play_sfx("sfx_teleport")
                break

        if not portal_contact:
            self.player.can_teleport = True

        if self.player.shield_cooldown < 0.0:
            self.player.invicible = False
            self.player.shield_cooldown = 0.0
        elif self.player.shield_cooldown > 0.0:
            self.player.shield_cooldown -= self.dt
        if self.player.speed_cooldown < 0.0:
            self.player.speed -= SPEED_EFFECT
            self.player.speed_cooldown = 0.0
        elif self.player.speed_cooldown > 0.0:
            self.player.speed_cooldown -= self.dt
        
        # Check if player is dead
        if self.player.is_dead():
            self._respawn()

    def _apply_gift_effect(self, effect: str) -> None:
        sound_effects = {
            "speed": "sfx_speed",
            "heal": "sfx_heal",
            "shield": "sfx_shield",
            "poison": "sfx_poison",
            "freeze": "sfx_stun",
            "damage": "sfx_damage"
        }
        sound = sound_effects.get(effect)
        if sound and self.audio.music_play:
            self.audio.play_sfx(sound)

        if effect == "speed":
            self.player.speed_cooldown = SPEED_TIME
            self.player.speed = min(
                PLAYER_SPEED + SPEED_EFFECT,
                self.player.speed + SPEED_EFFECT,
            )
        elif effect == "heal":
            self.player.health = min(
                self.player.max_health,
                self.player.health + HEAL_EFFECT,
            )
        elif effect == "shield":
            self.player.shield_cooldown = SHIELD_TIME
            self.player.invicible = True
        elif effect == "damage":
            if not self.player.invicible and not self.player.spawn_protected:
                self.player.health = max(0.0, self.player.health - 40)
        elif effect == "freeze":
            self.player.freeze_timer = GIFT_FREEZE_TIME
        elif effect == "poison":
            self.player.poisoned = True
        
    def _process_enemies(self):
        current_map = self.current_map_index  # index sub-map actif
        walls = self.levels.walls(self.maze)
        wind = self.levels.wind
        wind_dx = 0.0
        wind_dy = 0.0
        wind_walls = list(walls)

        if wind:
            wind_distance = wind["speed"] * self.dt
            if wind["direction"] == "left":
                wind_dx = -wind_distance
            elif wind["direction"] == "right":
                wind_dx = wind_distance
            elif wind["direction"] == "up":
                wind_dy = -wind_distance
            else:
                wind_dy = wind_distance

            for obj in self.levels.special_objs(self.maze):
                if isinstance(obj, DynamicWall) or (
                    isinstance(obj, Door) and not obj.opened
                ):
                    wind_walls.append(obj)
        
        for enemy in self.levels.enemies(self.maze):
            if enemy.map_index != current_map:
                continue
            layout = self.levels.level_map_list[self.maze-1]
            enemy.update(
                self.player,
                walls,
                self.dt,
                layout,
                self.tile_size,
                allow_chase=self.player_has_moved,
            )
            if wind:
                enemy.apply_wind(
                    wind_dx,
                    wind_dy,
                    wind_walls,
                    self.player,
                    self.width,
                    self.height,
                )
            
            # Check if enemy is touching player and apply damage
            # Use distance-based detection to handle cases where enemy stops before player
            if enemy.is_touching(self.player):
                self.player.take_enemy_damage()
        
        # Check if player is dead
        if self.player.is_dead():
            self._respawn()

    def _update_dynamic_walls(self):
        """Update dynamic walls and push player/enemies if touching."""
        current_map = self.current_map_index
        
        for obj in self.levels.special_objs(self.maze):
            if not isinstance(obj, DynamicWall):
                continue
            
            previous_x, previous_y = obj.x, obj.y
            obj.update(self.dt)
            
            if obj.rect.colliderect(self.player.rect):
                wall_dx = obj.x - previous_x
                wall_dy = obj.y - previous_y
                if abs(wall_dx) >= abs(wall_dy) and wall_dx != 0:
                    push_x = (
                        obj.rect.right - self.player.rect.left + 1
                        if wall_dx > 0
                        else obj.rect.left - self.player.rect.right - 1
                    )
                    push_y = 0
                elif wall_dy != 0:
                    push_x = 0
                    push_y = (
                        obj.rect.bottom - self.player.rect.top + 1
                        if wall_dy > 0
                        else obj.rect.top - self.player.rect.bottom - 1
                    )
                else:
                    push_x = push_y = 0

                obstacles = list(self.levels.walls(self.maze))
                for wall_obj in self.levels.special_objs(self.maze):
                    if wall_obj is obj:
                        continue
                    if isinstance(wall_obj, DynamicWall):
                        obstacles.append(wall_obj)
                    elif isinstance(wall_obj, Door) and not wall_obj.opened:
                        obstacles.append(wall_obj)
                obstacles.extend(
                    enemy
                    for enemy in self.levels.enemies(self.maze)
                    if enemy.map_index == current_map
                )

                target_rect = self.player.rect.move(push_x, push_y)
                can_push_player = (
                    (push_x != 0 or push_y != 0)
                    and not any(target_rect.colliderect(wall.rect) for wall in obstacles)
                    and target_rect.left > 0
                    and target_rect.top > 0
                    and target_rect.right < self.width
                    and target_rect.bottom < self.height
                )
                if can_push_player:
                    self.player.x += push_x
                    self.player.y += push_y
                    self.player.rect = target_rect
                elif wall_dx != 0 or wall_dy != 0:
                    self.player.health = 0
                    return
            
            for enemy in self.levels.enemies(self.maze):
                if enemy.map_index != current_map:
                    continue
                
                if obj.rect.colliderect(enemy.rect):
                    push_dx, push_dy = obj.get_push_direction()
                    push_amount = 150 * self.dt  # pixels per second
                    push_x = push_dx * push_amount
                    push_y = push_dy * push_amount
                    # Push enemy in direction
                    if (push_dx < 0 and obj.x >= enemy.x) or (push_dx > 0 and obj.x + obj.width/2 <= enemy.x):
                        enemy.x += push_x
                    if (push_dy < 0 and obj.y >= enemy.y) or (push_dy > 0 and obj.y + obj.height/2 <= enemy.y):
                        enemy.y += push_y
                    
                    enemy.rect = pygame.Rect(int(enemy.x), int(enemy.y), enemy.width, enemy.width)

    # ==================================================================
    # Rendering
    # ==================================================================

    def render(self):
        # Background
        if self.maze == 67 or self.level_menu == 67:
            self.screen.fill(self.second_font_color)
        else:
            self.screen.fill(self.font_color)

        if self.state == GameState.MAZE:
            self._render_maze()
        elif self.state == GameState.PAUSE_MENU:
            self._render_maze()
            self._render_pause_menu()
        elif self.state == GameState.LEVEL_MENU:
            self._render_level_menu()
        elif self.state in (GameState.FRENCH_TUTORIAL, GameState.ENGLISH_TUTORIAL):
            self._render_tutorial()
        elif self.state == GameState.STATS_MENU:
            self._render_stats()
        elif self.state == GameState.VICTORY_MENU:
            self._render_victory()
        elif self.state == GameState.MAIN_MENU:
            self._render_main_menu()
        elif self.state == GameState.SETTINGS_MENU:
            self._render_settings()

        if self.progress.debug_mode and self.state in (
            GameState.MAZE,
            GameState.PAUSE_MENU,
        ):
            self._render_debug_overlay()

        # Music icon animation
        if self.audio.music_animation:
            img_key = "music_on" if self.audio.music_play else "music_off"
            self.screen.blit(self.assets[img_key], (self.width - 75, 25))

        pygame.display.flip()

    def _render_maze(self):
        objs  = self.levels.special_objs(self.maze)
        walls = self.levels.walls(self.maze)
        layout = self.levels.level_map_list[self.maze - 1]

        self._render_terrain(layout)

        # Special objects
        for obj in objs:
            if isinstance(obj, Portal):
                img = obj.img if obj.dest_id is not None else obj.img2
                self.screen.blit(img, (obj.x, obj.y))
            elif isinstance(obj, Winpad):
                frames = self.assets["winpad_frames"]
                frame = frames[(pygame.time.get_ticks() // 100) % len(frames)]
                self.screen.blit(frame, (obj.x, obj.y))
            elif isinstance(obj, Key) and not obj.collected:
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Door) and not obj.opened:
                color = KEY_COLORS.get(obj.id.lower(), DEFAULT_KEY_COLOR)
                pygame.draw.rect(self.screen, color, (obj.x1, obj.y1, obj.x2 - obj.x1, obj.y2 - obj.y1))
                pygame.draw.rect(self.screen, (0, 0, 0), obj.rect, 2)
            elif isinstance(obj, Trap):
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Light) and not obj.collected:
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Torch):
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Heal) and not obj.collected:
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Speed) and not obj.collected:
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Shield) and not obj.collected:
                self.screen.blit(obj.img, (obj.x,obj.y))
            elif isinstance(obj, Gift) and not obj.collected:
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, Checkpoint):
                image_x = obj.x + (obj.width - obj.img.get_width()) // 2
                image_y = obj.y + (obj.width - obj.img.get_height()) // 2
                self.screen.blit(obj.img, (image_x, image_y))
            elif isinstance(obj, SubMapPortal):
                self.screen.blit(obj.img, (obj.x, obj.y))
            elif isinstance(obj, DynamicWall):
                if obj.img and obj.wall_type == "vertical":
                    self.screen.blit(obj.img, (obj.x, obj.y))
                elif obj.img and obj.wall_type == "horizontal":
                    # Rotate the image 90 degrees for horizontal walls
                    rotated_img = pygame.transform.rotate(obj.img, -90)
                    # Adjust position to center the rotated image
                    self.screen.blit(rotated_img, (obj.x, obj.y))

        # Player
        player_img = self.assets[f"player_{self.player.direction}"]
        self.screen.blit(player_img,(self.player.x,self.player.y))

        # Shadow
        if self.levels.shadow_enabled:
            for shadow in self.shadows:
                shadow_img = self.assets[f"shadow_{shadow.direction}"]
                self.screen.blit(shadow_img, (shadow.x, shadow.y))

        # Enemy
        for enemy in self.levels.enemies(self.maze):
            if enemy.map_index == self.current_map_index:
                img = self.assets[f"enemy_{enemy.direction}"]
                self.screen.blit(img, (enemy.x, enemy.y))

        # Walls
        level_color = self.level_colors.get(self.maze, (255, 255, 255))
        for wall in walls:
            pygame.draw.rect(self.screen, level_color,
                             (wall.x1, wall.y1, wall.x2 - wall.x1, wall.y2 - wall.y1))

        if self.levels.wind:
            self._render_wind(self.levels.wind)

        # Show white spawn protection separately from the cyan shield power-up.
        if self.player.spawn_protected:
            shield_color = (255, 255, 255)
        elif self.player.invicible:
            shield_color = (0, 255, 255)
        else:
            shield_color = None
        if shield_color is not None:
            pygame.draw.circle(
                self.screen,
                shield_color,
                (
                    self.player.x + self.player.width // 2,
                    self.player.y + self.player.width // 2,
                ),
                35,
                2,
            )

        # Fog of war
        if self.levels.has_fow(self.maze, self.current_map_index):
            self._draw_fog()

        # Render health bar
        self._render_health_bar()

        # Render timer
        timer_txt = TextUI(
            self.width-100, 30, self.assets["font_small"], f"Time : {self.seconds}", (255, 255, 255)
            )
        self.screen.blit(timer_txt.txt, timer_txt.pos)

    def _render_terrain(self, layout):
        snow_tiles = self.assets["snow_tiles"]
        for row, line in enumerate(layout):
            for col, tile in enumerate(line):
                x = col * self.tile_size
                y = row * self.tile_size
                if tile == "P":
                    self.screen.blit(self.assets["spawn"], (x, y))
                elif tile in ("%", "$") or (
                    self.maze == 8
                    and self.current_map_index == 3
                    and tile in ("@", "!", "W", ";")
                ):
                    self.screen.blit(self.assets["ice_tile"], (x, y))
                elif tile in ("N", "n"):
                    exposed = 0
                    if row == 0 or col >= len(layout[row - 1]) or layout[row - 1][col] not in ("N", "n"):
                        exposed |= 1
                    if col == len(line) - 1 or line[col + 1] not in ("N", "n"):
                        exposed |= 2
                    if row == len(layout) - 1 or col >= len(layout[row + 1]) or layout[row + 1][col] not in ("N", "n"):
                        exposed |= 4
                    if col == 0 or line[col - 1] not in ("N", "n"):
                        exposed |= 8
                    self.screen.blit(snow_tiles[exposed], (x, y))

    def _render_wind(self, wind):
        direction = wind["direction"]
        horizontal = direction in ("left", "right")
        moving_positive = direction in ("right", "down")
        span = self.width if horizontal else self.height
        elapsed = pygame.time.get_ticks() / 1000.0
        travel_speed = 75.0

        for index in range(28):
            length = 6 + (index % 4) * 2
            offset = (index * 67 + elapsed * travel_speed) % (span + length)
            if moving_positive:
                position = int(offset) - length
            else:
                position = int((span + length - offset) % (span + length))
            cross = (index * 43 + index * index * 3) % (self.height if horizontal else self.width)
            if horizontal:
                pygame.draw.rect(self.screen, (255, 255, 255), (position, cross, length, 2))
            else:
                pygame.draw.rect(self.screen, (255, 255, 255), (cross, position, 2, length))

    def _render_health_bar(self):
        """Render the player health bar at the top left of the screen"""
        # Health bar dimensions
        bar_width = 100
        bar_height = 20
        bar_x = 10
        bar_y = 10
        
        # Calculate health percentage
        health_percentage = max(0, self.player.health / self.player.max_health)
        green_width = int(bar_width * health_percentage)
        red_width = bar_width - green_width
        
        # Draw green part (current health)
        if green_width > 0:
            pygame.draw.rect(self.screen, (0, 255, 0), 
                           (bar_x, bar_y, green_width, bar_height))
        
        # Draw red part (missing health)
        if red_width > 0:
            pygame.draw.rect(self.screen, (255, 0, 0), 
                           (bar_x + green_width, bar_y, red_width, bar_height))
        
        # Draw border
        pygame.draw.rect(self.screen, (255, 255, 255), 
                       (bar_x, bar_y, bar_width, bar_height), 2)
        
        # Draw health text
        health_text = TextUI(
            bar_x + bar_width + 50, bar_y + bar_height // 2, 
            self.assets["font_small"], 
            f"{int(self.player.health)}/100", 
            (255, 255, 255)
        )
        self.screen.blit(health_text.txt, health_text.pos)

    def _render_level_menu(self):
        font_color = self.font_color
        if self.level_menu == 67:
            font_color = invert_color(font_color)
        inv_color = invert_color(font_color)
        level_color = self.level_colors.get(self.level_menu, self.second_font_color)
        
        # Check if level is empty
        is_empty = self._is_level_empty(self.level_menu)
        alpha = 64 if is_empty else 255  # 25% opacity for empty levels

        level_btn = self.button_levels[self.level_menu - 1]
        
        # Draw button rectangles with alpha if empty level
        if is_empty:
            if self.level_menu == 67:
                level_color = (0,0,0)
            if self.level_menu == 10 :
                level_color = (40,40,40)
            # Create temporary surface for button rectangles
            button_surface = pygame.Surface((int(level_btn.width), int(level_btn.height)), pygame.SRCALPHA)
            pygame.draw.rect(button_surface, (*level_color, alpha),
                           (0, 0, level_btn.width, level_btn.height))
            pygame.draw.rect(button_surface, (*font_color, alpha),
                           (20, 20, level_btn.width - 40, level_btn.height - 40))
            self.screen.blit(button_surface, (level_btn.x, level_btn.y))
        else:
            pygame.draw.rect(self.screen, level_color,
                           (level_btn.x, level_btn.y, level_btn.width, level_btn.height))
            pygame.draw.rect(self.screen, font_color,
                           (level_btn.x + 20, level_btn.y + 20,
                            level_btn.width - 40, level_btn.height - 40))

        t = self.level_texts[self.level_menu - 1]
        t_reduced = self._reduce_surface_alpha(t.txt, alpha) if is_empty else t.txt
        self.screen.blit(t_reduced, t.pos)

        play_t = TextUI(
            self.center_x, self.center_y, self.assets["font_main"], PLAY_TEXT, level_color
            )
        play_t_reduced = self._reduce_surface_alpha(play_t.txt, alpha) if is_empty else play_t.txt
        self.screen.blit(play_t_reduced, play_t.pos)

        stars = self.level_stars.get(self.level_menu, 0)
        star_txt = TextUI(
            self.center_x + 20, self.center_y + 200, self.assets["font_medium"], f": {stars}", inv_color
            )
        w, _ = star_txt.txt.get_size()
        
        star_reduced = self._reduce_surface_alpha(self.assets["star"], alpha) if is_empty else self.assets["star"]
        self.screen.blit(star_reduced, (self.center_x - 75, self.center_y + 175))
        
        star_txt_reduced = self._reduce_surface_alpha(star_txt.txt, alpha) if is_empty else star_txt.txt
        self.screen.blit(star_txt_reduced, (star_txt.pos.left + w / 2 - 25, star_txt.pos.top))

        if self.progress.is_completed(self.level_menu):
            completed_reduced = self._reduce_surface_alpha(self.assets["completed"], alpha) if is_empty else self.assets["completed"]
            self.screen.blit(completed_reduced, (self.center_x - 75, self.center_y + 175))

        rec_txt = TextUI(
            self.center_x, self.center_y + 275, self.assets["font_medium"], 
            f"Record : {self.progress.best_time_display(self.level_menu)}", inv_color
            )
        rec_txt_reduced = self._reduce_surface_alpha(rec_txt.txt, alpha) if is_empty else rec_txt.txt
        self.screen.blit(rec_txt_reduced, rec_txt.pos)

        if self.level_menu in self.level_names or self.level_menu in [10,67,69]:
            li_txt = TextUI(
                self.center_x, 100, self.assets["font_small"],
                f"Level {self.level_menu}",
                (40,40,40) if self.level_menu == 10 else inv_color 
            )
            li_txt_reduced = self._reduce_surface_alpha(li_txt.txt, alpha) if is_empty else li_txt.txt
            self.screen.blit(li_txt_reduced, li_txt.pos)

        # Render arrows (always full opacity)
        for btn in (self.button_left_arrow, self.button_right_arrow,
                    self.button_left_arrow2, self.button_right_arrow2):
            self.screen.blit(btn.img, (btn.x, btn.y))
        
        # Render "Coming soon..." for empty levels
        if is_empty:
            coming_soon_txt = TextUI(
                self.center_x, self.center_y, self.assets["font_medium"], 
                "Coming soon ?", inv_color
            )
            self.screen.blit(coming_soon_txt.txt, coming_soon_txt.pos)

    def _render_tutorial(self):
        panel, home_rect, _, _ = self._pause_layout()
        self._render_main_menu()

        dim = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 128))
        self.screen.blit(dim, (0, 0))

        panel_surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        panel_surface.fill((0, 0, 0, 128))
        self.screen.blit(panel_surface, panel.topleft)
        pygame.draw.rect(self.screen, (255, 255, 255), panel, max(1, min(panel.size) // 80))

        home_image = pygame.transform.smoothscale(
            self.assets["home"].convert_alpha(),
            home_rect.size,
        )
        self.screen.blit(home_image, home_rect)

        texts = (self.tutorial_fr if self.state == GameState.FRENCH_TUTORIAL
                 else self.tutorial_en)
        max_text_width = int(panel.width * 0.86)
        max_text_height = max(1, int(panel.height * 0.09))
        first_text_y = panel.top + int(panel.height * 0.27)
        text_spacing = int(panel.height * 0.095)
        for index, text in enumerate(texts):
            scale = min(
                1.0,
                max_text_width / text.txt.get_width(),
                max_text_height / text.txt.get_height(),
            )
            text_size = (
                max(1, round(text.txt.get_width() * scale)),
                max(1, round(text.txt.get_height() * scale)),
            )
            rendered_text = pygame.transform.smoothscale(text.txt, text_size)
            self.screen.blit(
                rendered_text,
                rendered_text.get_rect(
                    center=(panel.centerx, first_text_y + index * text_spacing)
                ),
            )

    def _render_stats(self):
        panel, home_rect, _, _ = self._pause_layout()
        self._render_main_menu()

        dim = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 128))
        self.screen.blit(dim, (0, 0))

        panel_surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        panel_surface.fill((0, 0, 0, 128))
        self.screen.blit(panel_surface, panel.topleft)
        pygame.draw.rect(self.screen, (255, 255, 255), panel, max(1, min(panel.size) // 80))

        home_image = pygame.transform.smoothscale(
            self.assets["home"].convert_alpha(),
            home_rect.size,
        )
        self.screen.blit(home_image, home_rect)

        completed_levels = [
            level_id
            for level_id, completed in enumerate(self.progress.reward_collected, start=1)
            if completed
        ]
        if completed_levels:
            hardest_level = max(
                completed_levels,
                key=lambda level_id: self.level_stars.get(level_id, 0),
            )
            hardest_label = self.level_names.get(hardest_level, f"Level {hardest_level}")
        else:
            hardest_label = "None yet"

        total_seconds = int(self.progress.total_play_time)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        stats = (
            f"Total play time: {hours:02}:{minutes:02}:{seconds:02}",
            f"Deaths: {self.progress.total_deaths}",
            f"Total stars: {self.progress.nb_stars:g}",
            f"Levels completed: {len(completed_levels)}",
            f"Hardest level completed: {hardest_label}",
        )
        unit = min(panel.size)
        title_font = pygame.font.Font(None, max(18, min(96, int(unit * 0.12))))
        title = title_font.render("Statistics", True, (255, 255, 0))
        self.screen.blit(
            title,
            title.get_rect(center=(panel.centerx, panel.top + int(panel.height * 0.2))),
        )

        text_font = pygame.font.Font(None, max(16, min(52, int(unit * 0.065))))
        max_text_width = int(panel.width * 0.86)
        first_text_y = panel.top + int(panel.height * 0.36)
        text_spacing = int(panel.height * 0.105)
        for index, text in enumerate(stats):
            rendered_text = text_font.render(text, True, (255, 255, 255))
            if rendered_text.get_width() > max_text_width:
                scale = max_text_width / rendered_text.get_width()
                rendered_text = pygame.transform.smoothscale(
                rendered_text,
                (
                    max_text_width,
                    max(1, round(rendered_text.get_height() * scale)),
                ),
                )
            self.screen.blit(
                rendered_text,
                rendered_text.get_rect(
                center=(panel.centerx, first_text_y + index * text_spacing)
                ),
            )

    def _pause_layout(self):
        panel_width = max(1, int(self.width * 0.72))
        panel_height = max(1, int(self.height * 0.72))
        panel = pygame.Rect(
            (self.width - panel_width) // 2,
            (self.height - panel_height) // 2,
            panel_width,
            panel_height,
        )
        unit = min(panel_width, panel_height)
        home_size = max(18, int(unit * 0.12))
        button_size = max(24, int(unit * 0.17))
        home_rect = pygame.Rect(
            panel.left + int(panel_width * 0.07),
            panel.top + int(panel_height * 0.07),
            home_size,
            home_size,
        )
        button_y = panel.top + int(panel_height * 0.79)
        button_offset = int(panel_width * 0.2)
        resume_rect = pygame.Rect(
            panel.centerx - button_offset - button_size // 2,
            button_y - button_size // 2,
            button_size,
            button_size,
        )
        restart_rect = pygame.Rect(
            panel.centerx + button_offset - button_size // 2,
            button_y - button_size // 2,
            button_size,
            button_size,
        )
        return panel, home_rect, resume_rect, restart_rect

    def _render_pause_menu(self):
        panel, home_rect, resume_rect, restart_rect = self._pause_layout()

        dim = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 128))
        self.screen.blit(dim, (0, 0))

        panel_surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        panel_surface.fill((0, 0, 0, 128))
        self.screen.blit(panel_surface, panel.topleft)
        pygame.draw.rect(self.screen, (255, 255, 255), panel, max(1, min(panel.size) // 80))

        unit = min(panel.size)
        title_font = pygame.font.Font(None, max(18, min(96, int(unit * 0.14))))
        title = title_font.render("Pause", True, (255, 255, 255))
        self.screen.blit(
            title,
            title.get_rect(center=(panel.centerx, panel.top + int(panel.height * 0.22))),
        )

        timer_font = pygame.font.Font(None, max(16, min(56, int(unit * 0.08))))
        timer = timer_font.render(f"Time : {self.seconds:.2f} s", True, (255, 255, 255))
        self.screen.blit(
            timer,
            timer.get_rect(center=(panel.centerx, panel.top + int(panel.height * 0.52))),
        )

        home_image = pygame.transform.smoothscale(
            self.assets["home"].convert_alpha(),
            home_rect.size,
        )
        self.screen.blit(home_image, home_rect)

        for asset_key, button_rect in (
            ("arrow_2", resume_rect),
            ("restart", restart_rect),
        ):
            source_image = self.assets[asset_key].convert_alpha()
            image_scale = min(
                button_rect.width * 0.68 / source_image.get_width(),
                button_rect.height * 0.68 / source_image.get_height(),
            )
            image_size = (
                max(1, round(source_image.get_width() * image_scale)),
                max(1, round(source_image.get_height() * image_scale)),
            )
            button_image = pygame.transform.smoothscale(source_image, image_size)
            self.screen.blit(button_image, button_image.get_rect(center=button_rect.center))

        label_font = pygame.font.Font(None, max(14, min(32, int(unit * 0.055))))
        for label, button_rect in (("Resume", resume_rect), ("Restart", restart_rect)):
            text = label_font.render(label, True, (255, 255, 255))
            self.screen.blit(
                text,
                text.get_rect(center=(button_rect.centerx, panel.top + int(panel.height * 0.92))),
            )

    def _render_victory(self):
        pygame.draw.rect(self.screen, (255, 255, 0), (50, 50, self.width - 100, self.height - 100))
        pygame.draw.rect(self.screen, (0, 0, 0),     (75, 75, self.width - 150, self.height - 150))
        self.screen.blit(self.victory_text.txt, self.victory_text.pos)
        self.screen.blit(self.button_home.img, (self.button_home.x, self.button_home.y))
        self.screen.blit(self.final_timer_text.txt, self.final_timer_text.pos)
        if self.display_record_txt == 2:
            self.screen.blit(self.record_txt1.txt, self.record_txt1.pos)
        elif self.display_record_txt == 1:
            self.screen.blit(self.record_txt2.txt, self.record_txt2.pos)

    def _render_main_menu(self):
        self.screen.blit(self.name_text.txt, self.name_text.pos)
        pygame.draw.rect(self.screen, (255, 255, 0),
                         (self.button_start.x, self.button_start.y,
                          self.button_start.width, self.button_start.height))
        pygame.draw.rect(self.screen, (0, 0, 0),
                         (self.button_start.x + 10, self.button_start.y + 10,
                          self.button_start.width - 20, self.button_start.height - 20))
        self.screen.blit(self.start_text.txt, self.start_text.pos)
        self.screen.blit(self.button_book_fr.img, (self.button_book_fr.x, self.button_book_fr.y))
        self.screen.blit(self.button_book_en.img, (self.button_book_en.x, self.button_book_en.y))

        w, _ = self.stars_display.txt.get_size()
        self.screen.blit(self.assets["star"], (25, 25))
        self.screen.blit(self.stars_display.txt, (self.stars_display.pos.left + w / 2, self.stars_display.pos.top))
        self.screen.blit(self.v_txt.txt, self.v_txt.pos)

        self.screen.blit(self.button_settings.img,(self.button_settings.x,self.button_settings.y))
        self.screen.blit(self.button_stats.img, (self.button_stats.x, self.button_stats.y))
    
    def _render_settings(self):
        self.screen.blit(self.settings_txt.txt, self.settings_txt.pos)
        self.screen.blit(self.button_home.img, (self.button_home.x, self.button_home.y))

        # FPS section
        self.screen.blit(self.fps_label.txt, self.fps_label.pos)
        self.screen.blit(self.button_fps_arrow_left.img, (self.button_fps_arrow_left.x, self.button_fps_arrow_left.y))
        self.screen.blit(self.button_fps_arrow_right.img, (self.button_fps_arrow_right.x, self.button_fps_arrow_right.y))
        self.screen.blit(self.fps_value.txt, self.fps_value.pos)

        # Music section
        self.screen.blit(self.music_label.txt, self.music_label.pos)
        self.screen.blit(self.button_vol_music_left.img, (self.button_vol_music_left.x, self.button_vol_music_left.y))
        self.screen.blit(self.button_vol_music_right.img, (self.button_vol_music_right.x, self.button_vol_music_right.y))
        self.screen.blit(self.music_vol.txt, self.music_vol.pos)

        # SFX section
        self.screen.blit(self.sfx_label.txt, self.sfx_label.pos)
        self.screen.blit(self.button_vol_sfx_left.img, (self.button_vol_sfx_left.x, self.button_vol_sfx_left.y))
        self.screen.blit(self.button_vol_sfx_right.img, (self.button_vol_sfx_right.x, self.button_vol_sfx_right.y))
        self.screen.blit(self.sfx_vol.txt, self.sfx_vol.pos)

        self.screen.blit(self.debug_label.txt, self.debug_label.pos)
        debug_color = (0, 180, 0) if self.progress.debug_mode else (180, 0, 0)
        pygame.draw.rect(
            self.screen,
            (20, 20, 20),
            (
                self.debug_mode_button.x,
                self.debug_mode_button.y,
                self.debug_mode_button.width,
                self.debug_mode_button.height,
            ),
        )
        pygame.draw.rect(
            self.screen,
            debug_color,
            (
                self.debug_mode_button.x,
                self.debug_mode_button.y,
                self.debug_mode_button.width,
                self.debug_mode_button.height,
            ),
            2,
        )
        debug_status = "ON" if self.progress.debug_mode else "OFF"
        debug_status_text = TextUI(
            self.debug_mode_button.centerx,
            self.debug_mode_button.centery,
            self.assets["font_small"],
            debug_status,
            (255, 255, 255),
        )
        self.screen.blit(debug_status_text.txt, debug_status_text.pos)

        # Key bindings section
        self.screen.blit(self.key_title.txt, self.key_title.pos)
        pygame.draw.rect(self.screen,(255,255,0),(self.key_title.centerx-400,self.key_title.centery,200,2))
        pygame.draw.rect(self.screen, (255,255,0), (self.key_title.centerx + 200, self.key_title.centery, 200, 2))

        binding_labels = {
            "up": "Up",
            "down": "Down",
            "left": "Left",
            "right": "Right",
            "reset": "Restart",
            "menu": "Pause/Menu",
            "mute": "Mute",
            "resume": "Resume",
        }

        for binding_name, button in self.button_key_bindings.items():
            color = (255,0,0) if binding_name == self.binding_action else (255,255,0)
            label_text = TextUI(
                button.x - 90, button.centery, self.assets["font_small"], binding_labels[binding_name], (255, 255, 255)
            )
            self.screen.blit(label_text.txt, label_text.pos)
            pygame.draw.rect(self.screen, color,
                             (button.x, button.y, button.width, button.height), 2)
            key_code = self.progress.keys.get(binding_name, "")
            display_key = pygame.key.name(key_code).upper()
            if binding_name == self.binding_action :
                display_key = "..."
            elif key_code == 27 :
                display_key = "ESCAPE"
            item_text = TextUI(
                button.centerx, button.centery, self.assets["font_small"], display_key, (255, 255, 255)
            )
            self.screen.blit(item_text.txt, item_text.pos)

        # Save button
        pygame.draw.rect(self.screen,(255,255,0),(self.center_x-100,HEIGHT_SETTINGS-75,200,50))
        self.screen.blit(self.save_text.txt, self.save_text.pos)
        if self.display_save_settings_img :
            self.screen.blit(self.assets["completed"],(self.center_x+120,HEIGHT_SETTINGS-75,200,50))

        # Reset button
        pygame.draw.rect(self.screen, (0, 0, 0), (self.button_reset_settings.x, self.button_reset_settings.y, self.button_reset_settings.width, self.button_reset_settings.height))
        pygame.draw.rect(self.screen, (255, 0, 0), (self.button_reset_settings.x, self.button_reset_settings.y, self.button_reset_settings.width, self.button_reset_settings.height), 2)
        self.screen.blit(self.reset_text.txt, self.reset_text.pos)

    def _render_debug_overlay(self) -> None:
        lines = (
            f"FPS: {self.clock.get_fps():.0f}",
            f"Player: ({self.player.x:.1f}, {self.player.y:.1f})",
            f"Level: {self.maze}  Submap: {self.current_map_index + 1}",
        )
        text_surfaces = [
            self.debug_overlay_font.render(line, True, (255, 255, 255))
            for line in lines
        ]
        padding = 8
        line_spacing = 2
        panel_width = max(surface.get_width() for surface in text_surfaces) + padding * 2
        panel_height = sum(surface.get_height() for surface in text_surfaces)
        panel_height += line_spacing * (len(text_surfaces) - 1) + padding * 2
        panel = pygame.Surface((panel_width, panel_height), pygame.SRCALPHA)
        panel.fill((0, 0, 0, 180))
        self.screen.blit(panel, (10, 45))

        y = 45 + padding
        for surface in text_surfaces:
            self.screen.blit(surface, (10 + padding, y))
            y += surface.get_height() + line_spacing

    # ==================================================================
    # Transitions // actions
    # ==================================================================

    def _pause_level(self):
        self.pause_elapsed_ms = pygame.time.get_ticks() - self.timer
        self.seconds = round(self.pause_elapsed_ms / 1000, 2)
        self.audio.set_pause_ducking(True)
        self.state = GameState.PAUSE_MENU

    def _resume_level(self):
        if self.pause_elapsed_ms is not None:
            self.timer = pygame.time.get_ticks() - self.pause_elapsed_ms
        self.pause_elapsed_ms = None
        self.audio.set_pause_ducking(False)
        self.state = GameState.MAZE
        self.clock.tick()

    def _restart_level(self):
        self.audio.set_pause_ducking(False)
        self.state = GameState.MAZE
        self.pause_elapsed_ms = None
        self.checkpoint = None
        if self.level_start_spawn is not None:
            self.player.respawn_pos = self.level_start_spawn
        self._respawn(play_sound=False)
        self.player.spawn_protected = True

    def _activate_checkpoint(self, checkpoint: Checkpoint) -> None:
        if not checkpoint.active:
            self.player.health = self.player.max_health
            self.audio.play_sfx("sfx_checkpoint")

        spawn_offset = (self.tile_size - self.player.width) / 2
        self.checkpoint = {
            "maze_id": self.maze,
            "map_index": self.current_map_index,
            "tile_position": (checkpoint.x, checkpoint.y),
            "spawn_position": (
                checkpoint.x + spawn_offset,
                checkpoint.y + spawn_offset,
            ),
            "keys": list(self.player.keys),
            "opened_doors": {
                map_index: set(door_ids)
                for map_index, door_ids in self.levels.opened_doors.get(self.maze, {}).items()
            },
            "collected_heals": {
                map_index: set(positions)
                for map_index, positions in self.levels.collected_heals.get(self.maze, {}).items()
            },
            "elapsed_ms": max(0, pygame.time.get_ticks() - self.timer),
            "vision_radius": self.levels.vision_radius,
            "player_has_moved": self.player_has_moved,
        }
        for obj in self.levels.special_objs(self.maze):
            if isinstance(obj, Checkpoint):
                obj.set_active(obj is checkpoint)

    def fade_to_black(self, width, height, speed=10):
        surf = pygame.Surface((width, height))
        surf.fill((0, 0, 0))
        for alpha in range(0, 256, speed):
            surf.set_alpha(alpha)
            self.screen.blit(surf, (0, 0))
            pygame.display.update()
            pygame.time.delay(28)

    def _draw_fog(self):
        fog_size = (self.width, self.height)
        if self._fog_surface is None or self._fog_surface.get_size() != fog_size:
            self._fog_surface = pygame.Surface(fog_size, pygame.SRCALPHA)
        fog = self._fog_surface
        fog.fill((0, 0, 0, 255))

        def draw_visibility_circle(center, radius):
            if radius <= 0:
                return

            effective_radius = max(4, int(radius * 1.04))
            mask = self._fog_masks.get(effective_radius)
            if mask is None:
                mask_size = effective_radius * 2 + 1
                mask = pygame.Surface(
                    (mask_size, mask_size),
                    pygame.SRCALPHA,
                )
                mask.fill((0, 0, 0, 0))
                step = max(2, effective_radius // 16)

                for i in range(effective_radius, 0, -step):
                    alpha = int(
                        255
                        * max(
                            0.0,
                            1.0 - (i / max(1, effective_radius)),
                        )
                    )
                    pygame.draw.circle(
                        mask,
                        (0, 0, 0, alpha),
                        (effective_radius, effective_radius),
                        i,
                    )
                self._fog_masks[effective_radius] = mask

            fog.blit(
                mask,
                (center[0] - effective_radius, center[1] - effective_radius),
                special_flags=pygame.BLEND_RGBA_SUB,
            )

        draw_visibility_circle(self.player.rect.center, self.levels.vision_radius)

        for obj in self.levels.special_objs(self.maze):
            if isinstance(obj, Torch):
                draw_visibility_circle(
                    (obj.x + obj.width // 2, obj.y + obj.width // 2),
                    obj.radius,
                )

        for enemy in self.levels.enemies(self.maze):
            if enemy.map_index == self.current_map_index:
                enemy_radius = max(1, int(getattr(enemy, "detection_radius", self.levels.vision_radius) * 0.85))
                draw_visibility_circle(enemy.rect.center, enemy_radius)

        if self.levels.shadow_enabled:
            for shadow in self.shadows:
                shadow_radius = max(1, int(self.levels.vision_radius * 0.85))
                draw_visibility_circle(shadow.rect.center, shadow_radius)

        self.screen.blit(fog, (0, 0))

    def _go_to_menu(self):
        self.audio.set_pause_ducking(False)
        if self.state in (GameState.MAZE, GameState.PAUSE_MENU):
            self.levels.reset_objects(self.maze)
            self.levels.reset_opened_doors(self.maze)
            self.levels.reset_collected_heals(self.maze)
        self.player.reset()
        self.checkpoint = None
        self.level_start_spawn = None
        self.state = GameState.MAIN_MENU
        self.maze = 0
        self.level_menu = 0
        self.display_record_txt = 0
        self.display_save_settings_img = False
        self.levels.reset_vision()
        self.timer = pygame.time.get_ticks()
        self.pause_elapsed_ms = None
        
        self.fade_to_black(self.width, self.height, self.fade_speed["normal"])

        self.width, self.height = self.default_window_size
        self.screen = pygame.display.set_mode(self.default_window_size)
        self.center_x = self.screen.get_rect().centerx
        self.center_y = self.screen.get_rect().centery

        self.stars_display = TextUI(
            100, 50, self.assets["font_medium"], str(self.progress.nb_stars), (255, 255, 255)
        )

        self.audio.switch_to_menu()
        self.clock.tick()

    def _respawn(self, play_sound: bool = True):
        if self.player.is_dead():
            self.progress.record_death()
        self.player_has_moved = False
        self.player.keys = []
        self.levels.reset_vision()
        if play_sound and self.audio.music_play :
            self.audio.play_sfx("sfx_death")

        checkpoint = self.checkpoint
        has_checkpoint = checkpoint is not None and checkpoint["maze_id"] == self.maze
        if has_checkpoint:
            self.player.keys = list(checkpoint["keys"])
            self.levels.opened_doors[self.maze] = {
                map_index: set(door_ids)
                for map_index, door_ids in checkpoint["opened_doors"].items()
            }
            self.levels.collected_heals[self.maze] = {
                map_index: set(positions)
                for map_index, positions in checkpoint["collected_heals"].items()
            }
            self.current_map_index = checkpoint["map_index"]
            self.player_has_moved = checkpoint["player_has_moved"]
            layout = self.levels.load_sub_map(
                self.maze, self.current_map_index, self, False
            )
            self.audio.set_wind_active(self.levels.wind is not None)
            self.player.move_spawn(*checkpoint["spawn_position"])
            self.player.respawn()
            self.player.keys = list(checkpoint["keys"])
            self.levels.vision_radius = checkpoint["vision_radius"]
        else:
            self.levels.reset_objects(self.maze)
            self.levels.reset_opened_doors(self.maze)
            self.levels.reset_collected_heals(self.maze)
            self.current_map_index = 0
            layout = self.levels.load_sub_map(self.maze, 0, self, False)
            self.audio.set_wind_active(self.levels.wind is not None)
            self.player.respawn()

        for enemy in self.levels.enemies(self.maze):
            enemy.reset()
        self._init_shadows_for_submap(self.current_map_index)
        self._resize_window(layout)
        self.player.spawn_protected = True
        elapsed_ms = checkpoint["elapsed_ms"] if has_checkpoint else 0
        self.timer = pygame.time.get_ticks() - elapsed_ms
        self.seconds = round(elapsed_ms / 1000, 2)
        self.clock.tick()

    def _handle_victory(self):
        self.player.keys = []
        self.player.poisoned = False
        self.checkpoint = None
        self.level_start_spawn = None
        if self.audio.music_play :
            self.audio.play_sfx("sfx_win")
        self.player.victory()
        self.fade_to_black(self.width, self.height, self.fade_speed["slow"])

        stars = self.level_stars.get(self.maze, 0)
        new_record = self.progress.record_victory(self.maze, stars, self.seconds)
        self.display_record_txt = new_record

        self.audio.switch_to_victory()

        self.width, self.height = self.default_window_size
        self.screen = pygame.display.set_mode(self.default_window_size)
        self.center_x = self.screen.get_rect().centerx
        self.center_y = self.screen.get_rect().centery

        self.levels.reset_objects(self.maze)
        self.levels.reset_opened_doors(self.maze)
        self.levels.reset_collected_heals(self.maze)

        self.state = GameState.VICTORY_MENU
        self.maze = 0

        self.final_timer_text = TextUI(
            self.center_x, self.center_y, self.assets["font_main"],
            f"Time : {self.seconds}", (255, 255, 255)
        )

    def _start_level(self, level_id: int):
        self.checkpoint = None
        self.level_start_spawn = None
        self.state      = GameState.MAZE
        self.level_menu = 0
        self.maze       = level_id
        self.current_map_index = 0
        self.player_has_moved = False
        self.display_record_txt = 0
        self.seconds = 0.0
        self.pause_elapsed_ms = None

        if self.audio.music_play :
            self.audio.play_sfx("sfx_play")
        self.fade_to_black(self.width, self.height, self.fade_speed["normal"])
        self.screen.blit(self.loading_text.txt, self.loading_text.pos)
        pygame.display.flip()

        cfg = self.levels.level_configs.get(level_id)
        if cfg:
            if not cfg["loaded"] and level_id != 3:
                layout = self.levels.load_level(level_id, self)
            else:
                layout = self.levels.load_sub_map(level_id, 0, self, True)
            self.audio.set_wind_active(self.levels.wind is not None)
            self.level_start_spawn = tuple(self.player.respawn_pos)
            self._resize_window(layout)

        self.player.spawn_protected = True

        # Initialize shadows if enabled (count depends on the active sub-map)
        self._init_shadows_for_submap(self.current_map_index)

        self.audio.switch_to_level(level_id)
        self.timer = pygame.time.get_ticks()
        self.clock.tick()

    def _init_shadows_for_submap(self, map_index: int) -> None:
        """(Re)build the shadow list to match the number of shadows configured
        for the given sub-map of the active level, and reset them."""
        shadow_count = self.levels.get_shadow_count(self.maze, map_index)
        self.levels.shadow_enabled = shadow_count > 0 and self.player_has_moved
        self.shadows = [
            Shadow(self.assets["shadow"], SHADOW_DELAY + i)
            for i in range(shadow_count)
        ]
        self.levels.shadows = self.shadows
        for shadow in self.shadows:
            shadow.reset()
        self.shadow_start_time = 0.0

    def _resize_window(self, layout):
        self.fade_to_black(self.width, self.height, self.fade_speed["normal"])
        self.width  = len(layout[0]) * self.tile_size
        self.height = len(layout)    * self.tile_size
        os.environ["SDL_VIDEO_WINDOW_POS"] = "center"
        self.screen = pygame.display.set_mode((self.width, self.height))
        self.clock.tick()

    def _is_level_empty(self, level_id: int) -> bool:
        """Check if a level has a valid configuration."""
        cfg = self.levels.level_configs.get(level_id)
        return cfg is None

    def _reduce_surface_alpha(self, surface: pygame.Surface, alpha: int) -> pygame.Surface:
        """Create a copy of the surface with reduced alpha (0-255)."""
        # Convert to alpha format and apply alpha
        new_surface = surface.convert_alpha()
        new_surface.set_alpha(alpha)
        return new_surface

    # ==================================================================
    # Level menu navigation
    # ==================================================================

    def _press_left(self):
        self.level_menu = self.nb_levels if self.level_menu == 1 else self.level_menu - 1

    def _press_right(self):
        self.level_menu = 1 if self.level_menu == self.nb_levels else self.level_menu + 1

    def _jump_left(self):
        self.level_menu = max(1, self.level_menu - 10)

    def _jump_right(self):
        self.level_menu = min(self.nb_levels, self.level_menu + 10)

    # ==================================================================
    # UI Construction
    # ==================================================================

    def _build_ui(self):
        a = self.assets
        cx, cy = self.center_x, self.center_y

        self.name_text = TextUI(cx, cy - 200, a["font_main"], GAME_NAME, (255, 255, 255))
        self.start_text = TextUI(cx, cy, a["font_main"], START_TEXT, (255, 255, 0))
        self.victory_text = TextUI(cx, cy // 2, a["font_main"], VICTORY_TEXT, (255, 255, 0))
        self.stars_display = TextUI(100, 50, a["font_medium"], str(self.progress.nb_stars), (255, 255, 255))
        self.v_txt = TextUI(2*cx -25 -6*len(GAME_VERSION), 25, a["font_small"], GAME_VERSION, (255, 255, 255))
        self.record_txt1 = TextUI(cx, cy + 75, a["font_medium"], RECORD_TEXT1, (255, 255, 255))
        self.record_txt2 = TextUI(cx, cy + 75, a["font_medium"], RECORD_TEXT2, (255, 255, 255))
        self.settings_txt = TextUI(cx, 100, a["font_main"], SETTINGS_TITLE, (255, 255, 0))
        self.display_record_txt = 0
        self.display_save_settings_img = False

        self.fps_label = TextUI(
            130, self.settings_txt.centery + 100, self.assets["font_medium"], "FPS", (255, 255, 0)
        )
        self.music_label = TextUI(
            130, self.fps_label.centery + 75, self.assets["font_medium"], "Music", (255, 255, 0)
        )
        self.sfx_label = TextUI(
            130, self.music_label.centery + 75, self.assets["font_medium"], "SFX", (255, 255, 0)
        )
        self.debug_label = TextUI(
            130, self.sfx_label.centery + 75, self.assets["font_medium"], "Debug", (255, 255, 0)
        )
        self.debug_mode_button = ButtonUI(
            cx + 220, self.sfx_label.centery + 75, 160, 40, None
        )
        self.key_title = TextUI(
            self.center_x, self.debug_label.centery + 100, self.assets["font_medium"], "Key Bindings", (255, 255, 0)
        )


        # Level texts
        self.level_texts = [
            TextUI(cx, cy - 200, a["font_main"], f"Level {n + 1}", (255, 255, 255)) for n in range(NB_LEVELS)
        ]
        color =  self.second_font_color
        for lvl_id, name in self.level_names.items():
            self.level_texts[lvl_id - 1] = TextUI(cx, cy - 200, a["font_main"], name, color)
        self.level_texts[9] = TextUI(cx, cy - 200, a["font_main"], "The Void", (40,40,40))
        self.level_texts[66] = TextUI(cx, cy - 200, a["font_main"], "heheheha", invert_color(color))
        self.level_texts[68] = TextUI(cx, cy - 200, a["font_main"], "Nice", color)

        # Tutorials
        self.tutorial_fr = [
            TextUI(cx, TILE_SIZE * (i + 2), a["font_small"], txt, (255, 255, 255))
            for i, txt in enumerate(TUTORIAL_FR_TEXT)
        ]
        self.tutorial_en = [
            TextUI(cx, TILE_SIZE * (i + 2), a["font_small"], txt, (255, 255, 255))
            for i, txt in enumerate(TUTORIAL_EN_TEXT)
        ]

        # Placeholder for level end text
        self.final_timer_text = TextUI(cx, cy + 50, a["font_medium"], "", (255, 255, 255))

        # Buttons
        self.button_start        = ButtonUI(cx, cy, 400, 150, None)
        self.button_book_fr      = ButtonUI(100, self.height - 100, 100, 100, a["tutorial_fr"])
        self.button_book_en      = ButtonUI(250, self.height - 100, 100, 100, a["tutorial_en"])
        self.button_right_arrow  = ButtonUI(self.width - 100, cy - 50, 50, 50, a["right_arrow"])
        self.button_left_arrow   = ButtonUI(100, cy - 50, 50, 50, a["left_arrow"])
        self.button_right_arrow2 = ButtonUI(self.width - 100, cy + 50, 50, 50, a["right_double_arrow"])
        self.button_left_arrow2  = ButtonUI(100, cy + 50, 50, 50, a["left_double_arrow"])
        self.button_home         = ButtonUI(50, 50, 75, 75, a["home"])
        self.button_levels       = [ButtonUI(cx, cy, 400, 250, None) for _ in range(NB_LEVELS)]
        self.button_settings     = ButtonUI(self.width - 100, self.height - 100, 75, 75, a["settings"])
        self.button_stats        = ButtonUI(self.button_settings.centerx - 100, self.button_settings.centery, 75, 75, a["stats"])
        self.button_music        = ButtonUI(cx - 250, cy - 75, 120, 120, a["music_on"])

        self.button_fps_arrow_left  = ButtonUI(cx + 100, self.fps_label.centery, 50, 50, a["left_arrow"])
        self.button_fps_arrow_right = ButtonUI(self.button_fps_arrow_left.centerx + 250, self.fps_label.centery, 50, 50, a["right_arrow"])
        self.button_vol_music_left  = ButtonUI(cx + 100, self.music_label.centery, 50, 50, a["left_arrow"])
        self.button_vol_music_right = ButtonUI(self.button_vol_music_left.centerx + 250, self.music_label.centery, 50, 50, a["right_arrow"])
        self.button_vol_sfx_left    = ButtonUI(cx + 100, self.sfx_label.centery, 50, 50, a["left_arrow"])
        self.button_vol_sfx_right   = ButtonUI(self.button_vol_sfx_left.centerx + 250, self.sfx_label.centery, 50, 50, a["right_arrow"])

        self.fps_value = TextUI(
            self.button_fps_arrow_right.centerx - 125, self.button_fps_arrow_left.centery, self.assets["font_medium"], str(self.fps), (255, 255, 255)
        )
        self.music_vol = TextUI(
            self.button_vol_music_right.centerx - 125, self.button_vol_music_left.centery, self.assets["font_medium"], str(int(100*self.audio.music_vol))+" %", (255,255,255)
        )
        self.sfx_vol = TextUI(
            self.button_vol_sfx_right.centerx - 125, self.button_vol_sfx_left.centery, self.assets["font_medium"], str(int(100*self.audio.sfx_vol))+" %", (255,255,255)
        )

        right_col = cx + 350
        mid_col = cx + 50
        left_col = cx - 250
        y_level = self.key_title.centery + 80

        self.button_key_bindings = {
            "up":     ButtonUI(left_col, y_level, 120, 50, None),
            "down":   ButtonUI(mid_col, y_level, 120, 50, None),
            "left":   ButtonUI(left_col, y_level+80, 120, 50, None),
            "right":  ButtonUI(mid_col, y_level+80, 120, 50, None),
            "reset":  ButtonUI(left_col, y_level+160, 120, 50, None),
            "menu":   ButtonUI(mid_col, y_level+160, 120, 50, None),
            "mute":   ButtonUI(right_col, y_level, 120, 50, None),
            "resume": ButtonUI(right_col, y_level+80, 120, 50, None),
        }

        self.button_reset_settings = ButtonUI(cx - 200, HEIGHT_SETTINGS-50, 100, 50, None)
        self.button_save_settings = ButtonUI(cx, HEIGHT_SETTINGS-50, 100, 50, None)
        self.save_text = TextUI(self.button_save_settings.centerx,self.button_save_settings.centery, self.assets["font_small"], SAVE_TEXT, (0,0,0))

        self.reset_text = TextUI(self.button_reset_settings.centerx, self.button_reset_settings.centery, self.assets["font_small"], RESET_TEXT, (255, 0, 0))