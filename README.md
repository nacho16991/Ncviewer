# NCViewer – NetCDF Explorer

A portable, single-file desktop app for loading, exploring, and visualising NetCDF files.
Built with Python, [xarray](https://xarray.dev), [matplotlib](https://matplotlib.org), and tkinter (no web server required).

![layout](https://via.placeholder.com/800x400?text=NCViewer+screenshot)

---

## Features

- **Load any NetCDF file** — tries `netcdf4`, `scipy`, and `h5netcdf` backends automatically
- **Attribute / metadata browser** — tree view of global attributes, dimensions, coordinates, and per-variable metadata
- **Interactive slicing**
  - Choose which dimensions to use as X and Y axes
  - Fix every other dimension with a labelled index slider (shows the actual coordinate value)
  - Optional *auto-plot on slice* mode for live updates
- **2D and 1D plots** embedded in the window with the full matplotlib navigation toolbar (pan, zoom, save)
- **Colormap picker** with 15 presets and a 2–98 % percentile autoscale option
- **xarray console** — type and execute arbitrary Python/xarray expressions inside the app:
  - `ds`, `da`, `np`, `xr`, `plt` are always in scope
  - `↑` / `↓` arrow keys cycle through command history
  - DataArray results auto-update the slice controls and can be plotted immediately
- **Built-in sample generator** — create a synthetic demo NetCDF in one click (no real data needed)

---

## Quick start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

Or individually:

```bash
pip install xarray numpy matplotlib netCDF4
```

> tkinter ships with the standard Python distribution on Windows and macOS.
> On Linux install it with your package manager if missing:
> `sudo apt install python3-tk`  /  `sudo dnf install python3-tkinter`

### 2. Run

```bash
python ncviewer.py
```

### 3. Open a file

- **File › Open NetCDF…** (or `Ctrl+O`) — browse to any `.nc` / `.nc4` / `.h5` file
- **File › Generate sample NetCDF…** — creates a synthetic 4-variable dataset and opens it immediately (great for a quick demo)

---

## Layout

```
┌─────────────────────────────────────────────────────────────────────┐
│  File   View   Help                                                 │
├──────────────┬──────────────────────────────────────┬──────────────┤
│ Variables    │  Variable ▾  Colormap ▾  [▶ Plot]    │ Plot Axes    │
│ ──────────── │                                      │  X: lon  ▾   │
│  temperature │  ┌────────────────────────────────┐  │  Y: lat  ▾   │
│  precip      │  │                                │  │              │
│  u_wind      │  │      matplotlib figure         │  │ Fix Dims     │
│  v_wind      │  │      + nav toolbar             │  │ ─────────    │
│  albedo      │  │                                │  │ time  n=24   │
│              │  └────────────────────────────────┘  │ [slider] 0   │
│ Attributes   │                                      │              │
│  Global …    │                                      │ level n=7    │
│  Dimensions  │                                      │ [slider] 0   │
│  Coords …    │                                      │              │
│  Variable …  │                                      │              │
├──────────────┴──────────────────────────────────────┴──────────────┤
│  xarray Console  [ds · da · np · xr · plt]                         │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │  > Loaded: sample.nc                                        │   │
│  │  > Variable 'temperature' dims=('time','level','lat','lon') │   │
│  └─────────────────────────────────────────────────────────────┘   │
│  >>>  da.mean('time')                          [Run] [Plot result]  │
└─────────────────────────────────────────────────────────────────────┘
```

---

## xarray Console

The console at the bottom lets you type Python/xarray expressions and see their output inline.

| Name  | What it is |
|-------|-----------|
| `ds`  | The loaded `xr.Dataset` |
| `da`  | The currently selected `xr.DataArray` |
| `np`  | NumPy |
| `xr`  | xarray |
| `plt` | `matplotlib.pyplot` |

### Example commands

```python
# Inspect
ds                               # dataset summary
da.dims                          # dimension names
da.attrs                         # variable metadata

# Spatial slicing
da.sel(lat=slice(-30, 30))       # tropical band
da.sel(lat=0, method='nearest')  # nearest grid point

# Spectral / level slicing
da.isel(level=2)                 # third pressure level
da.isel(level=slice(0, 4))       # first four levels

# Aggregation
da.mean('time')                  # time mean
da.std(['lat', 'lon'])           # spatial std

# Arithmetic
(da - da.mean('time')) / da.std('time')   # normalise

# Plot directly with xarray
da.isel(time=0, level=0).plot()
```

When an expression returns a `DataArray`, it is automatically stored as `da`, the slice controls rebuild to match its dimensions, and you can click **Plot result** to visualise it.

---

## Generating test data

```bash
python generate_test_nc.py              # writes test_data.nc
python generate_test_nc.py my_file.nc  # custom path
```

The generated file contains five variables over a global 2.5° grid, 7 pressure levels, and 24 monthly time steps:

| Variable      | Dims                         | Units   |
|---------------|------------------------------|---------|
| temperature   | time × level × lat × lon     | K       |
| precipitation | time × lat × lon             | mm/day  |
| u_wind        | time × level × lat × lon     | m/s     |
| v_wind        | time × level × lat × lon     | m/s     |
| albedo        | lat × lon                    | –       |

---

## Files

| File                  | Purpose |
|-----------------------|---------|
| `ncviewer.py`         | Main application (single file, no install needed) |
| `generate_test_nc.py` | Creates a synthetic NetCDF for testing |
| `requirements.txt`    | pip dependencies |

---

## Requirements

| Package    | Min version |
|------------|-------------|
| Python     | 3.10        |
| xarray     | 2022.6      |
| numpy      | 1.23        |
| matplotlib | 3.6         |
| netCDF4    | 1.6         |
