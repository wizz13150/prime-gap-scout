"""Which bundled engine drives which graphics card."""

import re

# RTX 40 (8.9) runs the sm86 image: same major version, and its compiled code is identical.
# The OpenCL engine lists its cards (Radeon, Arc, GTX 10) with capability 0.0.
OPENCL = 0
ENGINES = {(0, 0): OPENCL, (7, 5): 75, (8, 6): 86, (8, 9): 86, (12, 0): 120}
ENGINE_ARCHITECTURES = tuple(sorted(set(ENGINES.values())))
SUPPORTED_CARDS = "RTX 50, RTX 40, RTX 30, RTX 20, GTX 16, GTX 10, Radeon RX and Intel Arc"

_UUID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_CUDA_CARD = re.compile("GPU-" + _UUID)
_OPENCL_CARD = re.compile("OPENCL-(?:UUID-" + _UUID + r"|PCI-[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.[0-7])")


def engine_architecture(device):
    """The architecture of the engine for this device, or None when Scout has none."""
    return ENGINES.get((device.get("cc_major"), device.get("cc_minor")))


def engine_name(architecture):
    return "opencl" if architecture == OPENCL else f"sm{architecture}"


def capability_line(device):
    """What the reports say of the card's engine."""
    if engine_architecture(device) == OPENCL:
        return "Engine: OpenCL"
    return f"CUDA capability: {device['cc_major']}.{device['cc_minor']}"


def list_column(device):
    """The engine column of --list-gpus: unchanged since 1.3.5 for the CUDA cards."""
    if engine_architecture(device) == OPENCL:
        return "OpenCL"
    return f"sm{device['cc_major']}{device['cc_minor']}"


def engine_for_capability(text):
    """The engine name from a saved compute capability such as "8.6", or None."""
    parts = re.fullmatch(r"(\d+)\.(\d+)", str(text))
    architecture = ENGINES.get((int(parts[1]), int(parts[2]))) if parts else None
    return None if architecture is None else engine_name(architecture)


def card_environment(device):
    """The variable that shows an engine this card and no other."""
    identity = str(device.get("uuid", ""))
    if engine_architecture(device) == OPENCL:
        if _OPENCL_CARD.fullmatch(identity):
            return {"SCOUT_OPENCL_CARD": identity}
    elif _CUDA_CARD.fullmatch(identity):
        return {"CUDA_VISIBLE_DEVICES": identity}
    raise RuntimeError("The engine did not provide the identity of this card; refusing ambiguous GPU selection")


def lease_name(identity):
    """The card identity as a file name: an OPENCL-PCI identity holds ':' and '.'."""
    identity = str(identity)
    return identity.replace(":", "-").replace(".", "-") if _OPENCL_CARD.fullmatch(identity) else identity


def join_inventories(answers):
    """One list from every engine: (info, devices) or the error of an engine without its driver."""
    found = [answer for answer in answers if not isinstance(answer, Exception)]
    if not any(devices for _, devices in found):
        for answer in answers:
            if isinstance(answer, Exception):
                raise answer
    listed = [card for _, devices in found for card in devices]
    opencl = {card["uuid"].removeprefix("OPENCL-UUID-").lower(): card
              for card in listed if engine_architecture(card) == OPENCL}
    # The CUDA engines also name a GTX 10 that only the OpenCL engine drives: it appears once, at its CUDA place.
    cards = []
    for card in listed:
        if engine_architecture(card) is None:
            card = opencl.get(card["uuid"].removeprefix("GPU-").lower(), card)
        if not any(card is placed for placed in cards):
            cards.append(card)
    cards = [dict(card, index=index) for index, card in enumerate(cards)]
    return dict(found[0][0] if found else {}, devices=cards), cards
