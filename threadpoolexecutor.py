import os
import subprocess
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

time_pattern = re.compile(r'time=(\d+):(\d+):(\d+).(\d+)')

progress = {}
lock = threading.Lock()
finished = []

def ask_files():
    while True:
        print("Fayl yoki papka manzilini kiriting:")
        path = input().strip()

        ok, files = validate_path(path)

        if ok and files:
            return files
        
        print(f"{path} fayl yoki papka topilmadi!")
        return ask_files()

def is_file(path):
    return os.path.exists(path) and os.path.isfile(path) and os.path.splitext(path)[1].lower() == ".mp4"

def validate_path(path):
    if is_file(path):
        return True, [path]

    if os.path.isdir(path):
        files = [
            os.path.join(path, f)
            for f in os.listdir(path)
            if is_file(os.path.join(path, f))
        ]
        return True, files

    return False, []

def ask_preset_speed():
    speeds = [
        "ultrafast",
        "superfast",
        "veryfast",
        "faster",
        "fast",
        "medium",
        "slow",
        "slower",
        "veryslow"
    ]
    for speed in speeds:
        print(speed)
    
    print("Qanday tezlikda kompress qilamiz:")
    preset = input()
    
    if preset in speeds:
        return preset
    else:
        print("Quyidagilardan birini tanlang")
        return ask_preset_speed()

def get_duration(path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return float(result.stdout.strip())

def print_progress():
    lines = len(progress)

    if lines > 0:
        sys.stdout.write(f"\033[{lines}F")

    for file, percent in progress.items():
        sys.stdout.write(f"\r{file:30} → {percent:3d}%\n")

    sys.stdout.flush()


def compress_file(file, preset):
    duration = get_duration(file)
    output_path = os.path.join(
        os.path.dirname(file),
        os.path.splitext(os.path.basename(file))[0] + "-compressed.mp4"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i", file,
        "-vcodec", "libx264",
        "-global_quality", "25",
        "-preset", preset,
        "-acodec", "copy", output_path,
        "-threads", "5",
        ]
    
    process = subprocess.Popen(
        cmd,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        universal_newlines=True
    )

    last_percent = -1
    base = os.path.basename(file)

    for line in process.stderr:
        match = time_pattern.search(line)
        if match:
            h, m, s, ms = match.groups()
            current_time = int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 100
            percent = int((current_time / duration) * 100)
            percent = min(percent, 99)

            if percent != last_percent:
                with lock:
                    progress[base] = percent
                    print_progress()
                last_percent = percent

    process.wait()

    with lock:
        progress[base] = 100
        print_progress()

        sys.stdout.write("\n")

        if os.path.exists(output_path):
            print(f"{base} ✅ Tugallandi → {output_path}")
        else:
            print(f"{base} ❌ Xatolik")

def main():
    files = ask_files()
    preset = ask_preset_speed()

    for f in files:
        progress[os.path.basename(f)] = 0

    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as executor:
        futures = [executor.submit(compress_file, f, preset) for f in files]
        for fut in as_completed(futures):
            fut.result()

if __name__ == '__main__':
    main()