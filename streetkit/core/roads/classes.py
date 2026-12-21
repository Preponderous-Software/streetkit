"""What each class of road looks like when its tags say nothing more: width, lane width, colours."""

ASPHALT, CONCRETE = (66, 66, 70), (186, 182, 174)
KERB_FACE = (150, 147, 140)
PAINT_WHITE, PAINT_YELLOW = (226, 226, 220), (222, 178, 36)

ROAD_WIDTHS = {"motorway": 12, "trunk": 11, "primary": 11, "secondary": 10, "tertiary": 9, "unclassified": 7,
               "residential": 7.5, "living_street": 6, "service": 4, "motorway_link": 6, "trunk_link": 6,
               "primary_link": 6, "secondary_link": 6, "tertiary_link": 6}
LANE_WIDTHS = {"motorway": 3.7, "trunk": 3.6, "primary": 3.5, "secondary": 3.4, "tertiary": 3.3,
               "motorway_link": 3.6, "trunk_link": 3.5, "primary_link": 3.4, "secondary_link": 3.3, "tertiary_link": 3.2}
DEFAULT_LANE_WIDTH = 3.0
IMPLIED_ONEWAY = {"motorway", "motorway_link"}

# Classes with lane widths are painted with centre and edge lines. Quieter streets are painted only when a lanes tag
# says someone drew lanes there; these are never painted.
UNPAINTED = {"service", "living_street", "track"}

# Heights above the terrain, in metres. Each layer sits a couple of centimetres above the one below it.
ASPHALT_LIFT = 0.12
PAINT_LIFT = 0.15
CROSSING_LIFT = 0.16
KERB_HEIGHT = 0.15
