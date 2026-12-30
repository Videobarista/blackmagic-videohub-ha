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

# Actions
SERVICE_ROUTE = "route"
SERVICE_FORCE_UNLOCK = "force_unlock"
SERVICE_REFRESH = "refresh"

ATTR_INPUT = "input"

# Discovery. A Videohub announces _blackmagic._tcp with class Videohub, like
# the other Blackmagic devices; routers built into other products (such as an
# ATEM Constellation) announce _videohub._tcp without any TXT properties.
ZEROCONF_TYPE_VIDEOHUB = "_videohub._tcp.local."

# Repair issues
ISSUE_FIRMWARE_UPDATE = "firmware_update_needed"

# A label typed on the Videohub reaches Home Assistant one block at a time;
# wait this long after the last change before renaming the entities.
LABEL_RELOAD_DELAY = 10
