import os
import subprocess
from datetime import datetime, timedelta
import sys

# --- Configuration Paths ---
WPS_PATH = "/root/WRF/WPS-4.6.0/"
WRF_RUN_PATH = "/root/WRF/WRF/run/"
GFS_BASE_PATH = "/root/WRF/WPS-4.6.0/GFS_data/"

def update_namelist(file_path, replacements):
    """Updates specific lines in namelist files while preserving the rest of the content."""
    if not os.path.exists(file_path):
        print(f"ERROR: {file_path} not found.")
        sys.exit(1)
        
    with open(file_path, 'r') as f:
        lines = f.readlines()
    
    with open(file_path, 'w') as f:
        for line in lines:
            updated = False
            for key, value in replacements.items():
                if line.strip().startswith(key):
                    f.write(f" {value}\n")
                    updated = True
                    break
            if not updated:
                f.write(line)

def run_command(command, cwd):
    """Executes a command using a Login Shell to inherit environment variables (NetCDF, etc.)"""
    print(f"\n--> Executing: {command} in {cwd}")
    
    # 'bash -l -c' runs the command as a login shell, loading ~/.bashrc automatically
    full_cmd = f"bash -l -c '{command}'"
    
    process = subprocess.Popen(
        full_cmd, 
        shell=True, 
        cwd=cwd, 
        stdout=subprocess.PIPE, 
        stderr=subprocess.STDOUT, 
        text=True
    )
    
    # Stream the output to the console in real-time
    for line in process.stdout:
        print(line, end='')
    
    process.wait()
    if process.returncode != 0:
        print(f"\nERROR: Command failed with return code {process.returncode}")
        sys.exit(1)


# --- 1. User Inputs ---
start_dt = (datetime.now() - timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
duration_hrs = 84
end_dt = start_dt + timedelta(hours=duration_hrs)

#try:
#    start_str = input("Please enter start time (YYYYMMDDhhmm): ")
#    duration_hrs = int(input("Enter duration (in hours) WRF should cover: "))
    
#    start_dt = datetime.strptime(start_str, "%Y%m%d%H%M")
#    end_dt = start_dt + timedelta(hours=duration_hrs)
#except ValueError:
#    print("Invalid format. Use YYYYMMDDhhmm (e.g., 202601051200) and an integer for hours.")
#    sys.exit(1)

# --- 2. Check GFS Data Path ---
gfs_dir = os.path.join(GFS_BASE_PATH, start_dt.strftime("%Y%m%d%H"))
if not os.path.exists(gfs_dir):
    print(f"\nCRITICAL: GFS data directory not found at: {gfs_dir}")
    print("Please check your path or ensure data is downloaded.")
    sys.exit(1)

# --- 3. Update namelist.wps ---
wps_start = start_dt.strftime("%Y-%m-%d_%H:%M:%S")
wps_end = end_dt.strftime("%Y-%m-%d_%H:%M:%S")

wps_updates = {
    "start_date": f"start_date = '{wps_start}','{wps_start}',",
    "end_date":   f"end_date   = '{wps_end}','{wps_end}',"
}
update_namelist(os.path.join(WPS_PATH, "namelist.wps"), wps_updates)

# --- 4. Run WPS Steps ---
print("\n=== STARTING WPS STEPS ===")
run_command("rm -f FILE* GRIBFILE* met_em.d*", WPS_PATH)
run_command(f"./link_grib.csh {gfs_dir}/gfs*", WPS_PATH)
run_command("./ungrib.exe", WPS_PATH)
run_command("./metgrid.exe", WPS_PATH)

# --- 5. Prepare WRF Run Directory ---
print("\n=== PREPARING WRF DIRECTORY ===")
run_command("rm -f FILE* GRIBFILE* met_em.d* rsl.error* rsl.out* wrfout_d01* wrfout_d02* wrfinput*", WRF_RUN_PATH)
run_command(f"ln -sf {WPS_PATH}met_em* .", WRF_RUN_PATH)

# --- 6. Update namelist.input ---
days = duration_hrs // 24
hours = duration_hrs % 24

wrf_updates = {
    "run_days":    f"run_days                            = {days},",
    "run_hours":   f"run_hours                           = {hours},",
    "run_minutes": f"run_minutes                         = 0,",
    "run_seconds": f"run_seconds                         = 0,",
    "start_year":  f"start_year                          = {start_dt.year}, {start_dt.year},",
    "start_month": f"start_month                         = {start_dt.month:02d}, {start_dt.month:02d},",
    "start_day":   f"start_day                           = {start_dt.day:02d}, {start_dt.day:02d},",
    "start_hour":  f"start_hour                          = {start_dt.hour:02d}, {start_dt.hour:02d},",
    "end_year":    f"end_year                            = {end_dt.year}, {end_dt.year},",
    "end_month":   f"end_month                           = {end_dt.month:02d}, {end_dt.month:02d},",
    "end_day":     f"end_day                             = {end_dt.day:02d}, {end_dt.day:02d},",
    "end_hour":    f"end_hour                            = {end_dt.hour:02d}, {end_dt.hour:02d},"
}
update_namelist(os.path.join(WRF_RUN_PATH, "namelist.input"), wrf_updates)

# --- 7. Run WRF Executables ---
print("\n=== RUNNING REAL.EXE ===")
run_command("./real.exe", WRF_RUN_PATH)

print("\n=== RUNNING WRF.EXE ===")
run_command("./wrf.exe", WRF_RUN_PATH)

print("\n" + "="*30)
print("WRF MODEL RUN COMPLETED SUCCESSFULLY!")
print("="*30)
