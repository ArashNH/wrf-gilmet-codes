import argparse
import xarray as xr
from wrf import latlon_coords, to_np, getvar, ALL_TIMES
import matplotlib.pyplot as plt
from cartopy import crs as ccrs
from cartopy import feature as cfeature
from cartopy.io.shapereader import Reader as ShapeReader
from shapely.ops import unary_union
import matplotlib.patheffects as path_effects
import matplotlib.colors as mcolors
from matplotlib.colors import ListedColormap, BoundaryNorm, LinearSegmentedColormap
import numpy as np
import pandas as pd
import os
import scipy.ndimage as ndimage
from PIL import Image
from matplotlib.patheffects import withStroke
from cartopy.feature import ShapelyFeature
import glob

# === Section1: IMPORTS, SETUP, CORE FUNCTIONS & STYLE DEFINITIONS ===
def expand_home_path(path):
    return os.path.expanduser(path)

def generate_variable_gif(folder_path, gif_name, duration_ms=2000):
    files = sorted(glob.glob(os.path.join(folder_path, "*.png")))
    if not files: return
    images = [Image.open(f) for f in files]
    output_gif = os.path.join(folder_path, f"{gif_name}.gif")
    images[0].save(output_gif, save_all=True, append_images=images[1:], 
                    duration=duration_ms, loop=0)
    print(f"✅ GIF Created: {output_gif}")

def label_extreme_centers(ax, data, lats, lons, var_config, lat_crop, lon_crop):
    threshold_conf = var_config.get("label_thresholds", {})
    if not threshold_conf: return
    
    mask = (lats >= lat_crop[0]) & (lats <= lat_crop[1]) & (lons >= lon_crop[0]) & (lons <= lon_crop[1])
    masked_data = np.where(mask, data, np.nan)
    plotted_points = []

    def _add_point(val, y, x, color):
        lat, lon = lats[y, x], lons[y, x]
        for py, px in plotted_points:
            if np.sqrt((y - py)**2 + (x - px)**2) < 6: return
        
        ax.text(lon, lat, f"{val:.1f}", color=color, size=7,
                weight='bold', ha='center', va='center', 
                transform=ccrs.PlateCarree(),
                path_effects=[withStroke(linewidth=1.0, foreground='white')])
        plotted_points.append((y, x))

    if 'maxima' in threshold_conf:
        conf = threshold_conf['maxima']
        local_max = ndimage.maximum_filter(masked_data, size=6)
        y_pts, x_pts = np.where((masked_data == local_max) & (masked_data >= conf.get('value', -999)))
        for y, x in zip(y_pts, x_pts):
            _add_point(data[y, x], y, x, conf.get('color', 'red'))

    if 'minima' in threshold_conf:
        conf = threshold_conf['minima']
        local_min = ndimage.minimum_filter(masked_data, size=6) 
        y_pts, x_pts = np.where((masked_data == local_min) & (masked_data <= conf.get('value', 999)))
        for y, x in zip(y_pts, x_pts):
            _add_point(data[y, x], y, x, conf.get('color', 'blue'))

def generic_plot_setup_and_save(data, lats, lons, proj, var_config, base_output_dir, 
                               valid_time_str, init_time_formatted, runtime_formatted, 
                               all_provinces, gilan_province, gil_counties, forecast_hour, lat_crop, lon_crop):
    fig = plt.figure(figsize=(10, 8))
    ax = plt.axes(projection=proj)
    
    valid_time_formatted = pd.to_datetime(valid_time_str).strftime('%a %Y%m%d %H') + "UTC"

    agency_info = "WRF | IRIMO, Gilan Provincial Office, Weather Forecasting Center"
    full_title = f"{agency_info}\n{var_config['title']} | Init: {init_time_formatted} | Valid: {valid_time_formatted}"
    
    ax.set_title(full_title, loc='center', fontsize=10, fontweight='normal', pad=10, linespacing=1.2)
    
    contour = ax.contourf(lons, lats, data, levels=var_config['levels'], 
                          cmap=var_config['cmap'], norm=var_config['norm'], 
                          transform=ccrs.PlateCarree(), extend='both')
    
    prov_feat = ShapelyFeature(all_provinces, ccrs.PlateCarree(), facecolor='none')
    gil_feat = ShapelyFeature([gilan_province], ccrs.PlateCarree(), facecolor='none')
    counties_feat = ShapelyFeature(gil_counties, ccrs.PlateCarree(), facecolor='none')

    ax.add_feature(prov_feat, edgecolor='black', linewidth=0.6, zorder=2)
    ax.add_feature(gil_feat, edgecolor='black', linewidth=1.4, zorder=3)
    ax.add_feature(counties_feat, edgecolor='gray', linewidth=0.4, linestyle=':', zorder=2)
    
    ax.set_extent([lon_crop[0], lon_crop[1], lat_crop[0], lat_crop[1]], crs=ccrs.PlateCarree())
    label_extreme_centers(ax, data, lats, lons, var_config, lat_crop, lon_crop)
    
    cbar = plt.colorbar(contour, ax=ax, orientation='vertical', pad=0.03, shrink=0.8)
    cbar.set_label(var_config['unit'])
    
    param_dir = os.path.join(base_output_dir, var_config['param_name'])
    os.makedirs(param_dir, exist_ok=True)
    
    filename = f"{var_config['param_name']}{runtime_formatted}WRFf{forecast_hour:03d}.png"
    plt.savefig(os.path.join(param_dir, filename), bbox_inches='tight', dpi=150)
    plt.close()

def setup_projection(ds):
    return ccrs.LambertConformal(
        central_longitude=ds.attrs['STAND_LON'],
        central_latitude=(ds.attrs['TRUELAT1'] + ds.attrs['TRUELAT2']) / 2.0,
        standard_parallels=(ds.attrs['TRUELAT1'], ds.attrs['TRUELAT2']))

def preprocess_shapefiles(counties_path, provinces_path):
    gil_counties = []
    all_provinces = []
    try:
        counties_shp = ShapeReader(counties_path)
        for record in counties_shp.records(): gil_counties.append(record.geometry)
        gilan_province = unary_union(gil_counties)
        provinces_shp = ShapeReader(provinces_path)
        for record in provinces_shp.records(): all_provinces.append(record.geometry)
        return all_provinces, gilan_province, gil_counties
    except Exception as e: 
        print(f"Error loading shapes: {e}")
        return [], None, []


# === Section 2: TEMPERATURE PLOTTING ===
def plot_temp_2m(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    color_nodes = [
        (-10, '#FFFFFF'), (-5,  '#D3D3D3'), (0,   '#808080'), (5,   '#DDA0DD'), 
        (10,  '#0000FF'), (15,  '#6495ED'), (20,  '#32CD32'), (25,  '#FFFF00'), 
        (30,  '#FFA500'), (35,  '#FF0000'), (40,  '#8B4513'), (45,  '#8A2BE2'), 
        (50,  '#2F4F4F'), (55,  '#000000')
    ]
    
    t2_colors = [((val + 10) / 65.0, color) for val, color in color_nodes]
    CUSTOM_T2_CMAP = LinearSegmentedColormap.from_list("CustomT2", t2_colors)
    
    T2_FILL_LEVELS = np.arange(-10, 56, 1)
    T2_CONTOUR_LEVELS = np.arange(-10, 58, 4)

    conf_t2 = {
        "title": "2m Temp", 
        "unit": "°C", 
        "label_thresholds": {
            "maxima": {"value": 15.0, "color": "red"}, 
            "minima": {"value": 20.0, "color": "blue"}
        },
        "param_name": "T2m"
    }

    out_dir_t2 = os.path.join(base_output_dir, conf_t2['param_name'])
    os.makedirs(out_dir_t2, exist_ok=True)

    total_times = len(ds_subset.Time)
    print(f"Starting {conf_t2['param_name']} frame generation ({total_times} frames)...")

    for t in range(total_times):
        print(f"  -> Processing {conf_t2['param_name']}: Forecast hour {t:03d}")
        ds_t = ds_subset.isel(Time=t)
        data = to_np(ds_t["T2"]) - 273.15
        raw_t_str = ds_t.Times.values.tobytes().decode().replace('_', ' ')
        valid_time_str = pd.to_datetime(raw_t_str).strftime('%a %Y%m%d %H') + "UTC"
        
        fig = plt.figure(figsize=(10, 8))
        ax = plt.axes(projection=cartopy_proj)

        agency_info = "WRF | IRIMO, Gilan Provincial Office, Weather Forecasting Center"
        full_title = f"{agency_info}\n{conf_t2['title']} | Init: {init_time_formatted} | Valid: {valid_time_str}"
        ax.set_title(full_title, loc='center', fontsize=10, fontweight='normal', pad=10, linespacing=1.2)
        
        norm = BoundaryNorm(T2_FILL_LEVELS, CUSTOM_T2_CMAP.N)
        contour_fill = ax.contourf(lons_np, lats_np, data, levels=T2_FILL_LEVELS, 
                                   cmap=CUSTOM_T2_CMAP, norm=norm, 
                                   transform=ccrs.PlateCarree(), extend='both')
        
        contour_lines = ax.contour(lons_np, lats_np, data, levels=T2_CONTOUR_LEVELS, 
                                   colors='red', linewidths=1.2, linestyles='dashed', 
                                   transform=ccrs.PlateCarree())
        
        contour_lines.set_path_effects([withStroke(linewidth=2.5, foreground='white')])
        labels = ax.clabel(contour_lines, inline=True, fontsize=8, fmt='%1.0f', colors='black')
        for label in labels: label.set_path_effects([withStroke(linewidth=1.5, foreground='white')])
        
        prov_feat = ShapelyFeature(all_provinces, ccrs.PlateCarree(), facecolor='none')
        gil_feat = ShapelyFeature([gilan_province], ccrs.PlateCarree(), facecolor='none')
        counties_feat = ShapelyFeature(gil_counties, ccrs.PlateCarree(), facecolor='none')

        ax.add_feature(prov_feat, edgecolor='black', linewidth=0.6, zorder=2)
        ax.add_feature(gil_feat, edgecolor='black', linewidth=1.4, zorder=3)
        ax.add_feature(counties_feat, edgecolor='gray', linewidth=0.4, linestyle=':', zorder=2)
        
        ax.set_extent([lon_crop[0], lon_crop[1], lat_crop[0], lat_crop[1]], crs=ccrs.PlateCarree())
        label_extreme_centers(ax, data, lats_np, lons_np, conf_t2, lat_crop, lon_crop)
        
        cbar = plt.colorbar(contour_fill, ax=ax, orientation='vertical', pad=0.03, shrink=0.8)
        cbar.set_label(conf_t2['unit'])
        
        filename = f"{conf_t2['param_name']}{runtime_formatted}WRFf{t:03d}.png"
        plt.savefig(os.path.join(out_dir_t2, filename), bbox_inches='tight', dpi=150)
        plt.close()
        
    print(f"Creating GIF for {conf_t2['param_name']}...")
    generate_variable_gif(out_dir_t2, "T2m_animation")
    

# === Section 3.1: 1-HOUR PRECIPITATION ===
def plot_precip_1h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_1h = {
        "title": "1-Hour Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.5, "color": "black"}},
        "param_name": "pr01"
    }

    out_dir_precip = os.path.join(base_output_dir, conf_precip_1h['param_name'])
    os.makedirs(out_dir_precip, exist_ok=True)

    total_times = len(ds_subset.Time) - 1
    print(f"Starting {conf_precip_1h['param_name']} frame generation ({total_times} frames)...")

    for t in range(1, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_1h['param_name']}: Time step {t}/{total_times}")
        current_total = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        previous_total = ds_subset.isel(Time=t-1)["RAINC"] + ds_subset.isel(Time=t-1)["RAINNC"]
        data = to_np(current_total - previous_total)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_1h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_1h['param_name']}...")
    generate_variable_gif(out_dir_precip, "pr01_animation")


# === Section 3.2: 3-HOUR PRECIPITATION ===
def plot_precip_3h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_3h = {
        "title": "3-Hour Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.5, "color": "black"}},
        "param_name": "pr03"
    }

    out_dir_3h = os.path.join(base_output_dir, conf_precip_3h['param_name'])
    os.makedirs(out_dir_3h, exist_ok=True)

    total_times = len(ds_subset.Time)-3
    print(f"Starting {conf_precip_3h['param_name']} frame generation ({total_times} frames)...")

    for t in range(3, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_3h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 3)
        precip_now = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        precip_old = ds_subset.isel(Time=t_prev)["RAINC"] + ds_subset.isel(Time=t_prev)["RAINNC"]
        data = to_np(precip_now - precip_old)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_3h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_3h['param_name']}...")
    generate_variable_gif(out_dir_3h, "pr03_animation")

# === Section 3.3: 6-HOUR PRECIPITATION ===
def plot_precip_6h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_6h = {
        "title": "6-Hour Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.5, "color": "black"}},
        "param_name": "pr06"
    }

    out_dir_6h = os.path.join(base_output_dir, conf_precip_6h['param_name'])
    os.makedirs(out_dir_6h, exist_ok=True)

    total_times = len(ds_subset.Time)-6
    print(f"Starting {conf_precip_6h['param_name']} frame generation ({total_times} frames)...")

    for t in range(6, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_6h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 6)
        precip_now = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        precip_old = ds_subset.isel(Time=t_prev)["RAINC"] + ds_subset.isel(Time=t_prev)["RAINNC"]
        data = to_np(precip_now - precip_old)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_6h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_6h['param_name']}...")
    generate_variable_gif(out_dir_6h, "pr06_animation")

# === Section 3.4: 12-HOUR PRECIPITATION ===
def plot_precip_12h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_12h = {
        "title": "12-Hour Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.5, "color": "black"}},
        "param_name": "pr12"
    }

    out_dir_12h = os.path.join(base_output_dir, conf_precip_12h['param_name'])
    os.makedirs(out_dir_12h, exist_ok=True)

    total_times = len(ds_subset.Time)-12
    print(f"Starting {conf_precip_12h['param_name']} frame generation ({total_times} frames)...")

    for t in range(12, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_12h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 12)
        precip_now = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        precip_old = ds_subset.isel(Time=t_prev)["RAINC"] + ds_subset.isel(Time=t_prev)["RAINNC"]
        data = to_np(precip_now - precip_old)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_12h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_12h['param_name']}...")
    generate_variable_gif(out_dir_12h, "pr12_animation")

# === Section 3.5: 24-HOUR PRECIPITATION ===
def plot_precip_24h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_24h = {
        "title": "24-Hour Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 1.0, "color": "black"}},
        "param_name": "pr24"
    }

    out_dir_24h = os.path.join(base_output_dir, conf_precip_24h['param_name'])
    os.makedirs(out_dir_24h, exist_ok=True)

    total_times = len(ds_subset.Time)-24
    print(f"Starting {conf_precip_24h['param_name']} frame generation ({total_times} frames)...")

    for t in range(24, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_24h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 24)
        precip_now = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        precip_old = ds_subset.isel(Time=t_prev)["RAINC"] + ds_subset.isel(Time=t_prev)["RAINNC"]
        data = to_np(precip_now - precip_old)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_24h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_24h['param_name']}...")
    generate_variable_gif(out_dir_24h, "pr24_animation")


# === Section 3.6: TOTAL ACCUMULATED PRECIPITATION ===
def plot_precip_total(ds, ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    levels_trace, levels_blue, levels_green, levels_solid, levels_extreme = [0.1, 0.2, 0.5, 1.0], [2, 3, 4, 5, 6, 7, 8, 9, 10], [12, 14, 16, 18, 20, 22], [30, 40, 50, 60, 70, 80, 90, 100], [120, 140, 160, 180, 200, 220, 240, 260]
    PRECIP_LEVELS = np.unique(np.array([0, 0.01] + levels_trace + levels_blue + levels_green + levels_solid + levels_extreme))
    precip_colors = ['#FFFFFF', '#F0F0F0', '#C0C0C0', '#909090']
    precip_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.3, 1.0, len(levels_blue))]
    precip_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 1.0, len(levels_green))]
    precip_colors += ['#FFFF00', '#FF8C00', '#FF69B4', '#800080', '#FF00FF', '#8A2BE2', '#A52A2A', '#FF0000']
    precip_colors += ['#00FFFF', '#00CED1', '#4682B4', '#000080', '#4B0082', '#8B4513', '#2F4F4F', '#000000']
    while len(precip_colors) < len(PRECIP_LEVELS) + 1: precip_colors.append('#000000')
    CUSTOM_PRECIP_CMAP = ListedColormap(precip_colors[:len(PRECIP_LEVELS)+1])

    conf_precip_total = {
        "title": "Total Accumulated Precip", "unit": "mm", 
        "cmap": CUSTOM_PRECIP_CMAP, "levels": PRECIP_LEVELS,
        "norm": BoundaryNorm(PRECIP_LEVELS, CUSTOM_PRECIP_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 1.0, "color": "black"}},
        "param_name": "pr.ac"
    }

    out_dir_total = os.path.join(base_output_dir, conf_precip_total['param_name'])
    os.makedirs(out_dir_total, exist_ok=True)

    precip_start = ds.isel(Time=0)["RAINC"] + ds.isel(Time=0)["RAINNC"]

    total_times = len(ds_subset.Time)-1
    print(f"Starting {conf_precip_total['param_name']} frame generation ({total_times} frames)...")

    for t in range(1, len(ds_subset.Time)):
        print(f"  -> Processing {conf_precip_total['param_name']}: Forecast hour {t:03d}")
        precip_now = ds_subset.isel(Time=t)["RAINC"] + ds_subset.isel(Time=t)["RAINNC"]
        data = to_np(precip_now - precip_start)
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_precip_total, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_precip_total['param_name']}...")
    generate_variable_gif(out_dir_total, "pr.ac_animation")


# === Section 4.1: 1-HOUR ACCUMULATED SNOW ===
def plot_snow_1h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_1h = {
        "title": "1-Hour Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.1, "color": "black"}},
        "param_name": "sn01"
    }

    out_dir_snow_1h = os.path.join(base_output_dir, conf_snow_1h['param_name'])
    os.makedirs(out_dir_snow_1h, exist_ok=True)

    total_times = len(ds_subset.Time) - 1
    print(f"Starting {conf_snow_1h['param_name']} frame generation ({total_times} frames)...")

    for t in range(1, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_1h['param_name']}: Forecast hour {t:03d}")
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - ds_subset.isel(Time=t-1)["SNOWNC"]) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_1h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_1h['param_name']}...")
    generate_variable_gif(out_dir_snow_1h, "sn01_animation")


# === Section 4.2: 3-HOUR ACCUMULATED SNOW ===
def plot_snow_3h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_3h = {
        "title": "3-Hour Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.2, "color": "black"}},
        "param_name": "sn03"
    }

    out_dir_snow_3h = os.path.join(base_output_dir, conf_snow_3h['param_name'])
    os.makedirs(out_dir_snow_3h, exist_ok=True)

    total_times = len(ds_subset.Time)-3
    print(f"Starting {conf_snow_3h['param_name']} frame generation ({total_times} frames)...")

    for t in range(3, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_3h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 3)
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - ds_subset.isel(Time=t_prev)["SNOWNC"]) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_3h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_3h['param_name']}...")
    generate_variable_gif(out_dir_snow_3h, "sn03_animation")

# === Section 4.3: 6-HOUR ACCUMULATED SNOW ===
def plot_snow_6h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_6h = {
        "title": "6-Hour Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.2, "color": "black"}},
        "param_name": "sn06"
    }

    out_dir_snow_6h = os.path.join(base_output_dir, conf_snow_6h['param_name'])
    os.makedirs(out_dir_snow_6h, exist_ok=True)

    total_times = len(ds_subset.Time)-6
    print(f"Starting {conf_snow_6h['param_name']} frame generation ({total_times} frames)...")

    for t in range(6, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_6h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 6)
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - ds_subset.isel(Time=t_prev)["SNOWNC"]) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_6h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_6h['param_name']}...")
    generate_variable_gif(out_dir_snow_6h, "sn06_animation")

# === Section 4.4: 12-HOUR ACCUMULATED SNOW ===
def plot_snow_12h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_12h = {
        "title": "12-Hour Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.2, "color": "black"}},
        "param_name": "sn12"
    }

    out_dir_snow_12h = os.path.join(base_output_dir, conf_snow_12h['param_name'])
    os.makedirs(out_dir_snow_12h, exist_ok=True)

    total_times = len(ds_subset.Time)-12
    print(f"Starting {conf_snow_12h['param_name']} frame generation ({total_times} frames)...")

    for t in range(12, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_12h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 12)
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - ds_subset.isel(Time=t_prev)["SNOWNC"]) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_12h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_12h['param_name']}...")
    generate_variable_gif(out_dir_snow_12h, "sn12_animation")

# === Section 4.5: 24-HOUR ACCUMULATED SNOW ===
def plot_snow_24h(ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_24h = {
        "title": "24-Hour Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 0.5, "color": "black"}},
        "param_name": "sn24"
    }

    out_dir_snow_24h = os.path.join(base_output_dir, conf_snow_24h['param_name'])
    os.makedirs(out_dir_snow_24h, exist_ok=True)

    total_times = len(ds_subset.Time)-24
    print(f"Starting {conf_snow_24h['param_name']} frame generation ({total_times} frames)...")

    for t in range(24, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_24h['param_name']}: Forecast hour {t:03d}")
        t_prev = max(0, t - 24)
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - ds_subset.isel(Time=t_prev)["SNOWNC"]) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_24h, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_24h['param_name']}...")
    generate_variable_gif(out_dir_snow_24h, "sn24_animation")


# === Section 4.6: TOTAL ACCUMULATED SNOW ===
def plot_snow_total(ds, ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop):
    snow_levels_trace, snow_levels_low, snow_levels_mid, snow_levels_high, snow_levels_extreme = [0.1, 0.2, 0.5], [1, 2, 3, 5, 7], [10, 15, 20], [25, 30, 40, 50, 60], [70, 80, 90, 100, 120, 150]
    SNOW_LEVELS = np.unique(np.array([0, 0.05] + snow_levels_trace + snow_levels_low + snow_levels_mid + snow_levels_high + snow_levels_extreme))

    snow_colors = ['#FFFFFF', '#D3D3D3', '#A9A9A9', '#808080'] 
    snow_colors += [mcolors.to_hex(plt.cm.Blues(i)) for i in np.linspace(0.4, 0.9, len(snow_levels_low))]
    snow_colors += [mcolors.to_hex(plt.cm.Greens(i)) for i in np.linspace(0.4, 0.8, len(snow_levels_mid))]
    snow_colors += ['#FFFF00', '#FFA500', '#FF8C00', '#800080', '#9932CC', '#FF0000', '#B22222', '#8B0000', '#4B0082', '#000000'] 
    while len(snow_colors) < len(SNOW_LEVELS) + 1: snow_colors.append('#000000')
    CUSTOM_SNOW_CMAP = ListedColormap(snow_colors[:len(SNOW_LEVELS)+1])

    conf_snow_total = {
        "title": "Total Accumulated Snow", "unit": "cm", 
        "cmap": CUSTOM_SNOW_CMAP, "levels": SNOW_LEVELS,
        "norm": BoundaryNorm(SNOW_LEVELS, CUSTOM_SNOW_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 1.0, "color": "black"}},
        "param_name": "sn.ac"
    }

    out_dir_snow_total = os.path.join(base_output_dir, conf_snow_total['param_name'])
    os.makedirs(out_dir_snow_total, exist_ok=True)

    snow_start_val = ds.isel(Time=0)["SNOWNC"]

    total_times = len(ds_subset.Time)-1
    print(f"Starting {conf_snow_total['param_name']} frame generation ({total_times} frames)...")

    for t in range(1, len(ds_subset.Time)):
        print(f"  -> Processing {conf_snow_total['param_name']}: Forecast hour {t:03d}")
        data = to_np(ds_subset.isel(Time=t)["SNOWNC"] - snow_start_val) / 10.0
        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        
        generic_plot_setup_and_save(data, lats_np, lons_np, cartopy_proj, conf_snow_total, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)
    print(f"Creating GIF for {conf_snow_total['param_name']}...")
    generate_variable_gif(out_dir_snow_total, "sn.ac_animation")

# === Section 5: 10M WIND & 2M RELATIVE HUMIDITY PLOTTING ===
def plot_10w2rh(ds, ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop, start_t=0):
    rh_levels = np.arange(10, 101, 5)
    cmap_rh = plt.cm.YlGnBu

    conf_10w2rh = {
        "title": "2m Relative Humidity (%) & 10m Wind (knots)",
        "unit": "%",
        "cmap": cmap_rh,
        "levels": rh_levels,
        "norm": BoundaryNorm(rh_levels, cmap_rh.N, extend='both'),
        "param_name": "10w2rh"
    }

    out_dir = os.path.join(base_output_dir, conf_10w2rh['param_name'])
    os.makedirs(out_dir, exist_ok=True)

    total_times = len(ds_subset.Time)
    print(f"Starting {conf_10w2rh['param_name']} frame generation ({total_times} frames)...")

    for t in range(total_times):
        print(f"  -> Processing {conf_10w2rh['param_name']}: Forecast hour {t:03d}")
        
        # Apply start_t offset 
        t_idx = start_t + t
        q2 = to_np(ds.isel(Time=t_idx)["Q2"])
        t2_k = to_np(ds.isel(Time=t_idx)["T2"])
        psfc = to_np(ds.isel(Time=t_idx)["PSFC"])
        
        # Calculate RH from Q2, T2, PSFC (formula: RH = e/es * 100)
        p = psfc / 100.0  # Convert Pa to hPa
        es = 6.112 * np.exp((17.67 * (t2_k - 273.15)) / ((t2_k - 273.15) + 243.5))  # hPa
        e = q2 * p / (0.378 * q2 + 0.622)  # hPa
        rh2 = np.minimum(100.0 * e / es, 100.0)  # Percent
        
        u10 = to_np(ds.isel(Time=t_idx)["U10"])
        v10 = to_np(ds.isel(Time=t_idx)["V10"])
        
        raw_t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        valid_time_str = pd.to_datetime(raw_t_str).strftime('%a %Y%m%d %H') + "UTC"

        fig = plt.figure(figsize=(10, 8))
        ax = plt.axes(projection=cartopy_proj)

        agency_info = "WRF | IRIMO, Gilan Provincial Office, Weather Forecasting Center"
        full_title = f"{agency_info}\n{conf_10w2rh['title']} | Init: {init_time_formatted} | Valid: {valid_time_str}"
        ax.set_title(full_title, loc='center', fontsize=10, fontweight='normal', pad=10, linespacing=1.2)

        contour_fill = ax.contourf(lons_np, lats_np, rh2, levels=conf_10w2rh['levels'], 
                                   cmap=conf_10w2rh['cmap'], norm=conf_10w2rh['norm'], 
                                   transform=ccrs.PlateCarree(), extend='both')

        u10_kts = u10 * 1.94384
        v10_kts = v10 * 1.94384
        barb_collection = ax.barbs(lons_np[::4, ::4], lats_np[::4, ::4], u10_kts[::4, ::4], v10_kts[::4, ::4],
                                   length=5, transform=ccrs.PlateCarree(), linewidth=0.6, color='white')
        barb_collection.set_path_effects([withStroke(linewidth=1.5, foreground='black')])

        prov_feat = ShapelyFeature(all_provinces, ccrs.PlateCarree(), facecolor='none')
        gil_feat = ShapelyFeature([gilan_province], ccrs.PlateCarree(), facecolor='none')
        counties_feat = ShapelyFeature(gil_counties, ccrs.PlateCarree(), facecolor='none')

        ax.add_feature(prov_feat, edgecolor='black', linewidth=0.6, zorder=2)
        ax.add_feature(gil_feat, edgecolor='black', linewidth=1.4, zorder=3)
        ax.add_feature(counties_feat, edgecolor='gray', linewidth=0.4, linestyle=':', zorder=2)
        ax.set_extent([lon_crop[0], lon_crop[1], lat_crop[0], lat_crop[1]], crs=ccrs.PlateCarree())

        cbar = plt.colorbar(contour_fill, ax=ax, orientation='vertical', pad=0.03, shrink=0.8)
        cbar.set_label(conf_10w2rh['unit'])

        filename = f"{conf_10w2rh['param_name']}{runtime_formatted}WRFf{t:03d}.png"
        plt.savefig(os.path.join(out_dir, filename), bbox_inches='tight', dpi=150)
        plt.close()

    print(f"Creating GIF for {conf_10w2rh['param_name']}...")
    generate_variable_gif(out_dir, "10w2rh_animation")
    
# === Section 6: CAPE PLOTTING ===
def plot_cape(ds, ds_subset, lats_np, lons_np, cartopy_proj, base_output_dir, runtime_formatted, init_time_formatted, all_provinces, gilan_province, gil_counties, lat_crop, lon_crop, start_t=0):
    cape_levels = [100, 250, 500, 750, 1000, 1250, 1500, 1750, 2000, 2500, 3000, 3500, 4000]
    CUSTOM_CAPE_CMAP = plt.cm.YlOrRd

    conf_cape = {
        "title": "Convective Available Potential Energy (CAPE)",
        "unit": "J/kg",
        "cmap": CUSTOM_CAPE_CMAP,
        "levels": cape_levels,
        "norm": BoundaryNorm(cape_levels, CUSTOM_CAPE_CMAP.N, extend='both'),
        "label_thresholds": {"maxima": {"value": 500.0, "color": "darkred"}},
        "param_name": "cape"
    }

    out_dir = os.path.join(base_output_dir, conf_cape['param_name'])
    os.makedirs(out_dir, exist_ok=True)

    total_times = len(ds_subset.Time)
    print(f"Starting {conf_cape['param_name']} frame generation ({total_times} frames)...")

    # Check if CAPE_2D exists first
    if 'CAPE_2D' not in ds.data_vars:
        print(f"  -> ERROR: CAPE_2D not found in WRF output, skipping CAPE plotting")
        print(f"     Available convective vars: {[v for v in ds.data_vars if 'CAPE' in v.upper()]}")
        return  # Exit function early
    
    for t in range(total_times):
        print(f"  -> Processing {conf_cape['param_name']}: Forecast hour {t:03d}")
        
        cape_2d = ds.isel(Time=start_t + t)["CAPE_2D"]
        cape_data = to_np(cape_2d)

        t_str = ds_subset.isel(Time=t).Times.values.tobytes().decode().replace('_', ' ')
        generic_plot_setup_and_save(cape_data, lats_np, lons_np, cartopy_proj, conf_cape, base_output_dir, 
                                    t_str, init_time_formatted, runtime_formatted, all_provinces, gilan_province, 
                                    gil_counties, t, lat_crop, lon_crop)

    print(f"Creating GIF for {conf_cape['param_name']}...")
    generate_variable_gif(out_dir, "cape_animation")
    
# === Section 7: STATION DATA CSV/EXCEL EXPORT ===
def run_station_csv_exports(ds, lats_2d, lons_2d, base_output_dir, runtime_formatted):
    STATIONS_DATA = [
        {"name": "Rasht Agri.", "town": "Rasht", "lon": 49.645, "lat": 37.2025, "elv": 24},
        {"name": "Rasht Airport", "town": "Rasht", "lon": 49.62417, "lat": 37.3225, "elv": -8.6},
        {"name": "Astara", "town": "Astara", "lon": 48.854722, "lat": 38.365, "elv": -23},
        {"name": "Astaneh", "town": "Astaneh-ye Ashrafiyeh", "lon": 49.93, "lat": 37.2899999999999, "elv": -12},
        {"name": "Em Eshagh", "town": "Shaft", "lon": 49.325, "lat": 37.05333, "elv": 997},
        {"name": "Amlash", "town": "Amlash", "lon": 50.169167, "lat": 37.09666, "elv": 34},
        {"name": "Anzali", "town": "Bandar Anzali", "lon": 49.4575, "lat": 37.479722, "elv": -27},
        {"name": "Talesh", "town": "Talesh", "lon": 48.8969439999999, "lat": 37.839167, "elv": 22},
        {"name": "Jirandeh", "town": "Rudbar", "lon": 49.801667, "lat": 36.7080559999999, "elv": 1580},
        {"name": "Khomam", "town": "Khomam", "lon": 49.6499999999999, "lat": 37.366667, "elv": -18},
        {"name": "Deylaman", "town": "Siahkal", "lon": 49.9099999999999, "lat": 36.8858329999999, "elv": 1442},
        {"name": "Rezvanshahr", "town": "Rezvanshahr", "lon": 49.1902779999999, "lat": 37.566667, "elv": -23},
        {"name": "Rudbar", "town": "Rudbar", "lon": 49.4213889999999, "lat": 36.817222, "elv": 209},
        {"name": "Rudsar", "town": "Rudsar", "lon": 50.324722, "lat": 37.1247219999999, "elv": -23},
        {"name": "Siahkal_Ezbaram", "town": "Siahkal", "lon": 49.92, "lat": 37.14, "elv": 62},
        {"name": "Siahkal", "town": "Siahkal", "lon": 49.866667, "lat": 37.1499999999999, "elv": 44},
        {"name": "Shaft", "town": "Shaft", "lon": 49.383333, "lat": 37.1499999999999, "elv": 59},
        {"name": "Somesara", "town": "Sowme'eh Sara", "lon": 49.3288889999999, "lat": 37.295278, "elv": 3},
        {"name": "Fuman", "town": "Fuman", "lon": 49.3169439999999, "lat": 37.2325, "elv": 28},
        {"name": "Kiashahr", "town": "Astaneh-ye Ashrafiyeh", "lon": 49.893611, "lat": 37.430833, "elv": -24},
        {"name": "Lahijan", "town": "Lahijan", "lon": 50.016111, "lat": 37.1944439999999, "elv": 32},
        {"name": "Langarud", "town": "Langarud", "lon": 50.1499999999999, "lat": 37.18, "elv": -22},
        {"name": "Lowshan", "town": "Rudbar", "lon": 49.52, "lat": 36.6199999999999, "elv": 342},
        {"name": "Masal", "town": "Masal", "lon": 49.1257999999999, "lat": 37.3556999999999, "elv": 62},
        {"name": "Masuleh", "town": "Fuman", "lon": 48.983333, "lat": 37.1499999999999, "elv": 1119},
        {"name": "Manjil", "town": "Rudbar", "lon": 49.409722, "lat": 36.7291669999999, "elv": 335},
        {"name": "Javaherdasht", "town": "Rudsar", "lon": 50.37, "lat": 36.89, "elv": 2016},
        {"name": "Somamoos", "town": "Rudsar", "lon": 50.38, "lat": 36.84, "elv": 3693}
    ]

    def haversine_km(lat1, lon1, lat2, lon2):
        R = 6371.0
        p1, p2 = np.radians(lat1), np.radians(lat2)
        dp, dl = np.radians(lat2 - lat1), np.radians(lon2 - lon1)
        a = np.sin(dp/2)**2 + np.cos(p1)*np.cos(p2)*np.sin(dl/2)**2
        return 2 * R * np.arcsin(np.sqrt(a))

    def get_nearest_indices(lat, lon, lats_2d, lons_2d):
        dist = (lats_2d - lat)**2 + (lons_2d - lon)**2
        return np.unravel_index(np.argmin(dist, axis=None), dist.shape)

    csv_dir = os.path.join(base_output_dir, "csv")
    excel_dir = os.path.join(base_output_dir, "excel")
    os.makedirs(csv_dir, exist_ok=True)
    os.makedirs(excel_dir, exist_ok=True)
    
    times = pd.to_datetime([t.tobytes().decode().replace('_', ' ') for t in ds.Times.values])
    time_map = {t: i for i, t in enumerate(times)}
    
    st_indices, st_labels, wrf_meta = [], [], []
    hgt = ds['HGT'].values[0] 
    for st in STATIONS_DATA:
        y, x = get_nearest_indices(st['lat'], st['lon'], lats_2d, lons_2d)
        st_indices.append((y, x))
        
        hDist = haversine_km(st['lat'], st['lon'], lats_2d[y,x], lons_2d[y,x])
        vDist = st['elv'] - hgt[y,x] 
        
        st_labels.append(f"{st['name']} ({st['lat']:.4f}, {st['lon']:.4f}, {st['elv']:.1f})")
        wrf_meta.append(f"({lats_2d[y,x]:.4f}, {lons_2d[y,x]:.4f}, {hgt[y,x]:.1f}, {hDist:.1f}, {vDist:.1f})")

    prec_total = (ds['RAINC'] + ds['RAINNC']).values
    snow_total = ds['SNOWNC'].values / 10.0 
    temp_c = (ds['T2'] - 273.15).values
    # Calculate TD2 and RH2 manually from Q2, T2, PSFC
    q2_all = to_np(ds["Q2"])
    t2_all = to_np(ds["T2"])
    psfc_all = to_np(ds["PSFC"])
    
    p_all = psfc_all / 100.0  # hPa
    es_all = 6.112 * np.exp((17.67 * (t2_all - 273.15)) / ((t2_all - 273.15) + 243.5))
    e_all = q2_all * p_all / (0.378 * q2_all + 0.622)
    rh_all = np.minimum(100.0 * e_all / es_all, 100.0)
    
    # Calculate dew point temperature from vapor pressure
    td_all = 243.5 * np.log(e_all / 6.112) / (17.67 - np.log(e_all / 6.112)) # Celsius
    u10_all = ds['U10'].values
    v10_all = ds['V10'].values
    wspd_all = np.sqrt(u10_all**2 + v10_all**2)

    def save_df(filename, columns, matrix, decimals):
        df = pd.DataFrame(matrix, columns=columns).round(decimals)
        df.insert(0, 'Station (Lat, Lon, Elv)', st_labels)
        df['Closest WRF Point (Lat, Lon, Elv, hDist_km, vDist_m)'] = wrf_meta
        df.to_csv(os.path.join(csv_dir, filename), index=False)
        print(f"✅ Exported: {filename}")

    # --- 1. Original format CSV exports ---
    p1h_cols = [t.strftime('%m/%d %H:%M') for t in times[1:]]
    p1h_matrix = [np.diff(prec_total[:, y, x]) for y, x in st_indices]
    save_df("precip_1h_mm.csv", p1h_cols, p1h_matrix, 2)

    target_hrs = [0, 3, 6, 9, 12, 15, 18, 21]
    valid_3h = [(i, time_map[t - pd.Timedelta(hours=3)]) for i, t in enumerate(times) 
                if t.hour in target_hrs and t.minute == 0 and (t - pd.Timedelta(hours=3)) in time_map]
    p3h_cols = [times[i].strftime('%m/%d %H:%M') for i, _ in valid_3h]
    p3h_matrix = [[prec_total[curr, y, x] - prec_total[prev, y, x] for curr, prev in valid_3h] for y, x in st_indices]
    save_df("precip_3h_mm.csv", p3h_cols, p3h_matrix, 2)

    target_hrs_6 = [0, 6, 12, 18]
    valid_6h = [(i, time_map[t - pd.Timedelta(hours=6)]) for i, t in enumerate(times) 
                if t.hour in target_hrs_6 and t.minute == 0 and (t - pd.Timedelta(hours=6)) in time_map]
    p6h_cols = [times[i].strftime('%m/%d %H:%M') for i, _ in valid_6h]
    p6h_matrix = [[prec_total[curr, y, x] - prec_total[prev, y, x] for curr, prev in valid_6h] for y, x in st_indices]
    save_df("precip_6h_mm.csv", p6h_cols, p6h_matrix, 2)
    
    target_hrs_12 = [0, 12]
    valid_12h = [(i, time_map[t - pd.Timedelta(hours=12)]) for i, t in enumerate(times) 
                if t.hour in target_hrs_12 and t.minute == 0 and (t - pd.Timedelta(hours=12)) in time_map]
    p12h_cols = [times[i].strftime('%m/%d %H:%M') for i, _ in valid_12h]
    p12h_matrix = [[prec_total[curr, y, x] - prec_total[prev, y, x] for curr, prev in valid_12h] for y, x in st_indices]
    save_df("precip_12h_mm.csv", p12h_cols, p12h_matrix, 2)

    idx_06 = [i for i, t in enumerate(times) if t.hour == 6 and t.minute == 0]
    bins = sorted(list(set([0] + idx_06 + [len(times)-1])))
    p24_cols = [f"{times[bins[i]].strftime('%m/%d %H')} to {times[bins[i+1]].strftime('%m/%d %H')}" for i in range(len(bins)-1)]
    p24_matrix = [[prec_total[bins[i+1], y, x] - prec_total[bins[i], y, x] for i in range(len(bins)-1)] for y, x in st_indices]
    save_df("precip_24h_mm.csv", p24_cols, p24_matrix, 2)

    total_label = f"Total ({times[0].strftime('%m/%d %H')} to {times[-1].strftime('%m/%d %H')})"
    ptot_matrix = [[prec_total[-1, y, x] - prec_total[0, y, x]] for y, x in st_indices]
    save_df("precip_total_accum_mm.csv", [total_label], ptot_matrix, 2)

    s1h_matrix = [np.diff(snow_total[:, y, x]) for y, x in st_indices]
    save_df("snow_1h_cm.csv", p1h_cols, s1h_matrix, 2)

    s3h_matrix = [[snow_total[curr, y, x] - snow_total[prev, y, x] for curr, prev in valid_3h] for y, x in st_indices]
    save_df("snow_3h_cm.csv", p3h_cols, s3h_matrix, 2)

    s6h_matrix = [[snow_total[curr, y, x] - snow_total[prev, y, x] for curr, prev in valid_6h] for y, x in st_indices]
    save_df("snow_6h_cm.csv", p6h_cols, s6h_matrix, 2)

    s12h_matrix = [[snow_total[curr, y, x] - snow_total[prev, y, x] for curr, prev in valid_12h] for y, x in st_indices]
    save_df("snow_12h_cm.csv", p12h_cols, s12h_matrix, 2)
    
    s24_matrix = [[snow_total[bins[i+1], y, x] - snow_total[bins[i], y, x] for i in range(len(bins)-1)] for y, x in st_indices]
    save_df("snow_24h_cm.csv", p24_cols, s24_matrix, 2)

    stot_matrix = [[snow_total[-1, y, x] - snow_total[0, y, x]] for y, x in st_indices]
    save_df("snow_total_accum_cm.csv", [total_label], stot_matrix, 2)

    t_cols = [t.strftime('%m/%d %H:%M') for t in times]
    t_matrix = [temp_c[:, y, x] for y, x in st_indices]
    save_df("temp_hourly_degC.csv", t_cols, t_matrix, 1)

    tmax_matrix = [[np.max(temp_c[bins[i]:bins[i+1]+1, y, x]) for i in range(len(bins)-1)] for y, x in st_indices]
    tmin_matrix = [[np.min(temp_c[bins[i]:bins[i+1]+1, y, x]) for i in range(len(bins)-1)] for y, x in st_indices]
    save_df("temp_daily_max_degC.csv", p24_cols, tmax_matrix, 1)
    save_df("temp_daily_min_degC.csv", p24_cols, tmin_matrix, 1)

    # --- 2. New 3-Hour format CSV exports (Excel directory) ---
    for t_idx in range(0, len(times), 3):
        t_prev = max(0, t_idx - 3)
        timestamp_str = times[t_idx].strftime('%Y-%m-%d %H:%M:%S')

        rows = []
        for i, st in enumerate(STATIONS_DATA):
            y, x = st_indices[i]
            
            pr03 = prec_total[t_idx, y, x] - prec_total[t_prev, y, x]
            sn03 = snow_total[t_idx, y, x] - snow_total[t_prev, y, x]

            rows.append({
                "timestamp": timestamp_str,
                "station": st["name"],
                "town": st["town"],
                "T2 (°C)": round(float(temp_c[t_idx, y, x]), 1),
                "TD (°C)": round(float(td_all[t_idx, y, x]), 1),
                "RAIN (mm)": round(float(max(0, pr03)), 2),
                "RH (%)": round(float(rh_all[t_idx, y, x]), 1),
                "SNOW (cm)": round(float(max(0, sn03)), 2),
                "U10 (m/s)": round(float(u10_all[t_idx, y, x]), 1),
                "V10 (m/s)": round(float(v10_all[t_idx, y, x]), 1),
                "WSPD (m/s)": round(float(wspd_all[t_idx, y, x]), 1),
                "lat": st["lat"],
                "lon": st["lon"]
            })

        df_new = pd.DataFrame(rows)
        cols_order = [
            "timestamp", "station", "town", "T2 (°C)", "TD (°C)", "RAIN (mm)",
            "RH (%)", "SNOW (cm)", "U10 (m/s)", "V10 (m/s)", "WSPD (m/s)", "lat", "lon"
        ]
        
        out_file = os.path.join(excel_dir, f"{runtime_formatted}WRFf{t_idx:03d}.csv")
        df_new[cols_order].to_csv(out_file, index=False)
        print(f"✅ Exported 3H Station Data: {out_file}")


# === Section 8: MAIN EXECUTION BLOCK (FOR SCRIPT AUTOMATION) ===
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Automated WRF Plotting Script")
    parser.add_argument("--plot-all", action="store_true", help="Plot ALL variables")
    parser.add_argument("--plot-T2m", action="store_true", help="Plot 2m Temperature")
    parser.add_argument("--plot-pr01", action="store_true", help="Plot 1h Precip")
    parser.add_argument("--plot-pr03", action="store_true", help="Plot 3h Precip")
    parser.add_argument("--plot-pr06", action="store_true", help="Plot 6h Precip")
    parser.add_argument("--plot-pr12", action="store_true", help="Plot 12h Precip")
    parser.add_argument("--plot-pr24", action="store_true", help="Plot 24h Precip")
    parser.add_argument("--plot-pr.ac", dest="plot_pr_ac", action="store_true", help="Plot Total Precip")
    parser.add_argument("--plot-sn01", action="store_true", help="Plot 1h Snow")
    parser.add_argument("--plot-sn03", action="store_true", help="Plot 3h Snow")
    parser.add_argument("--plot-sn06", action="store_true", help="Plot 6h Snow")
    parser.add_argument("--plot-sn12", action="store_true", help="Plot 12h Snow")
    parser.add_argument("--plot-sn24", action="store_true", help="Plot 24h Snow")
    parser.add_argument("--plot-sn.ac", dest="plot_sn_ac", action="store_true", help="Plot Total Snow")
    parser.add_argument("--plot-10w2rh", action="store_true", help="Plot 10m Wind & 2m RH")
    parser.add_argument("--plot-cape", action="store_true", help="Plot CAPE")
    parser.add_argument("--export-csv", action="store_true", help="Export Station CSVs")
    
    args = parser.parse_args()
    
    from netCDF4 import Dataset

    # --- Initialization ---
    print("Initializing Data and Geometries...")
    SHP_BASE_DIR = expand_home_path("~/wrf_project/data/")
    IRAN_PROVINCES_SHP = os.path.join(SHP_BASE_DIR, "geoBoundaries-IRN-ADM1-all/geoBoundaries-IRN-ADM1.shp")
    IRAN_COUNTIES_SHP = os.path.join(SHP_BASE_DIR, "Gilan/Gilan.shp")
    
    all_provinces, gilan_province, gil_counties = preprocess_shapefiles(IRAN_COUNTIES_SHP, IRAN_PROVINCES_SHP)

    try:
        WRF_FILE = glob.glob(expand_home_path("~/WRF/WRF/run/wrfout_d02*"))[-1]
    except IndexError:
        print("Error: Could not find WRF output file.")
        exit(1)

    ds = xr.open_dataset(WRF_FILE)
    nc_ds = Dataset(WRF_FILE)
    #print("Available variables:", list(ds.data_vars))
    
    lats_2d, lons_2d = latlon_coords(ds.isel(Time=0))
    LATS_NP, LONS_NP = to_np(lats_2d), to_np(lons_2d)
    cartopy_proj = setup_projection(ds)
    
    time_bytes_0 = ds["Times"].isel(Time=0).values
    init_dt = pd.to_datetime(time_bytes_0.tobytes().decode('utf-8-sig').replace('_', ' '))
    RUNTIME_FORMATTED = init_dt.strftime('%Y%m%d%H')
    INIT_TIME_FORMATTED = init_dt.strftime('%a %Y%m%d %H') + "UTC"
    
    BASE_PLOTS_DIR = expand_home_path("~/wrf_project/plots/")
    BASE_OUTPUT_DIR = os.path.join(BASE_PLOTS_DIR, "Gilan", RUNTIME_FORMATTED)
    
    START_T, END_T = 0, 85
    LAT_CROP, LON_CROP = [36.5, 38.5], [48.5, 50.7]
    ds_subset = ds.isel(Time=slice(START_T, END_T))
    # --- Execution Logic ---
    if args.plot_all or args.plot_T2m:
        plot_temp_2m(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_pr01:
        plot_precip_1h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_pr03:
        plot_precip_3h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)

    if args.plot_all or args.plot_pr06:
        plot_precip_6h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_pr12:
        plot_precip_12h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_pr24:
        plot_precip_24h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_pr_ac:
        plot_precip_total(ds, ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)

    if args.plot_all or args.plot_sn01:
        plot_snow_1h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_sn03:
        plot_snow_3h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)

    if args.plot_all or args.plot_sn06:
        plot_snow_6h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_sn12:
        plot_snow_12h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_sn24:
        plot_snow_24h(ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)
        
    if args.plot_all or args.plot_sn_ac:
        plot_snow_total(ds, ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP)

    if args.plot_all or args.plot_10w2rh:
        plot_10w2rh(ds, ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP, start_t=START_T)

    if args.plot_all or args.plot_cape:
        plot_cape(ds, ds_subset, LATS_NP, LONS_NP, cartopy_proj, BASE_OUTPUT_DIR, RUNTIME_FORMATTED, INIT_TIME_FORMATTED, all_provinces, gilan_province, gil_counties, LAT_CROP, LON_CROP, start_t=START_T)

    if args.plot_all or args.export_csv:
        run_station_csv_exports(ds, LATS_NP, LONS_NP, BASE_OUTPUT_DIR, RUNTIME_FORMATTED)

    print("✅ All requested tasks completed!")

    # Change these lines at the bottom of your script:
