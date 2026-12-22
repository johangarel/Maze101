from enum import Enum, auto


class GameState(Enum):
    """Possible states of the game."""
    MAIN_MENU      = auto()
    LEVEL_MENU     = auto()
    MAZE           = auto()
    PAUSE_MENU     = auto()
    VICTORY_MENU   = auto()
    FRENCH_TUTORIAL  = auto()
    ENGLISH_TUTORIAL = auto()
    SETTINGS_MENU  = auto()
    STATS_MENU     = auto()
