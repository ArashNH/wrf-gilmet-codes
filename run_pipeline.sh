#!/bin/bash

# Exit immediately if any command fails. This prevents the plotter or uploader 
# from running if the GFS download or WRF run fails.
set -e

# Dynamically get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" &> /dev/null && pwd)"

echo "========================================"
echo "Starting WRF automated pipeline at $(date)"
echo "========================================"

# 1. Download GFS Data
echo ">>> Step 1 (1/3): Running FTP Downloader..."
python "$SCRIPT_DIR/scripts/ftpdownloader.yesterday.12.rename.v1.1.py"

# --- NEW: Function to check if all files up to F084 were successfully downloaded ---
check_downloads_complete() {
    local DATE_STR=$(date -d "yesterday" +"%Y%m%d")12
    local LOCAL_DIR="/root/WRF/WPS-4.6.0/GFS_data/$DATE_STR"
    
    # Check for the DONE file
    if [ ! -s "$LOCAL_DIR/DONE" ]; then
        return 1
    fi

    # Check for f000 up to f084
    for i in $(seq -f "%03g" 0 84); do
        if [ ! -s "$LOCAL_DIR/gfs.t12z.pgrb2.0p25.f$i" ]; then
            return 1
        fi
    done
    return 0
}

if check_downloads_complete; then
    echo "All files successfully downloaded via FTP. Skipping Tor and GFS downloader steps..."
else
    echo ">>> Step 1 (3/3): Running GFS Downloader Using Tor..."
    # Check if tor and torify exist on the system before trying
    if command -v tor >/dev/null 2>&1 && command -v torify >/dev/null 2>&1; then
        echo "Tor found. Restarting Tor service to ensure a fresh connection..."
        systemctl restart tor || true  
        sleep 30 
        echo "Running GFS Downloader via Torify..."
        torify bash "$SCRIPT_DIR/scripts/gfsdownloader.yesterday.12.target.v1.2.sh"
        echo "Stopping Tor service..."
        systemctl stop tor || true
    else
        echo "Tor is not installed or not in PATH. Skipping Tor pipeline step."
    fi

    # --- NEW: Second check after Tor step ---
#    if check_downloads_complete; then
#        echo "All files successfully downloaded via Tor. Skipping regular GFS downloader..."
#    else
#        echo ">>> Step 1 (2/3): Running GFS Downloader..."
#        bash "$SCRIPT_DIR/gfsdownloader.yesterday.12.target.v1.2.sh"
#    fi
fi

# 2. Run WRF
echo ">>> Step 2: Running WRF..."
# Note: If this script ALSO needs the Conda environment, change 'python' 
# to the absolute path used in Step 3.
python "$SCRIPT_DIR/run_wrf.py"

# 3. Plot WRF Output
echo ">>> Step 3: Running WRF Plotter (Conda Env)..."
# The most robust way to use Conda in automated scripts is to call 
# the environment's Python executable directly using its absolute path.
/root/wrf_env/bin/python "$SCRIPT_DIR/wrfplot.v2.15.py" --plot-all

# 4. Upload via FTP
echo ">>> Step 4: Running FTP Uploader..."
#python "$SCRIPT_DIR/scripts/ftpuploader.yesterday.12.v1.2.pishbini.py"
#python "$SCRIPT_DIR/scripts/ftpuploader.yesterday.12.v1.2.mor.py"
python "$SCRIPT_DIR/scripts/ftpuploader.yesterday.12.v2.py"
python "$SCRIPT_DIR/scripts/ftp.zip.uploader.v2.py"

echo "========================================"
echo "Pipeline completed successfully at $(date)!"
echo "========================================"

