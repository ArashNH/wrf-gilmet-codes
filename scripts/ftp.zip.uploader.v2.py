#!/usr/bin/env python3
"""
Zip yesterday's WRF plot folder (excluding wrfout_d02* files),
upload the zip to the FTP server, then delete the local zip.

Uses passive FTP mode and a clean STOR loop to avoid 425 data-channel timeouts.
"""

import os
import time
import socket
import ftplib
import fnmatch
import zipfile
from datetime import datetime, timedelta


# === CONFIGURATION ===
SOURCE_BASE = "/root/wrf_project/plots/Gilan"
ZIP_OUTPUT_DIR = SOURCE_BASE
ZIP_INCLUDE_TOP_FOLDER = True
ZIP_EXCLUDE_PATTERN = "wrfout_d02*"
ZIP_COMPRESS_LEVEL = 6
ZIP_KEEP_ON_FAILURE = True

FTP_HOST = "placeholder ip"
FTP_USER = "placeholder username"
FTP_PASS = "placeholder pass"
FTP_BASE_DIR = "/"

FTP_TIMEOUT = 300          # Socket timeout in seconds (large file, slow link)
FTP_BLOCK_SIZE = 256 * 1024  # 256 KB per data block
FTP_MAX_RETRIES = 3
FTP_RETRY_WAIT = 10        # Seconds between attempts


def calculate_yesterday_folder():
    """Calculate yesterday's date formatted as YYYYMMDD12."""
    yesterday = datetime.now() - timedelta(days=1)
    return yesterday.strftime("%Y%m%d12")


def connect_ftp(host, user, password):
    """Connect to the FTP server in passive mode with a generous timeout."""
    ftp = ftplib.FTP()
    ftp.connect(host, 21, timeout=FTP_TIMEOUT)
    ftp.login(user=user, passwd=password)
    ftp.set_pasv(True)              # client opens the data connection
    ftp.voidcmd("TYPE I")           # binary mode
    return ftp


def ensure_remote_directory(ftp, remote_dir):
    """Create remote directory structure if it doesn't exist."""
    current_path = ''
    for dir_name in remote_dir.strip('/').split('/'):
        if not dir_name:
            continue
        current_path += '/' + dir_name
        try:
            ftp.cwd(current_path)
        except ftplib.all_errors:
            try:
                ftp.mkd(current_path)
                print(f"Created remote directory: {current_path}")
            except ftplib.error_perm as e:
                if '550' not in str(e):
                    raise


def upload_file(ftp, local_path, remote_path):
    """
    Upload one file with retries. Returns (success, ftp).

    Notes:
      - No per-block callback: issuing NOOP inside the data transfer adds
        round-trips and can make the server drop the data channel.
      - TYPE I is set before every attempt.
    """
    total = os.path.getsize(local_path)

    for attempt in range(1, FTP_MAX_RETRIES + 1):
        try:
            print(f"Uploading {local_path} ({total / (1024 * 1024):.2f} MB), "
                  f"attempt {attempt}/{FTP_MAX_RETRIES} ...")

            ftp.voidcmd("TYPE I")
            with open(local_path, 'rb') as f:
                ftp.storbinary(f'STOR {remote_path}', f, blocksize=FTP_BLOCK_SIZE)

            print(f"Uploaded: {local_path} -> {remote_path}")
            return True, ftp

        except (ftplib.all_errors, socket.timeout, OSError) as e:
            print(f"Attempt {attempt}/{FTP_MAX_RETRIES} failed: {e}")

            try:
                ftp.close()
            except Exception:
                pass

            if attempt < FTP_MAX_RETRIES:
                print(f"Waiting {FTP_RETRY_WAIT}s before retry...")
                time.sleep(FTP_RETRY_WAIT)
                try:
                    ftp = connect_ftp(FTP_HOST, FTP_USER, FTP_PASS)
                    print("Reconnected to FTP server.")
                    base_dir = FTP_BASE_DIR.rstrip('/')
                    ensure_remote_directory(ftp, base_dir if base_dir else '/')
                except Exception as recon_err:
                    print(f"Reconnection failed: {recon_err}")

    print(f"Giving up on {local_path}")
    return False, ftp


def create_zip_archive(local_source, zip_path):
    """
    Zip local_source, including every subfolder and file except those matching
    ZIP_EXCLUDE_PATTERN. Returns (added, excluded) counts.
    """
    added = 0
    excluded = 0
    base = os.path.dirname(local_source) if ZIP_INCLUDE_TOP_FOLDER else local_source

    with zipfile.ZipFile(
        zip_path, "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=ZIP_COMPRESS_LEVEL,
    ) as zf:
        for root, dirs, files in os.walk(local_source):
            for filename in sorted(files):
                if fnmatch.fnmatch(filename, ZIP_EXCLUDE_PATTERN):
                    excluded += 1
                    continue
                full_path = os.path.join(root, filename)
                if not os.path.isfile(full_path):
                    continue
                arcname = os.path.relpath(full_path, base).replace(os.sep, '/')
                zf.write(full_path, arcname)
                added += 1

    return added, excluded


def main():
    """Zip yesterday's folder, upload it to the FTP server, then remove the zip."""
    yesterday_folder = calculate_yesterday_folder()
    local_source = os.path.join(SOURCE_BASE, yesterday_folder)

    if not os.path.isdir(local_source):
        print(f"ERROR: Local source directory does not exist: {local_source}")
        print("HINT: The folder must already be present. Adjust SOURCE_BASE if needed.")
        return

    print("=== Starting Zip + FTP Upload ===")
    print(f"Source folder: {local_source}")
    print(f"==============================\n")

    zip_name = f"{yesterday_folder}.zip"
    os.makedirs(ZIP_OUTPUT_DIR, exist_ok=True)
    zip_path = os.path.join(ZIP_OUTPUT_DIR, zip_name)

    base_dir = FTP_BASE_DIR.rstrip('/')
    remote_path = f"{base_dir}/{zip_name}" if base_dir else f"/{zip_name}"

    print(f">>> FTP Server: {FTP_HOST} <<<")
    print(f"Building zip: {zip_path}\n")

    try:
        added, excluded = create_zip_archive(local_source, zip_path)
    except Exception as e:
        print(f"ERROR: Could not create zip: {e}")
        if os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass
        return

    if added == 0:
        print("WARNING: Nothing to archive (all files matched the exclude pattern "
              "or the folder is empty). Removing empty zip.")
        try:
            os.remove(zip_path)
        except OSError:
            pass
        return

    size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"Zip created: {added} file(s) added, {excluded} excluded "
          f"({ZIP_EXCLUDE_PATTERN}), size {size_mb:.2f} MB\n")

    uploaded = False
    ftp = None
    try:
        ftp = connect_ftp(FTP_HOST, FTP_USER, FTP_PASS)
        print(f"Connected to FTP server: {FTP_HOST} (passive mode)")
        ensure_remote_directory(ftp, base_dir if base_dir else '/')
        uploaded, ftp = upload_file(ftp, zip_path, remote_path)
    except ftplib.all_errors as e:
        print(f"ERROR: Could not connect to FTP server: {e}")
    finally:
        if ftp is not None:
            try:
                ftp.quit()
            except Exception:
                try:
                    ftp.close()
                except Exception:
                    pass

    if uploaded:
        try:
            os.remove(zip_path)
            print(f"\nRemoved local zip: {zip_path}")
        except OSError as e:
            print(f"\nWARNING: Could not remove {zip_path}: {e}")
    elif ZIP_KEEP_ON_FAILURE:
        print(f"\nUpload failed - keeping local zip for inspection/retry: {zip_path}")
        print(f"TIP: test manually with: lftp -u '{FTP_USER}','{FTP_PASS}' {FTP_HOST}")
    else:
        try:
            os.remove(zip_path)
            print(f"\nUpload failed - removed local zip anyway: {zip_path}")
        except OSError:
            pass

    print("\n=== Done ===")


if __name__ == "__main__":
    main()
