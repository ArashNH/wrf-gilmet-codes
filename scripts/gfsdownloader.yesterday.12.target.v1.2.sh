#!/bin/bash
# gfsdownloader.yesterday.12.target.v1.2.sh

# --- CONFIGURATION PARAMETERS ---
LLON="35"
RLON="71"
TLAT="50"
BLAT="19"

NUM_HOURS=84
START_DATE=$(date -d "yesterday" +%Y%m%d)
RUN_HOUR="12"

# New Timing & Retry Variables
MAX_FILE_ATTEMPTS=5  # 5 attempts * 60 seconds = 5 minutes max per file
MAX_SCRIPT_CYCLES=3   # How many times to restart the script if files remain missing

# --- DYNAMIC CALCULATIONS ---
HOURLY_LIMIT_MAX=120
MAX_FORECAST_HOUR=${NUM_HOURS}
NUM_DAYS=$((NUM_HOURS / 24))
MAX_F_HOUR_PADDED=$(printf "%03d" ${MAX_FORECAST_HOUR})
TARGET_DIR="/root/WRF/WPS-4.6.0/GFS_data/${START_DATE}${RUN_HOUR}"

# --- SERVER REACHABILITY CHECK (5-Minute Retry) ---
echo "Checking NOMADS server availability (will wait up to 60 minutes)..."
SERVER_UP=0
START_TIME=$SECONDS
MAX_WAIT_TIME=3600 # 3600 seconds = 60 minutes

while [ $((SECONDS - START_TIME)) -lt ${MAX_WAIT_TIME} ]; do
    if wget -q --spider --timeout=10 https://nomads.ncep.noaa.gov/; then
        SERVER_UP=1
        break
    fi
    echo "  -> Server unreachable. Retrying in 30 seconds..."
    sleep 30
done

if [ ${SERVER_UP} -eq 0 ]; then
    echo "  -> WARNING: NOMADS server remained unreachable after 60 minutes."
    echo "  -> Exiting cleanly to hand off to the pipeline Tor fallback."
    exit 0
fi

echo "Server is reachable. Proceeding..."

mkdir -p "${TARGET_DIR}"

BASE_DIR_PATH="/gfs.${START_DATE}/${RUN_HOUR}/atmos"

# --- CORE DOWNLOAD FUNCTION ---
download_file() {
    local H_raw=$1 
    local H=$(printf "%03d" $H_raw)
    local FILE="gfs.t${RUN_HOUR}z.pgrb2.0p25.f${H}"
    local FILENAME="${FILE}"
    local OUTPUT_PATH="${TARGET_DIR}/${FILENAME}"

    # SKIP CHECK: If the file exists AND is non-empty, skip it instantly.
    if [ -s "${OUTPUT_PATH}" ]; then
        echo "  -> SKIPPING F${H}: File already exists and is complete."
        return
    fi

    local URL="https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl?file=${FILE}&subregion=&leftlon=${LLON}&rightlon=${RLON}&toplat=${TLAT}&bottomlat=${BLAT}&dir=${BASE_DIR_PATH}"
    
    local ATTEMPT=0
    local SUCCESS=0

    while [ ${ATTEMPT} -lt ${MAX_FILE_ATTEMPTS} ] && [ ${SUCCESS} -eq 0 ]; do
        ATTEMPT=$((ATTEMPT + 1))
        
        if [ ${ATTEMPT} -gt 1 ]; then
            echo "  -> Retrying F${H} (Attempt ${ATTEMPT}/${MAX_FILE_ATTEMPTS}). Waiting 60 seconds..."
            sleep 60
        else
            echo "  -> Downloading F${H} (Attempt 1/${MAX_FILE_ATTEMPTS})..."
        fi

        wget -q -O "${OUTPUT_PATH}" "$URL"
        
        if [ -s "${OUTPUT_PATH}" ]; then
            SUCCESS=1
            echo "  -> SUCCESS! ${FILENAME} downloaded successfully."
        else
            rm -f "${OUTPUT_PATH}"
        fi
    done
    
    if [ ${SUCCESS} -eq 0 ]; then
        echo "  -> WARNING: FAILED to download ${FILENAME} after 5 minutes. Moving to next file..."
    fi
}


# --- MASTER SCRIPT CYCLE (Handles "Do the script again") ---
CYCLE=1
MISSING_FILES=1 # Initialize to 1 to start the loop

while [ ${CYCLE} -le ${MAX_SCRIPT_CYCLES} ] && [ ${MISSING_FILES} -gt 0 ]; do
    echo -e "\n======================================================="
    echo "   STARTING SCRIPT CYCLE ${CYCLE} OF ${MAX_SCRIPT_CYCLES}"
    echo "======================================================="

    # ----------------------------------------------------
    # 1. Single Loop for Hourly Intervals
    # ----------------------------------------------------
    echo -e "\n--- Processing Hourly Forecasts (F000 to F${MAX_F_HOUR_PADDED}) ---"
    for H_raw in $(seq 0 1 ${MAX_FORECAST_HOUR}); do
        download_file "${H_raw}"
    done

    # ----------------------------------------------------
    # 2. Final Sweep (Verification & Double-Checking)
    # ----------------------------------------------------
    echo -e "\n--- Final Verification Pass ---"
    MISSING_FILES=0
    for H_raw in $(seq 0 1 ${MAX_FORECAST_HOUR}); do
        H=$(printf "%03d" $H_raw)
        FILE="gfs.t${RUN_HOUR}z.pgrb2.0p25.f${H}"
        OUTPUT_PATH="${TARGET_DIR}/${FILE}"
        
        if [ ! -s "${OUTPUT_PATH}" ]; then
            echo "File F${H} is still missing. Attempting double-check download..."
            download_file "${H_raw}"
            
            if [ ! -s "${OUTPUT_PATH}" ]; then
                MISSING_FILES=$((MISSING_FILES + 1))
            fi
        fi
    done

    # Check if we need to loop the entire script again
    if [ ${MISSING_FILES} -gt 0 ]; then
        echo -e "\nWARNING: ${MISSING_FILES} files are still missing at the end of Cycle ${CYCLE}."
        if [ ${CYCLE} -lt ${MAX_SCRIPT_CYCLES} ]; then
            echo "Restarting the script as requested..."
            sleep 10 # Brief pause before restarting the massive loop
        fi
    else
        echo -e "\nSUCCESS: All files downloaded and verified."
    fi

    CYCLE=$((CYCLE + 1))
done

# --- FINAL HANDOFF CHECK ---
if [ ${MISSING_FILES} -gt 0 ]; then
    echo -e "\nCRITICAL WARNING: ${MISSING_FILES} files are still missing after ${MAX_SCRIPT_CYCLES} full script cycles."
    echo "Exiting cleanly to hand off to Tor pipeline run."
    exit 0
fi

exit 0