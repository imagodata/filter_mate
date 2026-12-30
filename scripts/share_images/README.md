# Share images

Standalone HTML sources of the images in `website/img/share/`, rendered with a headless browser at the page size set in each file's CSS:

All nine cells represent documented source → target combinations, matching the home pages, the README and the sixteen use cases in English and French.

| Source | Output | Size | Use |
| --- | --- | --- | --- |
| `directions.html` | `website/img/share/directions.png` | 1200 × 630 | `og:image` of the home pages and the roadmap (link previews) |
| `directions-4x5.html` | not kept in the site (render it for a post) | 1080 × 1350 | LinkedIn post, English |
| `directions-4x5.fr.html` | `website/img/share/directions-4x5.fr.png` | 1080 × 1350 | LinkedIn post, French |

The three pages read the identity tokens of the site (`website/assets/fm-tokens.css`) and its Barlow files
(`fonts.css` points at `website/assets/fonts/`), so they name no colour and no family of their own, and a render
needs no network. The mark before the kicker is `website/assets/filtermate-icon.svg`.

Render (Edge, Chrome or a headless Chromium), from this folder of the checkout so that the relative paths resolve:

```
chrome --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --virtual-time-budget=8000 --window-size=1200,630 --screenshot=directions.png directions.html
```

From WSL with a Windows browser, copy the HTML with `fonts.css` and the three `website/assets/` files it reads to a
Windows folder that keeps the same relative paths, and pass `wslpath -w` paths to `msedge.exe`.

`linkedin_carousel.py` still writes its pages in the palette of the 5.0 posts, with fonts from Google Fonts: its
PDFs are an archive of those posts, not a page of the site. They name the MCP server, the REST API and the former
address of the site, gone since 5.2: write those lines again before a new post.

## LinkedIn scenarios (captures of the real dock)

`scripts/fm5_linkedin_shots.py` drives the dock in QGIS 4.2 on the Estavar test data and saves one full-window
capture per scenario (`ln_<n>_<slug>.png`, 1760 × 1040 at 1.5×, the map rendered off-canvas) plus the dock alone
(`-panel.png`). `linkedin_shots.example.bat` is the Windows launcher used (isolated profile, minimised window,
the checkout copied as the plugin through `FM_REPO`); `linkedin_resize.py` (run with `python-qgis.bat`) makes the
1600 px JPEG and WebP in `website/img/share/linkedin/`; `linkedin_carousel.py <folder>` writes `carousel.html`
and `carousel.fr.html` (seven 1080 × 1350 pages) that Edge prints to `filtermate5-scenarios[.fr].pdf`:

```
msedge --headless=new --disable-gpu --no-pdf-header-footer --virtual-time-budget=10000 --print-to-pdf=carousel.fr.pdf carousel.fr.html
```

| Scenario | Source → targets | Result on the test tile |
| --- | --- | --- |
| 1 `routes_batiments` | main roads (`"importance" = '4'`, 15 segments), 50 m → buildings, parcels | 39 buildings, 11 parcels |
| 2 `eglise_mnt_lidar` | the church, 50 m → DTM, LiDAR HD | clipped VRT, derived COPC |
| 3 `pente_parcelles` | DTM slope ≥ 20 % → parcels, coverage 50 % | 2 parcels |
| 4 `ndvi_parcelles` | CIR orthophoto, NDVI > 0.3 → parcels, coverage 50 % | 7 parcels |
| 5 `vegetation_routes` | LiDAR class 5, 3 m → road segments | 100 of 131 segments |
