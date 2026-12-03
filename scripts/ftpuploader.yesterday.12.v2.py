#!/usr/bin/env python3
"""
FTP file transfer script for WRF plots from local Rocky OS to remote server.
Transfers yesterday's dated folder and skips files that already exist remotely.
"""

import os
import ftplib
from datetime import datetime, timedelta
from pathlib import Path
import glob
import shutil
import time

# === CONFIGURATION ===
SOURCE_BASE = "/root/wrf_project/plots/Gilan"
WRFOUT_SOURCE = "/root/WRF/WRF/run"
DESTINATIONS = [
    {
        "name": "placeholder1",
        "host": "placeholder1 ip",
        "user": "placeholder1 username",
        "pass": "placeholder1 pass",
        "base_dir": "/mortezapoor/maps/WRF/Gilan",
    },
    {
        "name": "placeholder2",
        "host": "placeholder2 ip",
        "user": "placeholder2 username",
        "pass": "placeholder2 pass",
        "base_dir": "/Map/Daily_maps/WRF/Gilan",
    },
    # Future destinations: just append another dict here
]

def calculate_yesterday_folder():
    """Calculate yesterday's date formatted as YYYY-MM-dd_120000."""
    yesterday = datetime.now() - timedelta(days=1)
    return yesterday.strftime("%Y%m%d12")

def copy_wrfout_files(dest_dir):
    """Copy wrfout_d02* files from WRF run dir into the target folder before transfer."""
    pattern = os.path.join(WRFOUT_SOURCE, "wrfout_d02*")
    matches = glob.glob(pattern)
    if not matches:
        print(f"WARNING: No wrfout_d02* files found in {WRFOUT_SOURCE}")
        return
    os.makedirs(dest_dir, exist_ok=True)
    for src in matches:
        safe_name = os.path.basename(src).replace(":", "-")
        dst = os.path.join(dest_dir, safe_name)
        # Remove the legacy colon-named copy from the first buggy run, if present
        legacy_local = os.path.join(dest_dir, os.path.basename(src))
        if safe_name != os.path.basename(src) and os.path.exists(legacy_local):
            os.remove(legacy_local)
            print(f"Removed legacy file: {legacy_local}")
        shutil.copy2(src, dst)
        print(f"Copied: {src} -> {dst}")

def connect_ftp(host, user, password):
    """Connect to FTP server and return connection object."""
    ftp = ftplib.FTP(host)
    ftp.login(user=user, passwd=password)
    return ftp

def ensure_remote_directory(ftp, remote_dir):
    """Create remote directory structure if it doesn't exist."""
    dirs = remote_dir.strip('/').split('/')
    current_path = ''

    for dir_name in dirs:
        current_path += '/' + dir_name
        try:
            ftp.cwd(current_path)
        except ftplib.all_errors:
            # Directory doesn't exist, create it
            try:
                ftp.mkd(current_path)
                print(f"Created remote directory: {current_path}")
            except ftplib.error_perm as e:
                if '550' not in str(e):
                    raise

def file_exists_on_server(ftp, directory, filename):
    """Check if a file exists in the remote directory."""
    try:
        current_dir = ftp.pwd()
        ftp.cwd(directory)
        files = ftp.nlst()
        ftp.cwd(current_dir)
        return filename in files
    except ftplib.all_errors:
        return False

def upload_file(ftp, dest, local_path, remote_path):
    """Upload a single file with reconnect/retry on connection loss."""
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            with open(local_path, 'rb') as f:
                ftp.storbinary(
                    f'STOR {remote_path}', f,
                    blocksize=1024 * 1024,
                    callback=lambda _: ftp.voidcmd('NOOP')
                )
            print(f"Uploaded: {local_path} -> {remote_path}")
            return True, ftp
        except ftplib.all_errors as e:
            print(f"Attempt {attempt}/{max_retries} failed for {local_path}: {e}")
            try:
                ftp.quit()
            except Exception:
                pass
            if attempt < max_retries:
                time.sleep(5)
                ftp = connect_ftp(dest["host"], dest["user"], dest["pass"])
                print("Reconnected to FTP server.")
    print(f"Giving up on {local_path}")
    return False, ftp
    
def transfer_files():
    """Main function to handle the file transfer to all destinations."""
    # Calculate paths
    yesterday_folder = calculate_yesterday_folder()
    local_source = os.path.join(SOURCE_BASE, yesterday_folder)

    # Validate local directory exists
    if not os.path.exists(local_source):
        print(f"ERROR: Local source directory does not exist: {local_source}")
        print(f"HINT: Did you mean to adjust the source path? Check: {local_source}")
        return

    copy_wrfout_files(local_source)

    print(f"=== Starting FTP Transfer ===")
    print(f"Source: {local_source}")
    print(f"==============================\n")

    # Loop over all destinations
    for dest in DESTINATIONS:
        files_skipped = 0
        files_uploaded = 0
        files_failed = 0
        remote_dest = dest["base_dir"] + '/' + yesterday_folder

        print(f"\n>>> Destination: {dest['name']} ({dest['host']}) <<<")
        print(f"Destination: ftp://{dest['user']}@{dest['host']}{remote_dest}")

        # Connect to FTP
        try:
            ftp = connect_ftp(dest["host"], dest["user"], dest["pass"])
        except ftplib.all_errors as e:
            print(f"ERROR: Could not connect to {dest['name']}: {e}")
            files_failed = '?'
            continue
        print(f"Connected to FTP server: {dest['host']}")

        # Ensure remote directory exists
        ensure_remote_directory(ftp, remote_dest)

        # Walk through local directory
        for root, dirs, files in os.walk(local_source):
            rel_path = os.path.relpath(root, local_source)
            if rel_path != '.':
                remote_subdir = remote_dest + '/' + rel_path.replace(os.sep, '/')
            else:
                remote_subdir = remote_dest

            # Ensure subdirectory exists on remote
            ensure_remote_directory(ftp, remote_subdir)

            for filename in files:
                local_file = os.path.join(root, filename)
                remote_file = f"{remote_subdir}/{filename}"

                # Check if file already exists on server
                if file_exists_on_server(ftp, remote_subdir, filename):
                    print(f"SKIPPED (exists): {remote_file}")
                    files_skipped += 1
                else:
                    ok, ftp = upload_file(ftp, dest, local_file, remote_file)
                    if ok:
                        files_uploaded += 1
                    else:
                        files_failed += 1

        # Close connection
        try:
            ftp.quit()
        except Exception:
            pass

        # Print summary for this destination
        print(f"\n=== Summary for {dest['name']} ===")
        print(f"Files uploaded: {files_uploaded}")
        print(f"Files skipped: {files_skipped}")
        print(f"Files failed: {files_failed}")

if __name__ == "__main__":
    transfer_files()
