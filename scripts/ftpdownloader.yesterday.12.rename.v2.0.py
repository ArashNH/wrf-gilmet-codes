# ftpdownloader.yesterday.12.rename.v1.1.py
import os
import sys
import ftplib
from datetime import datetime, timedelta
import time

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

# Retry configuration
MAX_RETRIES = 30          # Maximum number of download attempts per file
RETRY_DELAY = 60          # Seconds to wait between retries
TIME_LIMIT_MINUTES = 180   # Total time limit for entire download phase
# ==========================================

def check_downloads_complete(local_dir, final_hour):
    """Check if all required files exist and are non-empty."""
    # Check for the DONE file
    done_path = os.path.join(local_dir, "DONE")
    if not os.path.exists(done_path) or os.path.getsize(done_path) == 0:
        return False
    
    # Check for f000 up to final_hour
    for hour in range(0, final_hour + 1, 1):
        local_filename = f"gfs.t12z.pgrb2.0p25.f{hour:03d}"
        local_filepath = os.path.join(local_dir, local_filename)
        if not os.path.exists(local_filepath) or os.path.getsize(local_filepath) == 0:
            return False
    
    return True

def download_file_with_retry(ftp, remote_name, local_filepath, max_retries):
    """Download a single file with retry logic."""
    for attempt in range(1, max_retries + 1):
        try:
            print(f"    [Attempt {attempt}/{max_retries}] Downloading {remote_name}...")
            with open(local_filepath, 'wb') as local_file:
                ftp.retrbinary(f"RETR {remote_name}", local_file.write)
            
            # Verify file is not empty after download
            if os.path.getsize(local_filepath) > 0:
                print(f"    -> Successfully saved {local_filepath} ({os.path.getsize(local_filepath)} bytes)")
                return True
            else:
                print(f"    -> Warning: Downloaded file is empty, will retry...")
                os.remove(local_filepath)
                
        except ftplib.error_perm as e:
            print(f"    -> Warning: Could not download {remote_name}. ({e})")
            if os.path.exists(local_filepath):
                os.remove(local_filepath)
        except Exception as e:
            print(f"    -> Error downloading {remote_name}: {e}")
            if os.path.exists(local_filepath):
                os.remove(local_filepath)
        
        if attempt < max_retries:
            print(f"    -> Waiting {RETRY_DELAY} seconds before retry...")
            time.sleep(RETRY_DELAY)
    
    print(f"    -> FAILED: Could not download {remote_name} after {max_retries} attempts.")
    return False

def main():
    start_time = time.time()
    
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
    
    for hour in range(0, THE_FINAL_HOUR + 1, 1):
        remote_filename = f"gfs.{date_str}.f{hour:03d}"
        local_filename = f"gfs.t12z.pgrb2.0p25.f{hour:03d}"
        files_to_download.append((remote_filename, local_filename))

    # 5. Connect to the FTP server and download the files
    print(f"Connecting to FTP {FTP_HOST}...")
    
    # Main download loop with overall retry logic
    total_attempt = 0
    while total_attempt < MAX_RETRIES:
        total_attempt += 1
        
        # Check elapsed time
        elapsed_minutes = (time.time() - start_time) / 60
        if elapsed_minutes >= TIME_LIMIT_MINUTES:
            print(f"\n[ERROR] Time limit exceeded ({elapsed_minutes:.1f} minutes). Exiting.")
            sys.exit(1)
        
        print(f"\n{'='*50}")
        print(f"DOWNLOAD ATTEMPT {total_attempt}/{MAX_RETRIES}")
        print(f"Elapsed time: {elapsed_minutes:.1f} minutes")
        print(f"{'='*50}\n")
        
        # Check if already complete before attempting
        if check_downloads_complete(local_dir, THE_FINAL_HOUR):
            print("All files verified complete. Skipping download phase.")
            break
        
        try:
            # Set a timeout so it doesn't hang indefinitely if the server drops
            ftp = ftplib.FTP(FTP_HOST, timeout=30)
            ftp.login(FTP_USER, FTP_PASS)
            print("FTP Login successful.")
            
            ftp.cwd(remote_dir)
            print(f"Changed to remote directory: {remote_dir}\n")

            # Download files that are missing or empty
            download_failed = False
            for remote_name, local_name in files_to_download:
                local_filepath = os.path.join(local_dir, local_name)
                
                # Skip if file already exists and is not empty
                if os.path.exists(local_filepath) and os.path.getsize(local_filepath) > 0:
                    print(f"  -> SKIPPING {remote_name}: Already exists and is not empty.")
                    continue
                
                # Download with retry
                if not download_file_with_retry(ftp, remote_name, local_filepath, MAX_RETRIES):
                    download_failed = True
            
            ftp.quit()
            
            # Final verification after all downloads
            if check_downloads_complete(local_dir, THE_FINAL_HOUR):
                print("\n" + "="*50)
                print("SUCCESS: All files downloaded and verified!")
                print("="*50)
                sys.exit(0)
            
            if download_failed:
                print(f"\n[INFO] Some files failed. Will retry in {RETRY_DELAY} seconds...")
                time.sleep(RETRY_DELAY)
            
        except Exception as e:
            print(f"\n[WARNING] An error occurred with the FTP connection: {e}")
            print(f"Will retry connection in {RETRY_DELAY} seconds...")
            time.sleep(RETRY_DELAY)

    print(f"\n[ERROR] Download phase failed after {MAX_RETRIES} attempts or time limit reached.")
    sys.exit(1)

if __name__ == "__main__":
    main()
