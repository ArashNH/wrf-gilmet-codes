# ftpdownloader.yesterday.12.rename.v1.1.py
import os
import sys
import ftplib
from datetime import datetime, timedelta

# ==========================================
# CONFIGURATION (Modify these values)
# ==========================================
FTP_HOST = "placeholder"
FTP_USER = "placeholder username"
FTP_PASS = "placeholder pass"  # <-- Fill in your password here

# Set your target maximum hour here (must be a multiple of 3)
THE_FINAL_HOUR = 84

# Base directories
BASE_REMOTE_DIR = "/mortezapoor/DATA/GFS_sit_025_1"
BASE_LOCAL_DIR = "/root/WRF/WPS-4.6.0/GFS_data"
# ==========================================

def main():
    # 1. Calculate yesterday's date in YYYYMMDD format and append '12'
    yesterday = datetime.now() - timedelta(days=1)
    date_str = yesterday.strftime("%Y%m%d") + "12"

    # 2. Construct the full remote and local paths
    remote_dir = f"{BASE_REMOTE_DIR}/{date_str}"
    local_dir = os.path.join(BASE_LOCAL_DIR, date_str)

    # 3. Ensure the local directory exists 
    os.makedirs(local_dir, exist_ok=True)

    # 4. Generate the list of target files as (remote_name, local_name) tuples
    files_to_download = [("DONE", "DONE")]
    
    # Loop from 0 up to THE_FINAL_HOUR, stepping by 1
    for hour in range(0, THE_FINAL_HOUR + 1, 1):
        remote_filename = f"gfs.{date_str}.f{hour:03d}"
        local_filename = f"gfs.t12z.pgrb2.0p25.f{hour:03d}"
        files_to_download.append((remote_filename, local_filename))

    # 5. Connect to the FTP server and download the files
    print(f"Connecting to FTP {FTP_HOST}...")
    try:
        # Set a timeout so it doesn't hang indefinitely if the server drops
        ftp = ftplib.FTP(FTP_HOST, timeout=30)
        ftp.login(FTP_USER, FTP_PASS)
        print("Login successful.")
        
        ftp.cwd(remote_dir)
        print(f"Changed to remote directory: {remote_dir}")

        for remote_name, local_name in files_to_download:
            local_filepath = os.path.join(local_dir, local_name)
            
            # --- Skip if file already exists and is not empty ---
            if os.path.exists(local_filepath) and os.path.getsize(local_filepath) > 0:
                print(f"  -> SKIPPING {remote_name}: Already exists and is not empty.")
                continue
            
            print(f"Downloading {remote_name} as {local_name}...")
            try:
                with open(local_filepath, 'wb') as local_file:
                    ftp.retrbinary(f"RETR {remote_name}", local_file.write)
                print(f"  -> Successfully saved to {local_filepath}")
            except ftplib.error_perm as e:
                print(f"  -> Warning: Could not download {remote_name}. ({e})")
                if os.path.exists(local_filepath):
                    os.remove(local_filepath)

        ftp.quit()
        print("\nAll downloads completed and FTP connection closed.")
        sys.exit(0) # Explicit success exit

    except Exception as e:
        print(f"\n[WARNING] An error occurred with the FTP connection: {e}")
        print("Exiting cleanly (soft exit) so the pipeline can continue to the next step...")
        sys.exit(0) # Explicit soft exit on failure

if __name__ == "__main__":
    main()
