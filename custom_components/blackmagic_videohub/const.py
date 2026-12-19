"""Constants for the Blackmagic Videohub integration."""

from __future__ import annotations

DOMAIN = "blackmagic_videohub"

MANUFACTURER = "Blackmagic Design"

STORAGE_VERSION = 1

# Options
CONF_MONITOR_ONLY = "monitor_only"
CONF_LOCK_SWITCHES = "lock_switches"
CONF_HIDE_DEFAULT_INPUTS = "hide_default_inputs"

DEFAULT_MONITOR_ONLY = False
DEFAULT_LOCK_SWITCHES = True
DEFAULT_HIDE_DEFAULT_INPUTS = False

# Services
SERVICE_ROUTE = "route"
SERVICE_FORCE_UNLOCK = "force_unlock"
SERVICE_REFRESH = "refresh"

ATTR_INPUT = "input"
