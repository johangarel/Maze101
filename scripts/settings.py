
WIDTH = 960
HEIGHT = 740
HEIGHT_SETTINGS = 890

NB_LEVELS = 101
TILE_SIZE = 40

FPS = 240
FPS_PRESETS = [60,120,240]

DEFAULT_MUSIC_VOL = 0.5
DEFAULT_SFX_VOL = 0.5

PLAYER_SPEED = 400
PLAYER_WIDTH = 25
PLAYER_DEFAULT_POS = (WIDTH // 2 - PLAYER_WIDTH // 2, HEIGHT - 50)
PLAYER_HEALTH = 100
ICE_ACCELERATION = 1000
ICE_FRICTION = 240
SNOW_SPEED_MULTIPLIER = 0.6

ENEMY_SPEED_PATROL = 150
ENEMY_SPEED_CHASE = 400
ENEMY_DETECTION_RADIUS = 220

TP_WIDTH = 50
WINPAD_WIDTH = 50
VISION_RADIUS = 150

TORCH_EFFECT = 200
TORCH_TIME = 5.0

HEAL_EFFECT = 50

SPEED_EFFECT = 200
SPEED_TIME = 5.0

SHIELD_TIME = 4.0
GIFT_FREEZE_TIME = 5.0
GIFT_POISON_DAMAGE = 2.0

WALL_THICKNESS = 10

FADE_SPEED = {
    "slow":10,
    "normal":25,
    "fast":50
}

GAME_NAME = "Maze 101"
GAME_VERSION = "v0.6"
START_TEXT = "START"
PLAY_TEXT = "PLAY"
VICTORY_TEXT = "You win !"
LOADING_TEXT = "Loading..."
RECORD_TEXT1 = "New record !"
RECORD_TEXT2 = 'Stars awarded !'
SETTINGS_TITLE = "Settings"
SAVE_TEXT = "Save changes"
RESET_TEXT = "Reset"

TUTORIAL_FR_TEXT = [
    "Se déplacer : ZQSD",
    "Couper/Réactiver la musique : E",
    "Pause / menu principal : Echap (en partie / en pause)",
    "Reprendre : Espace (en pause)",
    "Recommencer le niveau : R (en pause)",
    "Changer le niveau dans le menu : Q/D",
    "Allez dans les paramètres pour changer les touches !"
]

TUTORIAL_EN_TEXT = [
    "Move : ZQSD",
    "Mute/Unmute the music : E",
    "Pause / main menu : Escape (in game / while paused)",
    "Resume : Space (while paused)",
    "Restart level : R (while paused)",
    "Change level in menu : Q/D",
    "Go to settings to change key bindings !"
]

KEY_COLORS = {
    'a': (255, 50, 50),
    'b': (50, 255, 50),
    'c': (50, 50, 255),
    'd': (255, 255, 50),
    'e': (255, 50, 255),
    'f': (50, 220, 255),
    'g': (255, 145, 40),
    'h': (160, 80, 255),
    'i': (255, 110, 170),
    'j': (145, 255, 70),
    'k': (50, 175, 115),
    'l': (255, 195, 50),
    'm': (70, 125, 255),
    'n': (200, 110, 55),
    'o': (255, 90, 75),
    'p': (60, 220, 180),
    'q': (190, 220, 60),
    'r': (225, 75, 220),
    's': (90, 190, 255),
    't': (255, 155, 110),
}

DEFAULT_KEY_COLOR = (200, 200, 200)

# Objects written with capital letters that walls shouldn't connect with
BANNED_BUILDING_CHARACTERS = ["P","L","S","E","V","H"]

KEY_BINDINGS_DEFAULT = {
    "up":     "K_z",
    "down":   "K_s",
    "left":   "K_q",
    "right":  "K_d",
    "mute":   "K_e",
    "reset":  "K_r",
    "menu":   "K_ESCAPE",
    "resume": "K_SPACE",
}

INVICIBILITY_TIME = 1.0
SHADOW_DELAY = 3.0