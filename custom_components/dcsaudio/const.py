"""Constants for the dCS integration."""

from __future__ import annotations

DOMAIN = "dcsaudio"
CONF_HOST = "host"
CONF_PORT = "port"
DEFAULT_PORT = 80
MAPPER_PATH = "dcsworker:/dcs/dacMapper"
MAPPER_V3_PATH = "dcsworker:/dcs/dacMapperV3"
PCM_PEAK_CONTROL_PATH = "dcsworker:/dcs/controls/audioClamp"

# Map raw event paths to friendly state dict keys
PATH_TO_KEY: dict[str, str] = {
    # Player
    "/player/data": "player_data",
    "/player/data/playTime": "play_time",
    "player:attenuation": "volume_db",
    "player:volume": "volume_index",
    "settings:/mediaPlayer/mute": "mute",
    "settings:/mediaPlayer/playMode": "play_mode",
    # Audio controls
    "dcsworker:/dcs/settings/inputMode": "input",
    "dcsworker:/dcs/unitSettings/powerSleep": "power_sleep",
    "dcsworker:/dcs/controls/filter": "filter",
    "dcsworker:/dcs/settings/DSDFilter": "dsd_filter",
    MAPPER_PATH: "mapper",
    MAPPER_V3_PATH: "mapper",
    PCM_PEAK_CONTROL_PATH: "pcm_peak_control",
    "dcsworker:/dcs/unitSettings/upsamplingMode": "upsampling",
    "dcsworker:/dcs/controls/phase": "phase",
    "dcsworker:/dcs/controls/channelSwap": "channel_swap",
    "dcsworker:/dcs/controls/balance": "balance",
    # Output
    "dcsworker:/dcs/unitSettings/outputLevel": "output_level",
    "dcsworker:/dcs/unitSettings/outputMode": "output_mode",
    "dcsworker:/dcs/unitSettings/headphoneLevel": "headphone_level",
    # Device settings
    "dcsworker:/dcs/unitSettings/syncMode": "sync_mode",
    "dcsworker:/dcs/unitSettings/bufferMode": "buffer_mode",
    "dcsworker:/dcs/unitSettings/displayBrightness": "display_brightness",
    "dcsworker:/dcs/unitSettings/displayOff": "display_off",
    "dcsworker:/dcs/unitSettings/logoIllumination": "logo_illumination",
    "dcsworker:/dcs/controls/USBClass": "usb_class",
    "dcsworker:/dcs/unitSettings/dualAES": "dual_aes",
    # Status
    "dcsworker:/dcs/inputSampleRateCurrent": "sample_rate",
    "dcsworker:/dcs/currentBitDepth": "bit_depth",
    "dcsworker:/dcs/settings/outputSampleRate": "output_sample_rate",
    "dcsworker:/information/unitStatus/temperature": "temperature",
}

# Reverse mapping for writing: friendly key -> raw path
KEY_TO_PATH = {v: k for k, v in PATH_TO_KEY.items()}

# Paths always subscribed (media player core)
CORE_SUBSCRIBE_PATHS = [
    "/player/data",
    "/player/data/playTime",
    "player:attenuation",
    "player:volume",
    "settings:/mediaPlayer/mute",
    "settings:/mediaPlayer/playMode",
    "dcsworker:/dcs/settings/inputMode",
    "dcsworker:/dcs/unitSettings/powerSleep",
]

# Map entity keys to the subscribe paths they need
ENTITY_SUBSCRIBE_PATHS: dict[str, list[str]] = {
    # Select entities
    "upsampling": ["dcsworker:/dcs/unitSettings/upsamplingMode"],
    "pcm_filter": ["dcsworker:/dcs/controls/filter"],
    "dsd_filter": ["dcsworker:/dcs/settings/DSDFilter"],
    "sync_mode": ["dcsworker:/dcs/unitSettings/syncMode"],
    "dual_aes": ["dcsworker:/dcs/unitSettings/dualAES"],
    "usb_class": ["dcsworker:/dcs/controls/USBClass"],
    "output_level": ["dcsworker:/dcs/unitSettings/outputLevel"],
    "output_mode": ["dcsworker:/dcs/unitSettings/outputMode"],
    "headphone_level": ["dcsworker:/dcs/unitSettings/headphoneLevel"],
    # Switch entities
    "buffer_mode": ["dcsworker:/dcs/unitSettings/bufferMode"],
    "display": ["dcsworker:/dcs/unitSettings/displayOff"],
    "logo_illumination": ["dcsworker:/dcs/unitSettings/logoIllumination"],
    "phase": ["dcsworker:/dcs/controls/phase"],
    "channel_swap": ["dcsworker:/dcs/controls/channelSwap"],
    # Number entities
    "display_brightness": ["dcsworker:/dcs/unitSettings/displayBrightness"],
    "balance": ["dcsworker:/dcs/controls/balance"],
    # Sensor entities
    "input_sample_rate": ["dcsworker:/dcs/inputSampleRateCurrent"],
    "bit_depth": ["dcsworker:/dcs/currentBitDepth"],
    "temperature": ["dcsworker:/information/unitStatus/temperature"],
}

PLATFORMS = ["media_player", "select", "switch", "number", "sensor"]
