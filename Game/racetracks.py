import random


RACETRACK_SURFACES = {
    "Sapporo": {"turf", "dirt"},
    "Hakodate": {"turf", "dirt"},
    "Niigata": {"turf", "dirt"},
    "Fukushima": {"turf", "dirt"},
    "Nakayama": {"turf", "dirt"},
    "Tokyo": {"turf", "dirt"},
    "Chukyo": {"turf", "dirt"},
    "Kyoto": {"turf", "dirt"},
    "Hanshin": {"turf", "dirt"},
    "Kokura": {"turf", "dirt"},
    "Ooi": {"dirt"},
    "Kawasaki": {"dirt"},
    "Funabashi": {"dirt"},
    "Morioka": {"turf", "dirt"},
    "Longchamp": {"turf"},
    "Santa Anita Park": {"turf", "dirt"},
    "Del Mar": {"turf", "dirt"},
}

RACETRACKS = tuple(RACETRACK_SURFACES)


def racetracks_for_surface(surface):
    surface = str(surface).strip().lower()
    return tuple(
        racetrack
        for racetrack, surfaces in RACETRACK_SURFACES.items()
        if surface in surfaces
    )


def random_racetrack(surface):
    choices = racetracks_for_surface(surface)
    if not choices:
        raise ValueError("No racetracks support that surface.")
    return random.choice(choices)


def validate_racetrack(racetrack, surface):
    racetrack = str(racetrack).strip()
    if racetrack not in RACETRACK_SURFACES:
        raise ValueError("That racetrack is not available.")
    if str(surface).strip().lower() not in RACETRACK_SURFACES[racetrack]:
        raise ValueError(f"{racetrack} does not support that surface.")
    return racetrack
