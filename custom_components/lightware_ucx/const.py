"""Constants for the Lightware UCX integration."""

DOMAIN = "lightware_ucx"
DEFAULT_NAME = "Desk KVM"

PLATFORMS = ["binary_sensor", "button", "number", "select", "sensor", "switch", "text"]

VIDEO = "/V1/MEDIA/VIDEO"
USB = "/V1/MEDIA/USB"
AUDIO = "/V1/MEDIA/AUDIO"
MGMT = "/V1/MANAGEMENT"

CONF_ADVANCED = "advanced_entities"
CONF_MODEL = "model"
CONF_OCS = "ocs_connected"

# The UCX family (user manual, "Model Comparison"). io = (USB-C in, HDMI in, HDMI out).
# "-LCC" variants (Lightware Crypto Core, FIPS 140-3) have identical IO.
MODELS: dict[str, dict] = {
    "UCX-2x1-HC30":    {"io": (1, 1, 1), "gen": 30, "usbc_w": 60,  "dante": None},
    "UCX-2x1-HC40":    {"io": (1, 1, 1), "gen": 40, "usbc_w": 100, "dante": None},
    "UCX-2x2-H30":     {"io": (0, 2, 2), "gen": 30, "usbc_w": 0,   "dante": None},
    "UCX-2x2-H40":     {"io": (0, 2, 2), "gen": 40, "usbc_w": 0,   "dante": None},
    "UCX-4x2-HC30":    {"io": (2, 2, 2), "gen": 30, "usbc_w": 60,  "dante": None},
    "UCX-4x2-HC40":    {"io": (2, 2, 2), "gen": 40, "usbc_w": 100, "dante": None},
    "UCX-4x2-HC30D":   {"io": (2, 2, 2), "gen": 30, "usbc_w": 60,  "dante": "output"},
    "UCX-4x2-HC40D":   {"io": (2, 2, 2), "gen": 40, "usbc_w": 100, "dante": "output"},
    "UCX-4x3-HC40":    {"io": (2, 2, 3), "gen": 40, "usbc_w": 100, "dante": None},
    "UCX-4x3-HC40-BD": {"io": (2, 2, 3), "gen": 40, "usbc_w": 100, "dante": "bidirectional"},
}
MODEL_CHOICES = [m for base in MODELS for m in (base, f"{base}-LCC")]


def model_base(model: str) -> str:
    return model.removesuffix("-LCC")

# Entities hidden unless "Show advanced entities" is on (matched against the
# entity key, i.e. the unique_id without the serial prefix). Anything that is
# disabled-by-default is advanced too.
ADVANCED_KEYS = [
    r"video_[IO]\d_(5v|signal_type|hdcp_mode|hdcp|hpd|lock|embedded_audio|dp_link)",
    r"video_O\d_embedded_audio_mute",
    r"usb_U\d_(dp_policy|power_role|power_reserved|vbus|max_current|power_allocated|dp_alt|lock)",
    r"usb_H1_lock", r"usb_D\d_5v",
    r"autoselect_.*", r"eth_.*", r"audio_I\d_mute", r"audio_balance",
    r"dark_mode_delay", r"dp_relink_.*", r"power_allocated", r"edid", r"ip_address", r"gpio_.*",
]

# Value the crosspoint uses for "nothing connected".
DISCONNECTED = "0"
DISCONNECTED_LABEL = "Disconnected"
