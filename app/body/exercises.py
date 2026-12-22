"""The exercises found in a typical commercial gym, for picking from a list instead of typing.

Strength exercises are logged as sets of kg and reps; cardio as minutes and,
optionally, distance. Any other name can still be logged: the list is a
convenience, not a limit.
"""

from enum import StrEnum

from app.body.workouts import BodyPart
from app.platform.schemas import StrictModel


class Kind(StrEnum):
    STRENGTH = "strength"
    CARDIO = "cardio"


class CatalogueEntry(StrictModel):
    name: str
    body_part: BodyPart
    kind: Kind
    rest_seconds: int  # between sets; 0 for cardio


_S, _C = Kind.STRENGTH, Kind.CARDIO
_P = BodyPart

_CATALOGUE = {
    _P.CHEST: [
        "Barbell bench press", "Incline barbell bench press", "Decline barbell bench press", "Dumbbell bench press",
        "Incline dumbbell press", "Decline dumbbell press", "Dumbbell fly", "Incline dumbbell fly", "Chest press machine",
        "Incline chest press machine", "Pec deck (machine fly)", "Cable crossover", "Low-to-high cable fly",
        "Smith machine bench press", "Smith machine incline press", "Push-up", "Chest dip", "Dumbbell pullover",
    ],
    _P.BACK: [
        "Deadlift", "Pull-up", "Chin-up", "Assisted pull-up machine", "Lat pulldown", "Close-grip lat pulldown",
        "Straight-arm cable pulldown", "Seated cable row", "Barbell row", "Dumbbell row (one arm)", "T-bar row",
        "Chest-supported row machine", "Seated row machine", "Rack pull", "Back extension (hyperextension)",
        "Barbell shrug", "Dumbbell shrug", "Face pull",
    ],
    _P.SHOULDERS: [
        "Barbell overhead press", "Seated dumbbell shoulder press", "Arnold press", "Shoulder press machine",
        "Smith machine shoulder press", "Dumbbell lateral raise", "Cable lateral raise", "Lateral raise machine",
        "Dumbbell front raise", "Plate front raise", "Reverse pec deck (rear delt)", "Bent-over dumbbell rear delt fly",
        "Upright row",
    ],
    _P.BICEPS: [
        "Barbell curl", "EZ-bar curl", "Dumbbell curl", "Hammer curl", "Incline dumbbell curl", "Concentration curl",
        "Preacher curl (EZ-bar)", "Preacher curl machine", "Cable curl", "Rope hammer curl", "Reverse curl",
    ],
    _P.TRICEPS: [
        "Tricep pushdown (bar)", "Tricep pushdown (rope)", "Overhead cable tricep extension", "Overhead dumbbell extension",
        "Skull crusher (EZ-bar)", "Close-grip bench press", "Tricep dip", "Assisted dip machine", "Bench dip",
        "Dumbbell kickback", "Tricep extension machine",
    ],
    _P.LEGS: [
        "Barbell back squat", "Front squat", "Goblet squat", "Smith machine squat", "Hack squat machine", "Leg press",
        "Leg extension", "Lying leg curl", "Seated leg curl", "Romanian deadlift", "Walking lunge", "Dumbbell lunge",
        "Bulgarian split squat", "Step-up", "Hip thrust", "Glute kickback machine", "Hip abduction machine",
        "Hip adduction machine", "Standing calf raise", "Seated calf raise", "Leg press calf raise",
    ],
    _P.CORE: [
        "Plank", "Crunch", "Cable crunch", "Ab crunch machine", "Hanging leg raise", "Captain's chair leg raise",
        "Lying leg raise", "Russian twist", "Ab wheel rollout", "Decline sit-up", "Cable woodchop", "Mountain climber",
    ],
}

_CARDIO = [
    "Treadmill", "Elliptical (cross trainer)", "Stationary bike",  # one treadmill entry: walk, run or incline is just speed and incline
    "Recumbent bike", "Spin bike", "Air bike", "Rowing machine", "Stair climber", "Skipping rope", "Outdoor run",
    "Outdoor walk", "Cycling (outdoor)", "Swimming",
]

# Rest between sets: 2-3 minutes after big lifts, 1-2 for arms, core and single-joint moves.
BIG_LIFT_REST, SMALL_LIFT_REST = 150, 90
_SMALL_PARTS = {_P.BICEPS, _P.TRICEPS, _P.CORE}
_SMALL_WORDS = ("fly", "pec deck", "crossover", "raise", "curl", "extension", "straight-arm", "shrug", "face pull", "kickback",
                "abduction", "adduction", "pullover")


def _rest(name: str, part: BodyPart) -> int:
    small = part in _SMALL_PARTS or any(word in name.lower() for word in _SMALL_WORDS)
    return SMALL_LIFT_REST if small else BIG_LIFT_REST


CATALOGUE: list[CatalogueEntry] = [
    *(
        CatalogueEntry(name=name, body_part=part, kind=_S, rest_seconds=_rest(name, part))
        for part, names in _CATALOGUE.items()
        for name in names
    ),
    *(CatalogueEntry(name=name, body_part=_P.CARDIO, kind=_C, rest_seconds=0) for name in _CARDIO),
]
