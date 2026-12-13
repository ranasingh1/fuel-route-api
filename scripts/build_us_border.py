"""
Census 1:20M US outline (KML) -> data/us_border.json
https://www2.census.gov/geo/tiger/GENZ2023/kml/cb_2023_us_nation_20m.zip

    python scripts/build_us_border.py /path/to/cb_2023_us_nation_20m.kml
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "data" / "us_border.json"
NS = {"kml": "http://www.opengis.net/kml/2.2"}


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1

    tree = ET.parse(sys.argv[1])
    rings = []
    for node in tree.iterfind(".//kml:outerBoundaryIs/kml:LinearRing/kml:coordinates", NS):
        ring = []
        for triple in node.text.split():
            lng, lat, *_ = triple.split(",")
            ring.append([round(float(lng), 4), round(float(lat), 4)])
        if len(ring) >= 4:
            rings.append(ring)

    OUT.write_text(json.dumps(rings, separators=(",", ":")))
    print(f"{len(rings)} polygons, {sum(len(r) for r in rings)} points -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
