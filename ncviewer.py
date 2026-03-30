#!/usr/bin/env python3
"""
NCViewer - A portable NetCDF file explorer and visualizer
=========================================================
Requires: xarray, matplotlib, numpy, netCDF4 (or scipy)
Run:      python ncviewer.py
"""

import sys
import io
import os
import traceback

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np

try:
    import xarray as xr
except ImportError:
    sys.exit("Missing dependency: xarray\n  pip install xarray")

try:
    import matplotlib
    matplotlib.use("TkAgg")
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
    from matplotlib.figure import Figure
    import matplotlib.pyplot as plt
    import matplotlib.cm as mpl_cm
except ImportError:
    sys.exit("Missing dependency: matplotlib\n  pip install matplotlib")


# ─────────────────────────────────────────────────────────────────────────────
# Scrollable frame helper
# ─────────────────────────────────────────────────────────────────────────────

class ScrollableFrame(ttk.Frame):
    """A frame that can scroll its content vertically."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self._canvas = tk.Canvas(self, highlightthickness=0)
        self._scroll = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self.inner = ttk.Frame(self._canvas)

        self.inner.bind("<Configure>",
                        lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")))
        self._canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self._canvas.configure(yscrollcommand=self._scroll.set)

        self._scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self._canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self._canvas.bind("<Enter>", self._bind_mousewheel)
        self._canvas.bind("<Leave>", self._unbind_mousewheel)

    def _bind_mousewheel(self, _):
        self._canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self._canvas.bind_all("<Button-4>", self._on_mousewheel)
        self._canvas.bind_all("<Button-5>", self._on_mousewheel)

    def _unbind_mousewheel(self, _):
        self._canvas.unbind_all("<MouseWheel>")
        self._canvas.unbind_all("<Button-4>")
        self._canvas.unbind_all("<Button-5>")

    def _on_mousewheel(self, event):
        if event.num == 4:
            self._canvas.yview_scroll(-1, "units")
        elif event.num == 5:
            self._canvas.yview_scroll(1, "units")
        else:
            self._canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


# ─────────────────────────────────────────────────────────────────────────────
# Main application
# ─────────────────────────────────────────────────────────────────────────────

class NCViewer:

    CMAPS = [
        "viridis", "plasma", "inferno", "magma", "cividis",
        "RdBu_r", "coolwarm", "bwr", "seismic", "PiYG",
        "jet", "turbo", "hot", "gray", "bone",
    ]

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("NCViewer – NetCDF Explorer")
        self.root.geometry("1440x900")
        self.root.minsize(900, 640)

        # ── data state ──────────────────────────────────────────────────────
        self.ds: xr.Dataset | None = None
        self.da: xr.DataArray | None = None
        self.current_var: str | None = None
        self.dim_controls: dict = {}          # dim → {idx_var, slider, coord_label, size}
        self.console_history: list[str] = []
        self.history_index: int = 0
        self._last_console_result = None      # holds last DataArray/Dataset result

        # ── build UI ────────────────────────────────────────────────────────
        self._build_menu()
        self._build_main_layout()
        self._build_console()
        self._welcome()

    # ──────────────────────────────────────────────────────────────────────────
    # Menu
    # ──────────────────────────────────────────────────────────────────────────

    def _build_menu(self):
        mb = tk.Menu(self.root)

        fm = tk.Menu(mb, tearoff=0)
        fm.add_command(label="Open NetCDF…", command=self.open_file, accelerator="Ctrl+O")
        fm.add_command(label="Generate sample NetCDF…", command=self.generate_sample)
        fm.add_separator()
        fm.add_command(label="Exit", command=self.root.quit)
        mb.add_cascade(label="File", menu=fm)

        vm = tk.Menu(mb, tearoff=0)
        vm.add_command(label="Clear console", command=self.clear_console)
        vm.add_checkbutton(label="Auto-plot on slice", onvalue=True, offvalue=False,
                           variable=self._autoplot_var())
        mb.add_cascade(label="View", menu=vm)

        hm = tk.Menu(mb, tearoff=0)
        hm.add_command(label="Console help", command=self._show_help)
        hm.add_command(label="About", command=self._show_about)
        mb.add_cascade(label="Help", menu=hm)

        self.root.config(menu=mb)
        self.root.bind("<Control-o>", lambda _: self.open_file())

    def _autoplot_var(self):
        if not hasattr(self, "_autoplot"):
            self._autoplot = tk.BooleanVar(value=False)
        return self._autoplot

    # ──────────────────────────────────────────────────────────────────────────
    # Main layout  (left | center | right)
    # ──────────────────────────────────────────────────────────────────────────

    def _build_main_layout(self):
        # Vertical split: top = three-pane plot area, bottom = console
        self._vpane = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        self._vpane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        top = ttk.Frame(self._vpane)
        self._vpane.add(top, weight=4)

        pane = ttk.PanedWindow(top, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True)

        left = ttk.Frame(pane, width=290)
        pane.add(left, weight=1)
        self._build_left(left)

        center = ttk.Frame(pane)
        pane.add(center, weight=4)
        self._build_center(center)

        right = ttk.Frame(pane, width=270)
        pane.add(right, weight=1)
        self._build_right(right)

    # ── Left panel ───────────────────────────────────────────────────────────

    def _build_left(self, parent):
        self._file_label = ttk.Label(parent, text="No file loaded",
                                     foreground="gray", wraplength=270)
        self._file_label.pack(anchor="w", padx=6, pady=4)

        # Variables list
        vf = ttk.LabelFrame(parent, text="Variables")
        vf.pack(fill=tk.X, padx=5, pady=2)

        vs = ttk.Scrollbar(vf, orient=tk.VERTICAL)
        self._var_lb = tk.Listbox(vf, height=9, exportselection=False,
                                  activestyle="dotbox", yscrollcommand=vs.set)
        vs.configure(command=self._var_lb.yview)
        vs.pack(side=tk.RIGHT, fill=tk.Y)
        self._var_lb.pack(fill=tk.BOTH, expand=True)
        self._var_lb.bind("<<ListboxSelect>>", self._on_var_select_lb)

        # Attribute tree
        af = ttk.LabelFrame(parent, text="Attributes / Info")
        af.pack(fill=tk.BOTH, expand=True, padx=5, pady=2)

        self._attr_tree = ttk.Treeview(af, columns=("v",), show="tree headings", height=14)
        self._attr_tree.heading("#0", text="Key")
        self._attr_tree.heading("v", text="Value")
        self._attr_tree.column("#0", width=120, minwidth=80)
        self._attr_tree.column("v", width=150, minwidth=80)

        ays = ttk.Scrollbar(af, orient=tk.VERTICAL, command=self._attr_tree.yview)
        axs = ttk.Scrollbar(af, orient=tk.HORIZONTAL, command=self._attr_tree.xview)
        self._attr_tree.configure(yscrollcommand=ays.set, xscrollcommand=axs.set)
        ays.pack(side=tk.RIGHT, fill=tk.Y)
        axs.pack(side=tk.BOTTOM, fill=tk.X)
        self._attr_tree.pack(fill=tk.BOTH, expand=True)

    # ── Center panel (plot) ───────────────────────────────────────────────────

    def _build_center(self, parent):
        # Toolbar
        tb = ttk.Frame(parent)
        tb.pack(fill=tk.X, pady=2)

        ttk.Label(tb, text="Variable:").pack(side=tk.LEFT, padx=(6, 2))
        self._plot_var = tk.StringVar()
        self._var_cb = ttk.Combobox(tb, textvariable=self._plot_var,
                                    width=18, state="readonly")
        self._var_cb.pack(side=tk.LEFT, padx=2)
        self._var_cb.bind("<<ComboboxSelected>>", self._on_var_select_cb)

        ttk.Label(tb, text="Colormap:").pack(side=tk.LEFT, padx=(10, 2))
        self._cmap_var = tk.StringVar(value="viridis")
        cmap_cb = ttk.Combobox(tb, textvariable=self._cmap_var,
                               width=12, state="readonly", values=self.CMAPS)
        cmap_cb.pack(side=tk.LEFT, padx=2)

        self._autoscale_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(tb, text="2–98% scale",
                        variable=self._autoscale_var).pack(side=tk.LEFT, padx=6)

        ttk.Button(tb, text="▶  Plot",  command=self.plot_data).pack(side=tk.LEFT, padx=6)
        ttk.Button(tb, text="↺ Reset", command=self._reset_da).pack(side=tk.LEFT, padx=2)

        # Figure
        ff = ttk.Frame(parent)
        ff.pack(fill=tk.BOTH, expand=True)

        self._fig = Figure(figsize=(8, 6), tight_layout=True)
        self._ax = self._fig.add_subplot(111)
        self._ax.text(0.5, 0.5, "Open a NetCDF file to begin",
                      ha="center", va="center", transform=self._ax.transAxes,
                      color="gray", fontsize=14)

        self._canvas = FigureCanvasTkAgg(self._fig, ff)
        self._canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        NavigationToolbar2Tk(self._canvas, ff).update()

    # ── Right panel (slicing) ─────────────────────────────────────────────────

    def _build_right(self, parent):
        ttk.Label(parent, text="Dimension Slicing",
                  font=("TkDefaultFont", 10, "bold")).pack(pady=(6, 2))

        # X / Y axis selectors
        af = ttk.LabelFrame(parent, text="Plot Axes")
        af.pack(fill=tk.X, padx=5, pady=2)
        af.columnconfigure(1, weight=1)

        ttk.Label(af, text="X axis:").grid(row=0, column=0, sticky="w", padx=6, pady=2)
        self._xdim_var = tk.StringVar()
        self._xdim_cb = ttk.Combobox(af, textvariable=self._xdim_var,
                                     width=12, state="readonly")
        self._xdim_cb.grid(row=0, column=1, sticky="ew", padx=4, pady=2)

        ttk.Label(af, text="Y axis:").grid(row=1, column=0, sticky="w", padx=6, pady=2)
        self._ydim_var = tk.StringVar()
        self._ydim_cb = ttk.Combobox(af, textvariable=self._ydim_var,
                                     width=12, state="readonly")
        self._ydim_cb.grid(row=1, column=1, sticky="ew", padx=4, pady=2)

        # Scrollable area for per-dimension sliders
        sf = ttk.LabelFrame(parent, text="Fix Other Dimensions")
        sf.pack(fill=tk.BOTH, expand=True, padx=5, pady=2)

        self._slice_scroll = ScrollableFrame(sf)
        self._slice_scroll.pack(fill=tk.BOTH, expand=True)
        self._slice_inner = self._slice_scroll.inner

    # ──────────────────────────────────────────────────────────────────────────
    # Console (bottom)
    # ──────────────────────────────────────────────────────────────────────────

    def _build_console(self):
        outer = ttk.LabelFrame(
            self.root,
            text="xarray Console  [ds = Dataset,  da = current DataArray,  "
                 "orig = original unsliced variable,  np · xr · plt]"
        )
        self._vpane.add(outer, weight=1)

        # Output
        self._cout = tk.Text(
            outer, height=7, bg="#1a1a2e", fg="#e0e0e0",
            font=("Courier", 9), wrap=tk.WORD,
            state=tk.DISABLED, insertbackground="white"
        )
        cs = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=self._cout.yview)
        self._cout.configure(yscrollcommand=cs.set)
        cs.pack(side=tk.RIGHT, fill=tk.Y)
        self._cout.pack(fill=tk.X, expand=True)

        self._cout.tag_config("prompt",  foreground="#6bcb77")
        self._cout.tag_config("output",  foreground="#a8e6cf")
        self._cout.tag_config("error",   foreground="#ff6b6b")
        self._cout.tag_config("info",    foreground="#ffd93d")
        self._cout.tag_config("result",  foreground="#c0c0ff")

        # Input row
        inf = ttk.Frame(outer)
        inf.pack(fill=tk.X, pady=2)

        ttk.Label(inf, text=">>> ", font=("Courier", 10)).pack(side=tk.LEFT, padx=2)
        self._cin = ttk.Entry(inf, font=("Courier", 10))
        self._cin.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self._cin.bind("<Return>", self.execute_command)
        self._cin.bind("<Up>",    self._hist_prev)
        self._cin.bind("<Down>",  self._hist_next)

        ttk.Button(inf, text="Run",   command=self.execute_command).pack(side=tk.LEFT, padx=4)
        ttk.Button(inf, text="Clear", command=self.clear_console).pack(side=tk.LEFT, padx=2)
        ttk.Button(inf, text="Plot result",
                   command=self._plot_console_result).pack(side=tk.LEFT, padx=2)

    # ──────────────────────────────────────────────────────────────────────────
    # File operations
    # ──────────────────────────────────────────────────────────────────────────

    def open_file(self):
        path = filedialog.askopenfilename(
            title="Open NetCDF File",
            filetypes=[
                ("NetCDF files", "*.nc *.nc4 *.netcdf *.cdf *.h5 *.he5"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        self._load_file(path)

    def _load_file(self, path: str):
        try:
            # Try netcdf4 first, fall back to scipy then h5netcdf
            for engine in ("netcdf4", "scipy", "h5netcdf", None):
                try:
                    kwargs = {"engine": engine} if engine else {}
                    self.ds = xr.open_dataset(path, **kwargs)
                    break
                except Exception:
                    if engine is None:
                        raise
            self.da = None
            self.current_var = None
            name = os.path.basename(path)
            self._file_label.config(text=name, foreground="black")
            self.root.title(f"NCViewer – {name}")
            self._populate_variables()
            self._refresh_attr_tree()
            self._log(f"Loaded: {path}", "info")
            self._log(f"Dimensions: {dict(self.ds.dims)}", "output")
            self._log(f"Variables:  {list(self.ds.data_vars)}", "output")
        except Exception as exc:
            messagebox.showerror("Error loading file", str(exc))
            self._log(f"Load error: {exc}", "error")

    def generate_sample(self):
        """Create a sample NetCDF file for demonstration."""
        path = filedialog.asksaveasfilename(
            title="Save sample NetCDF as…",
            defaultextension=".nc",
            filetypes=[("NetCDF", "*.nc")],
            initialfile="sample.nc",
        )
        if not path:
            return
        try:
            import numpy as np
            lon   = np.linspace(-180, 180, 73)
            lat   = np.linspace(-90,   90, 37)
            lev   = np.array([1000, 850, 700, 500, 300, 200], dtype="float32")
            times = np.arange(12)

            lon2, lat2 = np.meshgrid(lon, lat)
            lev2 = lev[:, None, None]

            # temperature: lat/lon pattern + level lapse + seasonal
            temp = (
                280
                + 30 * np.cos(np.deg2rad(lat2))[None, None]
                - 50 * np.log(lev2 / 1000)[None]
                + 5  * np.sin(2 * np.pi * times[:, None, None, None] / 12)
            ).astype("float32")

            # precipitation
            precip = (
                3 * np.cos(np.deg2rad(2 * lat2))[None]
                * (1 + 0.5 * np.sin(2 * np.pi * times[:, None, None] / 12))
            ).clip(0).astype("float32")

            ds = xr.Dataset(
                {
                    "temperature": xr.DataArray(
                        temp,
                        dims=["time", "level", "lat", "lon"],
                        attrs={"units": "K", "long_name": "Air Temperature"},
                    ),
                    "precipitation": xr.DataArray(
                        precip,
                        dims=["time", "lat", "lon"],
                        attrs={"units": "mm/day", "long_name": "Precipitation Rate"},
                    ),
                },
                coords={
                    "lon":   xr.DataArray(lon,   dims=["lon"],   attrs={"units": "degrees_east"}),
                    "lat":   xr.DataArray(lat,   dims=["lat"],   attrs={"units": "degrees_north"}),
                    "level": xr.DataArray(lev,   dims=["level"], attrs={"units": "hPa"}),
                    "time":  xr.DataArray(times, dims=["time"],  attrs={"units": "months since Jan"}),
                },
                attrs={
                    "title":       "NCViewer sample dataset",
                    "institution": "Generated by NCViewer",
                },
            )
            ds.to_netcdf(path)
            self._log(f"Sample file saved: {path}", "info")
            self._load_file(path)
        except Exception as exc:
            messagebox.showerror("Error generating sample", str(exc))

    # ──────────────────────────────────────────────────────────────────────────
    # Variable selection
    # ──────────────────────────────────────────────────────────────────────────

    def _populate_variables(self):
        self._var_lb.delete(0, tk.END)
        if self.ds is None:
            return
        names = list(self.ds.data_vars)
        for n in names:
            self._var_lb.insert(tk.END, n)
        self._var_cb.configure(values=names)
        if names:
            self._var_lb.selection_set(0)
            self._var_cb.set(names[0])
            self._select_variable(names[0])

    def _on_var_select_lb(self, _event=None):
        sel = self._var_lb.curselection()
        if not sel:
            return
        var = self._var_lb.get(sel[0])
        self._var_cb.set(var)
        self._select_variable(var)

    def _on_var_select_cb(self, _event=None):
        self._select_variable(self._plot_var.get())

    def _select_variable(self, var: str):
        if self.ds is None or var not in self.ds.data_vars:
            return
        self.current_var = var
        self.da = self.ds[var]

        # Sync listbox
        for i, v in enumerate(self._var_lb.get(0, tk.END)):
            if v == var:
                self._var_lb.selection_clear(0, tk.END)
                self._var_lb.selection_set(i)
                break

        self._refresh_attr_tree()
        self._build_slice_controls(self.da)
        self._log(f"Variable '{var}'  dims={self.da.dims}  shape={self.da.shape}", "info")

    # ──────────────────────────────────────────────────────────────────────────
    # Attribute tree
    # ──────────────────────────────────────────────────────────────────────────

    def _refresh_attr_tree(self):
        self._attr_tree.delete(*self._attr_tree.get_children())
        if self.ds is None:
            return

        def insert(parent, key, val):
            v = str(val)
            if len(v) > 120:
                v = v[:117] + "…"
            self._attr_tree.insert(parent, "end", text=str(key), values=(v,))

        # Global attrs
        ga = self._attr_tree.insert("", "end", text="Global Attributes", open=True)
        for k, v in self.ds.attrs.items():
            insert(ga, k, v)

        # Dimensions
        di = self._attr_tree.insert("", "end", text="Dimensions", open=True)
        for k, v in self.ds.dims.items():
            insert(di, k, v)

        # Coordinates
        co = self._attr_tree.insert("", "end", text="Coordinates", open=False)
        for k, v in self.ds.coords.items():
            insert(co, k, f"{v.dims}  dtype={v.dtype}")

        # Current variable
        if self.da is not None:
            vi = self._attr_tree.insert("", "end",
                                        text=f"Variable: {self.current_var}", open=True)
            insert(vi, "dims",  self.da.dims)
            insert(vi, "shape", self.da.shape)
            insert(vi, "dtype", self.da.dtype)
            for k, v in self.da.attrs.items():
                insert(vi, k, v)

    # ──────────────────────────────────────────────────────────────────────────
    # Slice controls (right panel)
    # ──────────────────────────────────────────────────────────────────────────

    def _build_slice_controls(self, da: xr.DataArray):
        """Rebuild the per-dimension slice controls for *da*."""
        for w in self._slice_inner.winfo_children():
            w.destroy()
        self.dim_controls = {}

        dims = list(da.dims)

        self._xdim_cb.configure(values=dims)
        self._ydim_cb.configure(values=dims)

        if len(dims) >= 2:
            self._xdim_var.set(dims[-1])
            self._ydim_var.set(dims[-2])
        elif dims:
            self._xdim_var.set(dims[0])
            self._ydim_var.set("")
        else:
            self._xdim_var.set("")
            self._ydim_var.set("")

        for dim in dims:
            size = da.sizes[dim]
            frame = ttk.LabelFrame(self._slice_inner, text=f"{dim}  (n={size})")
            frame.pack(fill=tk.X, padx=3, pady=2)

            # Coordinate range hint
            if dim in da.coords:
                try:
                    c0 = da.coords[dim].values[0]
                    c1 = da.coords[dim].values[-1]
                    unit = da.coords[dim].attrs.get("units", "")
                    hint = f"[{_fmt(c0)} → {_fmt(c1)}]"
                    if unit:
                        hint += f"  {unit}"
                    ttk.Label(frame, text=hint, foreground="#555").pack(anchor="w", padx=6)
                except Exception:
                    pass

            idx_var = tk.IntVar(value=0)
            slider = ttk.Scale(frame, from_=0, to=max(0, size - 1),
                               orient=tk.HORIZONTAL, variable=idx_var)
            slider.pack(fill=tk.X, padx=6)

            bot = ttk.Frame(frame)
            bot.pack(fill=tk.X, padx=6)

            ttk.Label(bot, text="idx:").pack(side=tk.LEFT)
            spin = ttk.Spinbox(bot, from_=0, to=max(0, size - 1),
                               width=6, textvariable=idx_var)
            spin.pack(side=tk.LEFT, padx=2)

            coord_lbl = ttk.Label(bot, text="", foreground="#2255aa", width=18)
            coord_lbl.pack(side=tk.LEFT, padx=4)

            self.dim_controls[dim] = {
                "idx_var":    idx_var,
                "slider":     slider,
                "coord_label": coord_lbl,
                "size":       size,
            }

            # Callbacks
            def _update_lbl(dim=dim):
                ctrl = self.dim_controls[dim]
                idx  = ctrl["idx_var"].get()
                if dim in self.da.coords if self.da is not None else {}:
                    try:
                        val = self.da.coords[dim].values[idx]
                        ctrl["coord_label"].config(text=f"= {_fmt(val)}")
                    except Exception:
                        ctrl["coord_label"].config(text="")
                if self._autoplot.get():
                    self.plot_data()

            idx_var.trace_add("write", lambda *_, d=dim: _update_lbl(d))
            _update_lbl(dim)

    # ──────────────────────────────────────────────────────────────────────────
    # Plotting
    # ──────────────────────────────────────────────────────────────────────────

    def _reset_da(self):
        if self.current_var is None:
            self._log("No variable selected to reset.", "info")
            return
        self._select_variable(self.current_var)
        self._log(f"Reset 'da' to original ds['{self.current_var}']", "info")

    def plot_data(self):
        if self.da is None:
            messagebox.showinfo("No variable", "Please open a file and select a variable.")
            return
        try:
            self._render(self.da)
        except Exception as exc:
            self._log(f"Plot error: {exc}", "error")
            self._log(traceback.format_exc(), "error")

    def _plot_console_result(self):
        if self._last_console_result is None:
            self._log("No DataArray result to plot. Run an expression first.", "info")
            return
        if not isinstance(self._last_console_result, xr.DataArray):
            self._log("Last result is not a DataArray.", "error")
            return
        try:
            self._render(self._last_console_result)
        except Exception as exc:
            self._log(f"Plot error: {exc}", "error")

    def _render(self, da: xr.DataArray):
        xdim = self._xdim_var.get()
        ydim = self._ydim_var.get()

        # Build isel for fixed dimensions
        isel = {}
        for dim, ctrl in self.dim_controls.items():
            if dim != xdim and dim != ydim:
                isel[dim] = int(ctrl["idx_var"].get())

        sliced = da.isel(**isel) if isel else da

        self._fig.clear()
        ax = self._fig.add_subplot(111)
        ndim = sliced.ndim

        if ndim == 0:
            ax.text(0.5, 0.5, f"Scalar: {float(sliced.values):.6g}",
                    ha="center", va="center", transform=ax.transAxes, fontsize=16)

        elif ndim == 1:
            dim0 = sliced.dims[0]
            x = sliced.coords[dim0].values if dim0 in sliced.coords else np.arange(sliced.shape[0])
            ax.plot(x, sliced.values)
            ax.set_xlabel(dim0)
            units = sliced.attrs.get("units", "")
            ylabel = sliced.name or "value"
            if units:
                ylabel += f"  [{units}]"
            ax.set_ylabel(ylabel)
            ax.grid(True, alpha=0.3)

        elif ndim == 2:
            # Arrange dims so ydim is row, xdim is col
            if xdim in sliced.dims and ydim in sliced.dims:
                sliced = sliced.transpose(ydim, xdim)

            dim_y, dim_x = sliced.dims[0], sliced.dims[1]
            x = sliced.coords[dim_x].values if dim_x in sliced.coords else np.arange(sliced.shape[1])
            y = sliced.coords[dim_y].values if dim_y in sliced.coords else np.arange(sliced.shape[0])
            data = sliced.values.astype(float)

            if self._autoscale_var.get():
                finite = data[np.isfinite(data)]
                vmin, vmax = (np.percentile(finite, [2, 98]) if finite.size else (0, 1))
            else:
                vmin, vmax = np.nanmin(data), np.nanmax(data)

            im = ax.pcolormesh(x, y, data, cmap=self._cmap_var.get(),
                               vmin=vmin, vmax=vmax, shading="auto")
            units = sliced.attrs.get("units", "")
            self._fig.colorbar(im, ax=ax, label=units)
            ax.set_xlabel(dim_x)
            ax.set_ylabel(dim_y)

        else:
            self._log(
                f"Result still has {ndim} dims after slicing: {sliced.dims}.\n"
                "Fix more dimensions in the right panel, or reduce in the console first.",
                "error",
            )
            return

        # Build title
        title_parts = [sliced.name or (da.name or "?")]
        for dim, idx in isel.items():
            if da is not None and dim in da.coords:
                try:
                    val = da.coords[dim].values[idx]
                    title_parts.append(f"{dim}={_fmt(val)}")
                except Exception:
                    title_parts.append(f"{dim}[{idx}]")
            else:
                title_parts.append(f"{dim}[{idx}]")

        ax.set_title("  |  ".join(title_parts), fontsize=10)
        self._canvas.draw()

    # ──────────────────────────────────────────────────────────────────────────
    # Console execution
    # ──────────────────────────────────────────────────────────────────────────

    def execute_command(self, _event=None):
        cmd = self._cin.get().strip()
        if not cmd:
            return
        self.console_history.append(cmd)
        self.history_index = len(self.console_history)

        self._log(f">>> {cmd}", "prompt")
        self._cin.delete(0, tk.END)

        orig = (self.ds[self.current_var]
                if (self.ds is not None and self.current_var is not None)
                else None)
        ns = {
            "ds":   self.ds,
            "da":   self.da,
            "orig": orig,
            "np":   np,
            "xr":   xr,
            "plt":  plt,
        }

        old_stdout = sys.stdout
        old_stderr = sys.stderr
        sys.stdout = buf = io.StringIO()
        sys.stderr = buf

        try:
            # Try eval (expression) first
            try:
                result = eval(cmd, ns)
                captured = buf.getvalue()
                if captured:
                    self._log(captured.rstrip(), "output")
                if result is not None:
                    repr_str = repr(result)
                    short = repr_str if len(repr_str) <= 400 else repr_str[:397] + "…"
                    self._log(short, "result")

                if isinstance(result, xr.DataArray):
                    self.da = result
                    self._last_console_result = result
                    self._build_slice_controls(result)
                    self._log("↳ Result stored as 'da'. Use 'Plot result' button or plot_data().", "info")
                elif isinstance(result, xr.Dataset):
                    self.ds = result
                    self._last_console_result = None
                    self._populate_variables()
                    self._refresh_attr_tree()
                    self._log("↳ Result stored as 'ds'. Variables list updated.", "info")

            except SyntaxError:
                # Fall back to exec (statements)
                exec(cmd, ns)  # noqa: S102
                captured = buf.getvalue()
                if captured:
                    self._log(captured.rstrip(), "output")
                # Sync back mutations
                if ns.get("ds") is not self.ds and isinstance(ns["ds"], xr.Dataset):
                    self.ds = ns["ds"]
                    self._populate_variables()
                    self._refresh_attr_tree()
                if ns.get("da") is not self.da and isinstance(ns.get("da"), xr.DataArray):
                    self.da = ns["da"]
                    self._last_console_result = self.da
                    self._build_slice_controls(self.da)

        except Exception as exc:
            captured = buf.getvalue()
            if captured:
                self._log(captured.rstrip(), "output")
            self._log(f"{type(exc).__name__}: {exc}", "error")

        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr

        # Auto-refresh figure after plt commands
        try:
            self._canvas.draw_idle()
        except Exception:
            pass

    def _hist_prev(self, _event=None):
        if self.console_history and self.history_index > 0:
            self.history_index -= 1
            self._cin.delete(0, tk.END)
            self._cin.insert(0, self.console_history[self.history_index])

    def _hist_next(self, _event=None):
        if self.history_index < len(self.console_history) - 1:
            self.history_index += 1
            self._cin.delete(0, tk.END)
            self._cin.insert(0, self.console_history[self.history_index])
        else:
            self.history_index = len(self.console_history)
            self._cin.delete(0, tk.END)

    # ──────────────────────────────────────────────────────────────────────────
    # Logging helpers
    # ──────────────────────────────────────────────────────────────────────────

    def _log(self, text: str, tag: str = "output"):
        self._cout.configure(state=tk.NORMAL)
        self._cout.insert(tk.END, text + "\n", tag)
        self._cout.see(tk.END)
        self._cout.configure(state=tk.DISABLED)

    def clear_console(self):
        self._cout.configure(state=tk.NORMAL)
        self._cout.delete("1.0", tk.END)
        self._cout.configure(state=tk.DISABLED)

    def _welcome(self):
        self._log("NCViewer ready.", "info")
        self._log("• File ▸ Open NetCDF…  (or Ctrl+O) to load a file", "output")
        self._log("• File ▸ Generate sample NetCDF… to create a demo file", "output")
        self._log("• Type xarray expressions below — e.g.  da.mean('lat')", "output")
        self._log("", "output")

    # ──────────────────────────────────────────────────────────────────────────
    # Help / About
    # ──────────────────────────────────────────────────────────────────────────

    def _show_help(self):
        text = (
            "NCViewer – Console Reference\n"
            "============================\n\n"
            "Available names:\n"
            "  ds    xarray.Dataset   (the loaded file)\n"
            "  da    xarray.DataArray (current working variable)\n"
            "  orig  xarray.DataArray (original unsliced variable – read-only)\n"
            "  np    numpy\n"
            "  xr    xarray\n"
            "  plt   matplotlib.pyplot\n\n"
            "Restoring the original data:\n"
            "  Click the  ↺ Reset  button in the toolbar, or type:\n"
            "    da = orig\n\n"
            "Spatial / spectral slicing examples:\n"
            "  da.sel(lat=slice(-30, 30))\n"
            "  da.sel(lat=0, method='nearest')\n"
            "  da.isel(time=0)\n"
            "  da.isel(level=slice(0, 3))\n\n"
            "Aggregation:\n"
            "  da.mean('time')\n"
            "  da.std(['lat', 'lon'])\n"
            "  da.max()\n\n"
            "Results that are DataArrays are auto-stored in 'da'\n"
            "and the slice controls update automatically.\n"
            "Click 'Plot result' to visualise the last expression.\n\n"
            "History: use ↑ / ↓ arrow keys to cycle commands."
        )
        messagebox.showinfo("Console Help", text)

    def _show_about(self):
        messagebox.showinfo(
            "About NCViewer",
            "NCViewer – NetCDF Explorer\n\n"
            "A portable single-file app for loading, exploring\n"
            "and visualising NetCDF datasets.\n\n"
            "Built with Python · xarray · matplotlib · tkinter",
        )


# ─────────────────────────────────────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────────────────────────────────────

def _fmt(val) -> str:
    """Format a coordinate value concisely."""
    try:
        f = float(val)
        if abs(f) >= 1e4 or (abs(f) < 1e-3 and f != 0):
            return f"{f:.3e}"
        return f"{f:.4g}"
    except Exception:
        return str(val)


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def main():
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)   # crisp on HiDPI screens
    except Exception:
        pass
    app = NCViewer(root)          # noqa: F841
    root.mainloop()


if __name__ == "__main__":
    main()
