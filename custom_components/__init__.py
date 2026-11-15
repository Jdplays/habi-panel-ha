"""Custom components.

A regular (non-namespace) package on purpose: when Home Assistant's
loader mounts the config directory onto ``sys.path`` and imports
``custom_components`` (``homeassistant.loader._async_mount_config_dir``),
the first candidate found in the path scan wins and a regular package
never merges with other ``custom_components`` directories. This makes
discovery of the integrations in this repo deterministic even when
other ``custom_components`` packages exist elsewhere on ``sys.path``.
"""
