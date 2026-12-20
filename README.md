# Westlands Coverage Planning with NVIDIA Sionna RT

**Where should you put cell towers in a dense neighborhood, and how tall should they be?**
This project answers that with a computer simulation of radio signals travelling through
real buildings in Westlands, Nairobi.

![3D coverage map](westlands_3d.png)
*Simulated signal strength (green/yellow = strong) draped over real Westlands building
footprints. Red dots are the towers.*

---

## The short version

- I downloaded the outlines of **188 real buildings** in a 400 m × 400 m patch of Westlands
  from OpenStreetMap and turned them into a 3D model.
- I used **ray tracing** (NVIDIA Sionna RT) to simulate how a 3.5 GHz mobile signal
  bounces off and gets blocked by those buildings.
- I then searched for the best tower positions, one tower at a time.

**What I found**

1. **A second tower helps a lot; later towers help less.**
2. **Tower height matters a lot.** Going from 10 m to 30 m more than doubles the
   coverage in my main run.
3. **Siting matters too.** The best sites cluster in the middle of the area, while poor
   sites (near the edges, or beside tall blocks) are far worse.
4. **Absolute coverage numbers are not reliable** because most building heights are
   unknown and had to be assumed. The *comparisons* between layouts held up when I
   changed that assumption.

This is a **method demonstration**, not a validated network plan. See "Limitations".

---

## Why this is useful

Mobile networks are normally planned with field measurements and rough formulas. In a
dense city, signals are blocked and reflected by buildings in complicated ways, and the
newer, higher frequencies (5G, and likely 6G) are blocked even more easily.

Ray tracing simulates this directly: it shoots virtual rays from a tower and follows them
as they bounce around the buildings. That lets you test many tower layouts on a computer
before anyone builds anything.

---

## How it works

**Step 1: Build the 3D scene** (`build_osm_scene.py`)
- Downloads building outlines for the chosen area from OpenStreetMap.
- Extrudes each outline upward into a box with a flat roof.
- Adds a flat ground plane.
- Writes the files that Sionna loads.

**Step 2: Simulate the signal** (Sionna RT, in the notebook)
- Places a transmitter (tower) and computes a **coverage map**: the signal strength on a
  grid of points 1.5 m above the ground, which is roughly phone height.

**Step 3: Score the layout**
- The score is the **share of outdoor grid points with a good signal** (above -60 dBm).
- Points *inside* buildings are excluded, so dense areas aren't penalized for having
  buildings.

**Step 4: Search for the best layout**
- Try tower sites every 50 m across the area, skipping spots inside buildings.
- Keep the best site, then repeat to find the best *second* tower given the first, and
  so on (a "greedy" search).

### Settings used

| Setting | Value |
|---|---|
| Area | 400 m × 400 m centered on -1.2672, 36.8112 |
| Frequency | 3.5 GHz (a common 5G band) |
| Transmit power | 44 dBm per tower |
| Default tower height | 30 m |
| Antennas | Simple, same strength in every direction, vertical polarization |
| Grid resolution | 5 m cells, receivers at 1.5 m height |
| Signal paths | Direct plus up to 5 reflections, no signal through walls |
| Good signal | Above -60 dBm |
| Materials | Concrete buildings, medium-dry ground |

**dBm** is a unit of signal power. Higher (closer to zero) is stronger, so -50 dBm is
stronger than -80 dBm.

---

## Results

### The scene
| | |
|---|---|
| Buildings found | 188 (9 tiny or invalid ones skipped) |
| Heights known from OpenStreetMap | 6 (from floor counts) |
| Heights **assumed** | **182** (3 floors, about 9 m) |
| Share of the area that is outdoors | 73.8% |

### More towers

| Towers | Outdoor coverage | Best sites found |
|---|---|---|
| 1 | 70.6% | (50, 0) |
| 2 | 87.3% | adds (-150, -150) |
| 3 | [FILL IN]% | adds [FILL IN] |

Coordinates are meters from the center of the area (x = east, y = north).

![Diminishing returns](diminishing_returns.png)

The second tower added **+16.7 points**. The third added [FILL IN] points.
[FILL IN: one sentence, e.g. "so each extra tower gives less than the last."]

The top five sites for the second tower were within 1.6 points of each other, so there
is a *good region* (the west and south-west), not one magic spot.

### Tower height
Single tower at (50, 0):

| Height | Coverage (9 m skyline) | Coverage (15 m skyline) |
|---|---|---|
| 10 m | 27.9% | 26.0% |
| 20 m | 59.2% | 38.6% |
| 30 m | 70.6% | 53.1% |
| 50 m | 76.9% | 68.9% |

### Siting matters
In the first run, the best single sites scored about 70%, while the worst three scored
**26.8%, 22.0% and 11.9%**. So where you put the tower matters, even though the top
few sites are about equal.

### Sensitivity check: what if buildings are taller?
Because most heights are guesses, I rebuilt the scene with every unknown building at
5 floors (about 15 m) and ran the search again.

- The **best single site stayed in the same central zone** (four of the top five sites
  appear in both runs).
- Taller buildings **lowered the absolute coverage** (a 30 m tower at the same spot fell
  from 70.6% to 53.1%).

So I trust the *comparisons* (more height helps, a second tower helps a lot, central
sites are best) more than any single percentage.

---

## Limitations (read this before trusting any number)

1. **Most building heights are assumed.** 182 of 188 buildings had no height data.
   This changes absolute coverage a lot (see above).
2. **Buildings are simple boxes** with flat roofs. No roof shapes, trees, cars or street
   furniture.
3. **Coverage ignores interference between towers.** The score uses the strongest tower
   at each point. Real networks lose quality where towers overlap.
4. **Not validated against real measurements.** I have not compared any result with
   actual signal readings from Westlands.
5. **Signal through walls is turned off**, so this measures outdoor coverage only.
6. **Towers are added one at a time.** Optimizing all towers together might find a
   slightly better layout.
7. **The simulation is random** (rays are sampled), so differences of about 1 point are
   noise.
8. **Edge effect:** towers near the map edge would in reality also serve the area
   outside my 400 m box, which the simulation can't count.
9. **Missing buildings:** OpenStreetMap coverage is uneven, and buildings drawn as
   complex shapes with courtyards (OSM "relations") are skipped.
10. **Cost is not modeled.** A 50 m mast gives more coverage but costs much more than a
    30 m one.

---

## Run it yourself

You can run everything for free in Google Colab.

1. Open a new Colab notebook and choose **Runtime → Change runtime type → T4 GPU**.
2. Install the tools:
   ```
   !pip install sionna-rt mapbox-earcut
   ```
3. Upload `build_osm_scene.py`, then build the scene:
   ```
   !python build_osm_scene.py --lat -1.2672 --lon 36.8112 --size 400 --out westlands
   ```
   To test taller assumed buildings, add `--default-levels 5`.
4. Open `westlands_coverage_planning.ipynb` and run the cells in order.

To study a different area, change `--lat` and `--lon`. Check on openstreetmap.org first
that buildings are mapped there.

If the OpenStreetMap servers are busy, the script tries three of them and then stops.
Wait a few minutes and try again.

### Files
| File | What it is |
|---|---|
| `build_osm_scene.py` | Builds the 3D scene from OpenStreetMap |
| `westlands_coverage_planning.ipynb` | The simulation and search |
| `westlands_3d.png` | 3D picture of the best layout |
| `diminishing_returns.png` | Coverage versus number of towers |

---

## What could come next

- Compare results against real signal measurements.
- Add interference (SINR) so the score reflects call and data quality.
- Optimize all towers together instead of one at a time.
- Use real building heights from a better data source.
- Train a small AI model to predict coverage instantly, since ray tracing is slow.

---

## Credits

- **Sionna RT**, NVIDIA's open-source ray-tracing library: https://github.com/NVlabs/sionna
- **Map data: © OpenStreetMap contributors** (openstreetmap.org/copyright). Building
  outlines come from OpenStreetMap.
- Built as part of the NVIDIA 6G Developer Program.

*Author: [Kemboi]. Questions and corrections are welcome as GitHub issues.*
