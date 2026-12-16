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
