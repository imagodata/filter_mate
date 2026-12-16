# Ground, buildings and trees of a point cloud without a model: the bench

Rule written on 2026-12-16 **before** any run on the deciding tiles.

**Tiles** (LiDAR HD of IGN, 1 km2 each). Explore (A): Cerdagne, Tournefeuille, Castelnau-le-Lez, Lyon 2e. Decide (B): Luynes, Mougins,
Saint-Médard-en-Jalles for the ground and the buildings; Vénissieux, Vaulx-en-Velin for the trees. The trees need the inventory of
the Métropole de Lyon: of its tiles ranked by number of trees of 5 m or more, with a median survey of 2019 to 2023, the first of each commune
(the first for A, the two next for B).

**Two ways in.** `file`: the classes of the cloud are used. `raw`: they are all erased before anything else; only the points without a
return number (the virtual ones of IGN) are left out.

**References.** Ground: the MNT of IGN at 0.5 m. Buildings: the blocks of BD TOPO of 20 m2 or more, found at an IoU of 0.5; the class 6
of IGN read the same way is the reference method (it was corrected by hand). Trees: the inventory of the Métropole de Lyon, trees of
5 m or more, crown of 2 m or more, not planted since 2019; matched one to one with a summit; a second summit within 70 % of the radius of an
inventoried crown counts as wrong. Vegetation: the classes 3 to 5 of IGN.

**Frozen on A**: every constant of `adapters/qgis/coverage_layers/point_cloud_terrain.py` at the commit that adds this file.

**Gates on B.** An output whose gate fails is not offered for a cloud without classes.

| Output | Gate |
| --- | --- |
| Ground, raw | on each of the three tiles, median absolute error of 0.10 m or less and mean of 0.30 m or less |
| Buildings, raw | mean F1 over the three tiles of 0.60 or more, and 0.10 or less under that of the class 6 |
| Trees, file | F1 of 0.75 or more on both tiles, median height error within 1 m |
| Trees, raw | the same, and 75 % or more of the crowns on the vegetation of IGN, mean of the five tiles |

Scripts, in order: `grids.py` (PDAL, in an image of QGIS with a recent pdal: `tests/qgis_headless/install_pdal.sh`), `final.py` (the module of
the plugin on these grids, same image), `read.py` (the scores; shapely, rasterio, scipy). `common.py` and `trees.py` hold the references.

## Scores on B (2026-12-16): every gate passes

`file` keeps the classes of the cloud, `raw` erases them first.

| Ground, absolute error (m) | median, raw | mean, raw | cells over 1 m, raw | median, file | mean, file |
| --- | --- | --- | --- | --- | --- |
| Luynes | 0.024 | 0.075 | 0.6 % | 0.022 | 0.051 |
| Mougins | 0.048 | 0.155 | 2.6 % | 0.042 | 0.098 |
| Saint-Médard-en-Jalles | 0.031 | 0.121 | 2.3 % | 0.027 | 0.049 |
| Vénissieux (not in the gate) | 0.038 | **0.723** | **8.2 %** | 0.035 | 0.059 |
| Vaulx-en-Velin (not in the gate) | 0.039 | 0.081 | 0.8 % | 0.036 | 0.047 |

Vénissieux has shopping and industrial halls: 95 % of its cells over 1 m are under buildings of the class 6. SMRF takes the middle of a hall
wider than its window for ground. The gate did not hold this tile; the limit is told in the help of the algorithm.

| Buildings | F1, raw | precision, raw | recall, raw | F1, class 6 of IGN |
| --- | --- | --- | --- | --- |
| Luynes | 0.737 | 0.882 | 0.634 | 0.740 |
| Mougins | 0.693 | 0.827 | 0.596 | 0.704 |
| Saint-Médard-en-Jalles | 0.719 | 0.862 | 0.618 | 0.737 |
| **Mean of the gate** | **0.716** | | | **0.727** |
| Vénissieux | 0.630 | 0.722 | 0.559 | 0.711 |
| Vaulx-en-Velin | 0.729 | 0.796 | 0.673 | 0.619 |

| Trees | F1 | precision | recall | median height error |
| --- | --- | --- | --- | --- |
| Vénissieux, file / raw | 0.853 / 0.845 | 0.762 / 0.760 | 0.969 / 0.951 | 0.82 / 0.84 m |
| Vaulx-en-Velin, file / raw | 0.924 / 0.906 | 0.966 / 0.963 | 0.886 / 0.855 | 0.16 / 0.17 m |

Crowns on the vegetation of IGN, raw: 0.967, 0.960, 0.936, 0.830, 0.932, mean **0.925**. These are street and park trees; no reference of
this bench tells one tree from the next in a wood.

PDAL took 8 to 14 s and 0.4 GB a tile with the classes, 17 to 27 s and 2.1 to 3.9 GB without (21 to 44 million points).
The cells of the MNT of IGN are half a cell away from those of the bench (0.25 m in x and y), and are compared as they come: the errors of
the ground are a little overstated. `filtermate:terrain_buildings_trees` gives the same terrain and the same number of crowns as this bench on Luynes and Vénissieux.
