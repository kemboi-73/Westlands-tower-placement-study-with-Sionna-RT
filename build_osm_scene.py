"""
build_osm_scene.py
Build a Sionna RT scene (Mitsuba XML + PLY meshes) from OpenStreetMap
building footprints, with no Blender needed.

Usage (Colab):
    !pip install mapbox-earcut
    !python build_osm_scene.py --lat -1.2800 --lon 36.8170 --size 400 --out nairobi

Then in Python:
    scene = load_scene("nairobi/scene.xml")

Coordinates: (0, 0) is the centre of the area, x = east, y = north, z = up,
all in metres. Transmitter positions in Sionna use these coordinates.

Assumptions (state them in your write-up):
  * Buildings are extruded footprints with flat roofs.
  * Height comes from the OSM "height" tag, else "building:levels" x 3 m,
    else --default-levels x 3 m. The script reports how many used each.
  * All buildings are concrete, the ground is medium-dry ground.
  * Buildings that are OSM "relations" (multipolygons, e.g. with courtyards)
    are skipped; only simple "ways" are used.
"""
import argparse
import json
import math
import os
import re
import sys

import numpy as np

try:
    import mapbox_earcut as earcut
except ImportError:
    sys.exit("Missing package. Run:  pip install mapbox-earcut")

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
M_PER_DEG_LAT = 110540.0
M_PER_DEG_LON_EQ = 111320.0


def fetch_osm(south, west, north, east, cache_path):
    """Download building ways inside the box (cached to a JSON file)."""
    if os.path.exists(cache_path):
        print(f"Using cached OSM data: {cache_path}")
        with open(cache_path) as f:
            return json.load(f)
    import urllib.parse
    import urllib.request

    query = (
        f'[out:json][timeout:90];'
        f'way["building"]({south},{west},{north},{east});'
        f'out geom;'
    )
    data = urllib.parse.urlencode({"data": query}).encode()
    last_err = None
    for url in OVERPASS_URLS:
        try:
            print(f"Downloading from {url} ...")
            req = urllib.request.Request(
                url, data=data, headers={"User-Agent": "sionna-scene-builder/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                result = json.load(r)
            with open(cache_path, "w") as f:
                json.dump(result, f)
            return result
        except Exception as e:  # try the next server
            last_err = e
            print(f"  failed: {e}")
    sys.exit(f"Could not download OSM data: {last_err}")


def parse_height(tags, default_levels, level_height):
    """Return (height_m, source) where source is 'height', 'levels' or 'default'."""
    h = tags.get("height") or tags.get("building:height")
    if h:
        m = re.match(r"\s*([0-9]*\.?[0-9]+)", h)
        if m:
            val = float(m.group(1))
            if "ft" in h or "'" in h:
                val *= 0.3048
            if val > 0.5:
                return val, "height"
    lv = tags.get("building:levels")
    if lv:
        m = re.match(r"\s*([0-9]*\.?[0-9]+)", lv)
        if m and float(m.group(1)) > 0:
            return float(m.group(1)) * level_height, "levels"
    return default_levels * level_height, "default"


def signed_area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


def building_mesh(poly, height):
    """poly: (N,2) CCW footprint, no repeated last point. Returns verts, faces."""
    n = len(poly)
    bottom = np.column_stack([poly, np.zeros(n)])
    top = np.column_stack([poly, np.full(n, height)])
    verts = np.vstack([bottom, top])
    faces = []
    # Walls: CCW footprint -> outward-facing quads
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])
    # Roof (facing up)
    ring_ends = np.array([n], dtype=np.uint32)
    tri = earcut.triangulate_float64(poly.astype(np.float64), ring_ends).reshape(-1, 3)
    for a, b, c in tri:
        faces.append([n + a, n + b, n + c])
    # Floor (facing down), keeps the mesh closed
    for a, b, c in tri:
        faces.append([a, c, b])
    return verts, np.array(faces, dtype=np.int32)


def write_ply(path, verts, faces):
    """Binary little-endian PLY, the same layout Sionna's bundled scenes use."""
    verts = np.asarray(verts, dtype="<f4")
    faces = np.asarray(faces, dtype="<i4")
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(verts)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        f"element face {len(faces)}\n"
        "property list uchar int vertex_indices\n"
        "end_header\n"
    )
    face_dtype = np.dtype([("n", "u1"), ("idx", "<i4", (3,))])
    f = np.empty(len(faces), dtype=face_dtype)
    f["n"] = 3
    f["idx"] = faces
    with open(path, "wb") as fh:
        fh.write(header.encode("ascii"))
        fh.write(verts.tobytes())
        fh.write(f.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lat", type=float, required=True, help="centre latitude")
    ap.add_argument("--lon", type=float, required=True, help="centre longitude")
    ap.add_argument("--size", type=float, default=400.0, help="side length in metres")
    ap.add_argument("--out", default="osm_scene", help="output folder")
    ap.add_argument("--default-levels", type=float, default=3.0,
                    help="floors assumed when OSM has no height info")
    ap.add_argument("--level-height", type=float, default=3.0, help="metres per floor")
    ap.add_argument("--min-area", type=float, default=15.0, help="skip footprints below this (m^2)")
    ap.add_argument("--osm-json", default=None, help="use a saved Overpass JSON file instead of downloading")
    args = ap.parse_args()

    os.makedirs(os.path.join(args.out, "meshes"), exist_ok=True)

    m_per_deg_lon = M_PER_DEG_LON_EQ * math.cos(math.radians(args.lat))
    half = args.size / 2.0
    south = args.lat - half / M_PER_DEG_LAT
    north = args.lat + half / M_PER_DEG_LAT
    west = args.lon - half / m_per_deg_lon
    east = args.lon + half / m_per_deg_lon

    cache = args.osm_json or os.path.join(args.out, "osm_raw.json")
    osm = fetch_osm(south, west, north, east, cache)

    shapes = []
    src_count = {"height": 0, "levels": 0, "default": 0}
    skipped = 0
    for el in osm.get("elements", []):
        if el.get("type") != "way" or "geometry" not in el:
            continue
        pts = np.array([[(p["lon"] - args.lon) * m_per_deg_lon,
                         (p["lat"] - args.lat) * M_PER_DEG_LAT] for p in el["geometry"]])
        if len(pts) >= 2 and np.allclose(pts[0], pts[-1]):
            pts = pts[:-1]
        if len(pts) < 3:
            skipped += 1
            continue
        area = signed_area(pts)
        if abs(area) < args.min_area:
            skipped += 1
            continue
        if area < 0:
            pts = pts[::-1]
        height, src = parse_height(el.get("tags", {}), args.default_levels, args.level_height)
        try:
            verts, faces = building_mesh(pts, height)
        except Exception as e:
            print(f"  skipped way {el.get('id')}: {e}")
            skipped += 1
            continue
        src_count[src] += 1
        name = f"building_{el['id']}"
        write_ply(os.path.join(args.out, "meshes", f"{name}.ply"), verts, faces)
        shapes.append(name)

    if not shapes:
        sys.exit("No buildings found in this area. Try a different place or a larger --size.")

    # Ground plane, a little larger than the area
    g = half * 1.5
    gv = np.array([[-g, -g, 0], [g, -g, 0], [g, g, 0], [-g, g, 0]])
    gf = np.array([[0, 1, 2], [0, 2, 3]])
    write_ply(os.path.join(args.out, "meshes", "ground.ply"), gv, gf)

    xml = ['<scene version="2.1.0">', "",
           '\t<bsdf type="itu-radio-material" id="concrete">',
           '\t\t<string name="type" value="concrete"/>',
           '\t\t<float name="thickness" value="0.2"/>', "\t</bsdf>",
           '\t<bsdf type="itu-radio-material" id="dry_ground">',
           '\t\t<string name="type" value="medium_dry_ground"/>',
           '\t\t<float name="thickness" value="0.5"/>', "\t</bsdf>", ""]
    for n in shapes:
        xml += [f'\t<shape type="ply" id="mesh-{n}">',
                f'\t\t<string name="filename" value="meshes/{n}.ply"/>',
                '\t\t<boolean name="face_normals" value="true"/>',
                '\t\t<ref id="concrete" name="bsdf"/>', "\t</shape>"]
    xml += ['\t<shape type="ply" id="mesh-ground">',
            '\t\t<string name="filename" value="meshes/ground.ply"/>',
            '\t\t<boolean name="face_normals" value="true"/>',
            '\t\t<ref id="dry_ground" name="bsdf"/>', "\t</shape>", "</scene>"]
    with open(os.path.join(args.out, "scene.xml"), "w") as f:
        f.write("\n".join(xml))

    total = len(shapes)
    print("\n--- Scene built ---")
    print(f"Folder:     {args.out}/scene.xml")
    print(f"Area:       {args.size:.0f} m x {args.size:.0f} m centred on ({args.lat}, {args.lon})")
    print(f"Buildings:  {total}  (skipped {skipped} tiny/invalid)")
    print(f"Heights:    {src_count['height']} from OSM height, {src_count['levels']} from floors, "
          f"{src_count['default']} ASSUMED ({args.default_levels:g} floors)")
    if src_count["default"] > 0.7 * total:
        print("NOTE: most heights are assumed. Treat results as approximate.")


if __name__ == "__main__":
    main()
