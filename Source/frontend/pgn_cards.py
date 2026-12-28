"""Which bundled engine drives which NVIDIA card."""

import re

# RTX 40 (8.9) runs the sm86 image: same major version, and its compiled code is identical.
ENGINES = {(7, 5): 75, (8, 6): 86, (8, 9): 86, (12, 0): 120}
ENGINE_ARCHITECTURES = tuple(sorted(set(ENGINES.values())))
SUPPORTED_CARDS = "RTX 20, GTX 16, RTX 30, RTX 40 and RTX 50"


def engine_architecture(device):
    """The architecture of the engine for this device, or None when Scout has none."""
    return ENGINES.get((device.get("cc_major"), device.get("cc_minor")))


def engine_for_capability(text):
    """Same answer from a saved compute capability such as "8.6"."""
    parts = re.fullmatch(r"(\d+)\.(\d+)", str(text))
    return ENGINES.get((int(parts[1]), int(parts[2]))) if parts else None
