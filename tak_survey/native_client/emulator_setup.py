"""Prepare an isolated Android emulator and stop at ATAK's first-launch gate.

Linux, Docker and an already available /dev/kvm are required. Downloads come
only from Google and the official TAK Product Center release. The script does not interact with agreement controls; review official
download/use terms before running. The native client has no external networking,
and no survey is imported here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import zipfile

OWNER = "civilian-survey-native-client"
PACKAGES = (
    ("atak-sdk.zip", "https://github.com/TAK-Product-Center/atak-civ/releases/download/5.5.1.8/ATAK-CIV-5.5.1.8-SDK.zip", "c92139d4600f6684fcf9b640fc0fb67a6105940e9bdc2e578ae26f08f477bf56"),
    ("emulator.zip", "https://dl.google.com/android/repository/emulator-linux_x64-16970787.zip", "a4405349d8a9c52136ab7861e5331dc40e85574bd91cb8889a298a2ff4c52e26"),
    ("platform-tools.zip", "https://dl.google.com/android/repository/platform-tools_r37.0.3-linux.zip", "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1"),
    ("system-image.zip", "https://dl.google.com/android/repository/sys-img/android/x86_64-30_r11.zip", "8d591034a4244a920d7a3ec274bb1734dd6474a3d8c11d0fce902010db3a13aa"),
)
APK_SHA256 = "cbb51757d8adaa5c24186d17153472c7a6df40f3c923aa9b5d8f3c69f748d007"
IMAGE = "civilian-survey-native:20261201"
DOCKERFILE = """FROM ubuntu:26.04@sha256:f144425ff09be612d6d9ad965196e9cdc23dae1f42110a8a11a3e9a8198759f7
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates libasound2t64 libnss3 libx11-6 libpulse0 libgl1 libglu1-mesa libxkbcommon0 libxcb1 libxcomposite1 libxcursor1 libxi6 libxtst6 libdbus-1-3 python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /task
"""
CONFIG = """AvdId=CivilSurveyStatic
avd.ini.encoding=UTF-8
abi.type=x86_64
disk.dataPartition.size=4G
fastboot.forceColdBoot=yes
hw.accelerometer=no
hw.audioInput=no
hw.audioOutput=no
hw.battery=yes
hw.camera.back=none
hw.camera.front=none
hw.cpu.arch=x86_64
hw.cpu.ncore=4
hw.dPad=no
hw.gps=no
hw.gpu.enabled=yes
hw.gpu.mode=swiftshader
hw.initialOrientation=landscape
hw.keyboard=yes
hw.keyboard.lid=no
hw.lcd.density=160
hw.lcd.height=900
hw.lcd.width=1440
hw.mainKeys=no
hw.ramSize=4096
hw.sdCard=no
hw.sensors.orientation=no
hw.sensors.proximity=no
image.sysdir.1=/task/android-sdk/system-images/android-30/default/x86_64/
showDeviceFrame=no
tag.display=Default
tag.id=default
target=android-30
vm.heapSize=512
"""


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def command(args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def extract(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError("Archive contains an escaping path")
            archive.extract(member, destination)
            mode = member.external_attr >> 16
            if mode:
                target.chmod(mode)


def prepare(runtime):
    if os.name != "posix" or not Path("/dev/kvm").exists() or not shutil.which("docker"):
        raise RuntimeError("Linux, Docker and an existing KVM device are required")
    if os.getuid() != 1000:
        raise RuntimeError("This qualified container recipe uses Linux UID 1000; adapt its user mapping explicitly before use")
    if runtime.exists() and any(runtime.iterdir()) and not (runtime / "runtime.json").exists():
        raise ValueError("Choose an empty task-owned runtime directory")
    runtime.mkdir(parents=True, exist_ok=True)
    name = "civil-survey-native-" + hashlib.sha256(str(runtime).encode()).hexdigest()[:12]
    state = {"owner": OWNER, "container": name, "image": IMAGE, "network": "none",
             "cpu_limit": 4, "memory_gib": 8, "guest_memory_gib": 4, "maximum_runtime_seconds": 7200}
    prior = runtime / "runtime.json"
    if prior.exists() and json.loads(prior.read_text()).get("owner") != OWNER:
        raise ValueError("Runtime belongs to another owner")
    prior.write_text(json.dumps(state, indent=2) + "\n")
    downloads = runtime / "downloads"
    downloads.mkdir(exist_ok=True)
    for filename, url, expected in PACKAGES:
        path = downloads / filename
        if not path.exists():
            print("Downloading " + filename, flush=True)
            urllib.request.urlretrieve(url, path)
        if digest(path) != expected:
            raise ValueError("Download hash mismatch: " + filename)
    with zipfile.ZipFile(downloads / "atak-sdk.zip") as archive:
        (runtime / "atak.apk").write_bytes(archive.read("ATAK-CIV-5.5.1.8-SDK/atak.apk"))
    if digest(runtime / "atak.apk") != APK_SHA256:
        raise ValueError("APK hash mismatch")
    sdk = runtime / "android-sdk"
    extract(downloads / "emulator.zip", sdk)
    extract(downloads / "platform-tools.zip", sdk)
    extract(downloads / "system-image.zip", sdk / "system-images/android-30/default")
    for relative in ("avd/CivilSurveyStatic.avd", "android-user", "xdg", "evidence", "build"):
        (runtime / relative).mkdir(parents=True, exist_ok=True)
    (runtime / "xdg").chmod(0o700)
    (runtime / "avd/CivilSurveyStatic.ini").write_text("avd.ini.encoding=UTF-8\npath=/task/avd/CivilSurveyStatic.avd\ntarget=android-30\n")
    (runtime / "avd/CivilSurveyStatic.avd/config.ini").write_text(CONFIG)
    (runtime / "build/Dockerfile").write_text(DOCKERFILE)
    command(["docker", "build", "--label", "org.civil-survey.owner=" + OWNER, "-t", IMAGE, str(runtime / "build")])


def state(runtime):
    record = json.loads((runtime / "runtime.json").read_text())
    if record.get("owner") != OWNER:
        raise ValueError("Runtime owner mismatch")
    return record


def adb(record, *args, capture_output=False, timeout=40):
    return command(["docker", "exec", record["container"], "/task/android-sdk/platform-tools/adb",
                    "-s", "emulator-5554", *args], capture_output=capture_output, timeout=timeout)


def start(runtime):
    record = state(runtime)
    previous = subprocess.run(["docker", "inspect", record["container"]], capture_output=True, text=True)
    if previous.returncode == 0:
        raise RuntimeError("Retained container exists. Inspect it before deciding to restart or remove it")
    run = ["docker", "run", "-d", "--name", record["container"],
           "--label", "org.civil-survey.owner=" + OWNER, "--network", "none",
           "--cpus", "4", "--memory", "8g", "--pids-limit", "1024", "--shm-size", "512m",
           "--device", "/dev/kvm", "--user", "1000:1000", "--group-add", str(os.stat("/dev/kvm").st_gid),
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
           "-e", "ANDROID_USER_HOME=/task/android-user", "-e", "ANDROID_AVD_HOME=/task/avd",
           "-e", "ANDROID_SDK_ROOT=/task/android-sdk", "-e", "XDG_RUNTIME_DIR=/task/xdg",
           "-v", str(runtime) + ":/task", IMAGE, "timeout", "--signal=TERM", "--kill-after=10s", "7200",
           "/task/android-sdk/emulator/emulator", "-avd", "CivilSurveyStatic",
           "-no-window", "-no-audio", "-gpu", "swiftshader", "-no-snapshot", "-no-boot-anim",
           "-accel", "on", "-no-metrics", "-no-passive-gps", "-no-location-ui"]
    command(run)
    command(["docker", "exec", record["container"], "mkdir", "-p", "/home/ubuntu/.android"])
    command(["docker", "exec", record["container"], "/task/android-sdk/platform-tools/adb", "start-server"])
    for _ in range(60):
        response = subprocess.run(["docker", "exec", record["container"], "/task/android-sdk/platform-tools/adb",
                                   "-s", "emulator-5554", "shell", "getprop", "sys.boot_completed"],
                                  capture_output=True, text=True, timeout=10)
        if response.stdout.strip() == "1":
            break
        time.sleep(2)
    else:
        raise RuntimeError("Android boot did not finish; inspect retained container logs")
    adb(record, "shell", "svc", "wifi", "disable")
    adb(record, "install", "-g", "/task/atak.apk", timeout=180)
    adb(record, "shell", "monkey", "-p", "com.atakmap.app.civ", "-c", "android.intent.category.LAUNCHER", "1")
    print("Native app launched. Stop at its licence prompt. The script does not interact with agreement controls; review official download/use terms before running. No survey was imported.")


def stop(runtime):
    record = state(runtime)
    info = json.loads(subprocess.check_output(["docker", "inspect", record["container"]], text=True))[0]
    if info["Config"]["Labels"].get("org.civil-survey.owner") != OWNER:
        raise ValueError("Container owner mismatch")
    command(["docker", "stop", "--time", "15", record["container"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "stop"))
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    globals()[args.action](args.runtime.resolve())


if __name__ == "__main__":
    main()
