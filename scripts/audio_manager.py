import random
from .settings import NB_LEVELS


class AudioManager:
    """Manages all audio logic: music, sound effects, and volume."""

    def __init__(self, assets, save_data):
        self._assets = assets
        self.music_play = save_data["music"]
        self.music_animation = False
        self.time_display = 2.0
        self._walk_sfx = {
            "normal": [f"sfx_walk{i}" for i in range(1, 5)],
            "snow": [f"sfx_walk_snow_{i}" for i in range(1, 5)],
            "ice": [f"sfx_walk_ice_{i}" for i in range(1, 5)],
        }
        self.next_walk_sfx = random.choice(self._walk_sfx["normal"])
        self.next_snow_sfx = random.choice(self._walk_sfx["snow"])
        self.next_ice_sfx = random.choice(self._walk_sfx["ice"])

        # Active music
        self._active: object = assets["menu_music"]
        self._wind = assets.get("wind_background")
        self._wind_channel = None
        self.music_vol = save_data["music_vol"]
        self._pause_ducked = False
        self.sfx_vol = save_data["sfx_vol"]

        # Build playlist indexed by level (1-based, index 0 = menu)
        self._playlist = [None] * (NB_LEVELS + 1)
        self._playlist[0] = assets["menu_music"]
        for i in range(1,9):
            self._playlist[i] = assets[f"music_level{i}"]
        self._playlist[26] = assets["music_level26"]
        self._playlist[42] = assets["music_level42"]
        self._playlist[67] = assets["music_level67"]
        self._playlist[69] = assets["music_level69"]

        # Initialize volumes
        volume = self.music_vol if self.music_play else 0.0
        for track in self._playlist:
            if track is not None:
                track.set_volume(volume)

        self._active.play(loops=-1)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def music_for_level(self, level_id: int):
        """Returns the track associated with the level (None if not defined)."""
        if 0 <= level_id < len(self._playlist):
            return self._playlist[level_id]
        return None

    def switch(self, track) -> None:
        """Switch track. Respects the music_play setting."""
        if self._active is not None:
            self._active.stop()
        self._active = track
        if self._active is not None:
            self.update_volume()
            self._active.play(loops=-1)

    def switch_to_menu(self) -> None:
        self.set_wind_active(False)
        if self._active is not self._assets["menu_music"]:
            self.switch(self._assets["menu_music"])

    def switch_to_victory(self) -> None:
        self.set_wind_active(False)
        self.switch(self._assets["music_victory"])

    def switch_to_level(self, level_id: int) -> None:
        track = self.music_for_level(level_id)
        if track is not None:
            self.switch(track)

    def toggle(self) -> bool:
        """Toggle mute/unmute. Returns the new state."""
        self.music_play = not self.music_play
        self.update_volume()
        self.time_display = 2.0
        self.music_animation = True
        return self.music_play

    def set_pause_ducking(self, ducked: bool) -> None:
        self._pause_ducked = ducked
        self.update_volume()

    def set_wind_active(self, active: bool) -> None:
        if not active:
            if self._wind_channel is not None:
                self._wind_channel.stop()
                self._wind_channel = None
            return

        if self._wind is None:
            return
        if self._wind_channel is not None and self._wind_channel.get_busy():
            return

        self._wind_channel = self._wind.play(loops=-1)
        self._update_wind_volume()

    def play_sfx(self, name: str) -> None:
        sfx = self._assets.get(name)
        if sfx is None :
            return
        sfx.set_volume(self.sfx_vol if self.music_play else 0.0)
        sfx.play()

    def update(self, dt: float) -> None:
        """To be called each frame to manage the music icon animation."""
        if self.music_animation:
            self.time_display -= dt
            if self.time_display <= 0:
                self.music_animation = False
                self.time_display = 2.0
    
    def decide_next_walk_sfx(self, surface="normal"):
        next_attribute = {
            "normal": "next_walk_sfx",
            "snow": "next_snow_sfx",
            "ice": "next_ice_sfx",
        }[surface]
        previous = getattr(self, next_attribute)
        choices = [
            sound for sound in self._walk_sfx[surface] if sound != previous
        ]
        setattr(self, next_attribute, random.choice(choices))

    def play_walk_sfx(self, surface="normal"):
        current_attribute = {
            "normal": "next_walk_sfx",
            "snow": "next_snow_sfx",
            "ice": "next_ice_sfx",
        }[surface]
        self.play_sfx(getattr(self, current_attribute))
        self.decide_next_walk_sfx(surface)
    
    def update_volume(self):
        if self._active is not None:
            pause_scale = 0.25 if self._pause_ducked else 1.0
            volume = self.music_vol * pause_scale if self.music_play else 0.0
            self._active.set_volume(volume)
        self._update_wind_volume()

    def _update_wind_volume(self) -> None:
        if self._wind_channel is not None:
            pause_scale = 0.25 if self._pause_ducked else 1.0
            volume = self.music_vol * pause_scale if self.music_play else 0.0
            self._wind_channel.set_volume(volume)
