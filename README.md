# WRF Forecast System for Gilan Province

Automated daily WRF forecast chain of the Weather Forecasting Center, Gilan Provincial Office of the Iran Meteorological Organization (IRIMO). Every night it takes the previous day's 12 UTC GFS forecast, runs a two-domain WRF simulation for 84 hours, draws maps and station tables for Gilan Province, and uploads them via FTP.

```mermaid
flowchart LR
    A["GFS 0.25°<br/>12 UTC, f000–f084"] --> B["WPS<br/>link_grib, ungrib, metgrid"]
    B --> C["real.exe"]
    C --> D["wrf.exe<br/>d01 27 km + d02 9 km"]
    D --> E["wrfplot<br/>maps, GIFs, CSV"]
    E --> F["FTP upload"]
```

**Contents:** [Model configuration](#model-configuration) · [Scripts](#scripts) · [wrfplot](#wrfplot) · [Requirements](#requirements) · [Repository layout](#repository-layout)

---

## Model configuration

| | |
|---|---|
| Model | WRF 4.6.1, WPS 4.6.0 |
| Domains | 2 nested domains: **d01 ≈ 27 km**, **d02 ≈ 9 km** |
| Projection | Lambert conformal |
| Driving data | GFS 0.25°, 1-hourly, 12 UTC cycle of the previous day |
| Forecast | 84 h, hourly output (f000–f084) |
| Products | d02, cropped to Gilan (36.5–38.5°N, 48.5–50.7°E) |

**Area.** d01 covers Iran and the surrounding region; d02 is nested over northern Iran and contains Gilan Province and the south Caspian coast. Grid dimensions and all option numbers are set in `namelist.wps` and `namelist.input`.

<p align="center">
  <img src="images/domain_map.png" width="320" alt="Map of the WRF domains: d01 (27 km) over Iran and its surroundings, d02 (9 km) nested over northern Iran">
  <br>
  <sub>Model domains on the Lambert projection (d01 = 27 km, d02 = 9 km).</sub>
</p>

### Physics

| Process | Scheme |
|---|---|
| Microphysics | **WSM6** (Hong & Lim, 2006) |
| Planetary boundary layer | **YSU** (Hong et al., 2006) |
| Cumulus | Kain–Fritsch (Kain, 2004) |
| Surface layer | Eta similarity (Janjic, 2001) |
| Land surface | Noah-MP (Niu et al., 2011) |
| Longwave radiation | RRTM (Mlawer et al., 1997) |
| Shortwave radiation | Dudhia (Dudhia, 1989) |

WSM6–YSU was chosen after comparing eight physics combinations (microphysics: WSM6, Goddard, Thompson, Morrison × PBL: YSU, MYJ) on two rainfall events; it gave the lowest overall bias, RMSE and standard-deviation error.

---

## Scripts

Helper scripts (GFS download, FTP upload) live in `scripts/` and are called by the pipeline.

### `run_pipeline.sh` — daily driver

Runs the whole chain; `set -e` stops it at the first failing step.

1. **Download GFS** – `scripts/ftpdownloader.yesterday.12.rename.v1.1.py` fetches the previous day's 12 UTC GFS 0.25° files (f000–f084) into `/root/WRF/WPS-4.6.0/GFS_data/<YYYYMMDD>12/`.
2. **Check and fall back** – if the `DONE` marker or any of the 85 files is missing, `scripts/gfsdownloader.yesterday.12.target.v1.2.sh` downloads the data from NOAA NOMADS (through `torify` when Tor is installed).
3. **Run WRF** – `run_wrf.py` (below).
4. **Plot** – `wrfplot.v2.15.py --plot-all`, using the Python of the conda environment.
5. **Upload** – `scripts/ftpuploader.yesterday.12.v2.py` and `scripts/ftp.zip.uploader.v2.py` send the day's products to the FTP server.

### `run_wrf.py` — WPS + WRF

1. Sets the run window: start = 12:00 of the previous day, length = 84 h (`duration_hrs`), and checks that `GFS_data/<YYYYMMDDHH>/` exists.
2. Rewrites `start_date` / `end_date` in `namelist.wps` for both domains.
3. Runs WPS: `link_grib.csh` → `ungrib.exe` → `metgrid.exe`.
4. Cleans the WRF run directory, links the new `met_em*` files and rewrites the run length and start/end times in `namelist.input`.
5. Runs `real.exe` and `wrf.exe`.

Every command runs in a login shell (`bash -l -c`) so the NetCDF/compiler environment is available. Output is streamed to the log, and any non-zero exit code stops the script.

### Running

```bash
bash run_pipeline.sh     # whole chain
python run_wrf.py        # WPS + WRF only (GFS files must already be in place)
```

Scheduled with cron, daily at 01:00 and killed if it runs longer than 10 h:

```text
0 1 * * * /usr/bin/timeout -k 5m 10h /root/wrf_project/notebooks/run_pipeline.sh >> /root/wrf_project/notebooks/pipeline_log.txt 2>&1
```

On the reference VM the chain takes about 5 h: GFS download ≈ 1 h, WRF (two domains, 84 h) ≈ 3 h, plotting ≈ 1 h, so products are ready around 06:00. WRF output is ≈ 1 GB for d01 and ≈ 300 MB for d02.

---

## wrfplot

`wrfplot.v2.15.py` reads the latest `wrfout_d02*` file and produces, for every forecast hour, maps cropped to Gilan Province (province and county boundaries from the shapefiles in `data/`), an animated GIF for each parameter, and station tables in CSV. Map titles show the agency, initial time and valid time. All times are UTC.

```bash
python wrfplot.v2.15.py --plot-all               # all maps + station CSVs
python wrfplot.v2.15.py --plot-T2m --plot-pr03   # selected parameters only
python wrfplot.v2.15.py --export-csv             # station tables only
```

### Output parameters

The script currently plots **15 map parameters**. Each has a `--plot-<ID>` flag.

| Group | Parameter | ID | Unit |
|---|---|---|---|
| Temperature | 2 m temperature | `T2m` | °C |
| Precipitation | 1-hour precipitation | `pr01` | mm |
| | 3-hour precipitation | `pr03` | mm |
| | 6-hour precipitation | `pr06` | mm |
| | 12-hour precipitation | `pr12` | mm |
| | 24-hour precipitation | `pr24` | mm |
| | Total accumulated precipitation | `pr.ac` | mm |
| Snow | 1-hour snow | `sn01` | cm |
| | 3-hour snow | `sn03` | cm |
| | 6-hour snow | `sn06` | cm |
| | 12-hour snow | `sn12` | cm |
| | 24-hour snow | `sn24` | cm |
| | Total accumulated snow | `sn.ac` | cm |
| Wind and humidity | 10 m wind + 2 m relative humidity | `10w2rh` | knots / % |
| Convection | CAPE | `cape` | J/kg |


### Animations

Besides the static maps, `wrfplot` builds an animated GIF for every parameter: a loop through all hourly frames of the 84-hour forecast (2 s per frame), saved as `<ID>_animation.gif`. The IDs are listed under [Output parameters](#output-parameters). Three examples:

<table>
  <tr>
    <td align="center"><b>2 m temperature</b><br><img src="images/gifs/T2m.gif" width="260" alt="Animated 2 m temperature forecast"></td>
    <td align="center"><b>accumulated precipitation</b><br><img src="images/gifs/pr_ac.gif" width="260" alt="Animated 3-hour precipitation forecast"></td>
    <td align="center"><b>10 m wind &amp; 2 m RH</b><br><img src="images/gifs/10w2rh.gif" width="260" alt="Animated 10 m wind and 2 m relative humidity forecast"></td>
  </tr>
</table>

### Parameter examples

#### 2 m temperature — `T2m`

Hourly 2 m air temperature (f000 onward). Colours every 1 °C from −10 to 55 °C, dashed red isotherms every 4 °C; local maxima (≥ 15 °C, red) and minima (≤ 20 °C, blue) are labelled.

<p align="center"><img src="images/plots/T2m.png" width="600" alt="2 m temperature map for Gilan"></p>

#### 1-hour precipitation — `pr01`

Precipitation of the last hour, from the hourly change of `RAINC + RAINNC` (convective + grid-scale), first frame f001. All precipitation maps share one 0–260 mm colour scale and label local maxima.

<p align="center"><img src="images/plots/pr01.png" width="600" alt="1-hour precipitation map for Gilan"></p>

#### 3-hour precipitation — `pr03`

Rolling 3-hour total ending at the valid time (first frame f003).

<p align="center"><img src="images/plots/pr03.png" width="600" alt="3-hour precipitation map for Gilan"></p>

#### 6-hour precipitation — `pr06`

Rolling 6-hour total (first frame f006).

<p align="center"><img src="images/plots/pr06.png" width="600" alt="6-hour precipitation map for Gilan"></p>

#### 12-hour precipitation — `pr12`

Rolling 12-hour total (first frame f012).

<p align="center"><img src="images/plots/pr12.png" width="600" alt="12-hour precipitation map for Gilan"></p>

#### 24-hour precipitation — `pr24`

Rolling 24-hour total (first frame f024).

<p align="center"><img src="images/plots/pr24.png" width="600" alt="24-hour precipitation map for Gilan"></p>

#### Total accumulated precipitation — `pr.ac`

Accumulation from the start of the run (f000) to each forecast hour.

<p align="center"><img src="images/plots/pr_ac.png" width="600" alt="Total accumulated precipitation map for Gilan"></p>

#### 1-hour snow — `sn01`

Snowfall of the last hour, from the hourly change of `SNOWNC` (accumulated grid-scale snow/ice), converted to cm with `SNOWNC / 10`. All snow maps share one colour scale up to 150 cm and label local maxima.

<p align="center"><img src="images/plots/sn01.png" width="600" alt="1-hour snow map for Gilan"></p>

#### 3-hour snow — `sn03`

Rolling 3-hour snowfall (first frame f003).

<p align="center"><img src="images/plots/sn03.png" width="600" alt="3-hour snow map for Gilan"></p>

#### 6-hour snow — `sn06`

Rolling 6-hour snowfall (first frame f006).

<p align="center"><img src="images/plots/sn06.png" width="600" alt="6-hour snow map for Gilan"></p>

#### 12-hour snow — `sn12`

Rolling 12-hour snowfall (first frame f012).

<p align="center"><img src="images/plots/sn12.png" width="600" alt="12-hour snow map for Gilan"></p>

#### 24-hour snow — `sn24`

Rolling 24-hour snowfall (first frame f024).

<p align="center"><img src="images/plots/sn24.png" width="600" alt="24-hour snow map for Gilan"></p>

#### Total accumulated snow — `sn.ac`

Snowfall accumulated from the start of the run to each forecast hour.

<p align="center"><img src="images/plots/sn_ac.png" width="600" alt="Total accumulated snow map for Gilan"></p>

#### 10 m wind and 2 m relative humidity — `10w2rh`

Filled colours show 2 m relative humidity (10–100 %), computed from `Q2`, `T2` and `PSFC`. White barbs show the 10 m wind in knots (every 4th grid point).

<p align="center"><img src="images/plots/10w2rh.png" width="600" alt="10 m wind barbs over 2 m relative humidity for Gilan"></p>

#### CAPE — `cape`

Convective available potential energy from the `CAPE_2D` field of the WRF output (100–4000 J/kg; maxima ≥ 500 J/kg labelled). The step is skipped with a message if `CAPE_2D` is not in `wrfout`.

<p align="center"><img src="images/plots/cape.png" width="600" alt="CAPE map for Gilan"></p>

### Station CSV exports

`--export-csv` (also part of `--plot-all`) extracts values for **28 Gilan stations** at the nearest d02 grid point. Each row also reports the grid point's coordinates, its height, and the horizontal (km) and vertical (m) distance to the station.

- `csv/` — one table per variable, stations as rows and times as columns: `precip_{1h,3h,6h,12h,24h}_mm.csv`, `precip_total_accum_mm.csv`, `snow_{1h,3h,6h,12h,24h}_cm.csv`, `snow_total_accum_cm.csv`, `temp_hourly_degC.csv`, `temp_daily_max_degC.csv`, `temp_daily_min_degC.csv`. The 24-hour columns and daily extremes use 06 UTC → 06 UTC windows (the first and last windows are partial).
- `excel/` — one file every 3 hours (`<YYYYMMDDHH>WRFf<NNN>.csv`) with `timestamp`, `station`, `town`, `T2`, `TD`, `RAIN` (3 h), `RH`, `SNOW` (3 h), `U10`, `V10`, `WSPD`, `lat`, `lon`.

### Output folders

```text
~/wrf_project/plots/Gilan/2026080412/        # <YYYYMMDDHH> of the initial time
├── T2m/                                      # T2m2026080412WRFf000.png … f084.png + T2m_animation.gif
├── pr01/  pr03/  pr06/  pr12/  pr24/  pr.ac/
├── sn01/  sn03/  sn06/  sn12/  sn24/  sn.ac/
├── 10w2rh/
├── cape/
├── csv/
└── excel/
```

---

## Requirements

**Model (reference system):** Rocky Linux 9.6 VM (16 vCPUs, Xeon Gold 6258R, ≈ 11 GiB RAM), WRF 4.6.1, WPS 4.6.0, NetCDF-C 4.9.2, NetCDF-Fortran 4.6.1, HDF5 1.14.6.

**Plotting:** Python 3 with `wrf-python`, `xarray`, `netCDF4`, `numpy`, `pandas`, `scipy`, `matplotlib`, `cartopy`, `shapely` and `pillow`, for example:

```bash
conda create -n wrf_env -c conda-forge wrf-python xarray netcdf4 numpy pandas scipy matplotlib cartopy shapely pillow
```

**Adapting to another machine.** The scripts use the absolute paths of the production server. Edit these first:

- `run_wrf.py` — `WPS_PATH`, `WRF_RUN_PATH`, `GFS_BASE_PATH`
- `run_pipeline.sh` — the `GFS_data` directory in `check_downloads_complete` and the plotting interpreter
- `wrfplot.v2.15.py` — `SHP_BASE_DIR` and shapefile names, the `wrfout_d02*` search path, `BASE_PLOTS_DIR`, `LAT_CROP` / `LON_CROP`, `START_T` / `END_T` and the `STATIONS_DATA` list

---

## Repository layout

```text
.
├── README.md
├── run_pipeline.sh          # daily driver: download → WRF → plots → upload
├── run_wrf.py               # WPS + WRF runner
├── wrfplot.v2.15.py         # maps, GIFs and station CSVs
├── scripts/                 # GFS download and FTP upload helpers
├── data/                    # boundary shapefiles used for the maps
├── presentation/            # project slides (Persian)
└── images/                  # pictures used in this README
    ├── domain_map.png
    ├── plots/               # one example map per parameter
    └── gifs/                # animated examples
```

## Data sources

GFS 0.25° forecasts: NOAA/NCEP. Province boundaries: [geoBoundaries](https://www.geoboundaries.org/) (Iran, ADM1). County boundaries of Gilan: local shapefile (`Gilan.shp`).
