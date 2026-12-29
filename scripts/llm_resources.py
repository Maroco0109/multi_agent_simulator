"""Read local resource measurements without starting or stopping any model."""

import os
import platform
import re
import resource
import shutil
import subprocess
import sys
from pathlib import Path

from cooperation_pilot import guard as cooperation_guard
from cooperation_pilot import resources


def sysctl(name):
    try:
        return subprocess.check_output(
            ["sysctl", "-n", name], text=True, stderr=subprocess.DEVNULL, timeout=5
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def integer(value):
    return int(value) if value is not None and value.isdecimal() else None


def resident_models():
    try:
        output = subprocess.check_output(
            ["ollama", "ps"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
            env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    rows = output.strip().splitlines()
    if not rows or rows[0].split()[:2] != ["NAME", "ID"]:
        return None
    names = []
    for row in rows[1:]:
        fields = row.split()
        if len(fields) < 2 or not re.fullmatch(r"[\w./:-]+", fields[0], flags=re.ASCII):
            return None
        names.append(fields[0])
    return names


def snapshot(root: Path):
    mac = sys.platform == "darwin"
    try:
        measurements = resources(root)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        measurements = {"pressure": None, "swap_mib": None}
    measurements["free_mib"] = shutil.disk_usage(root).free // 2**20
    measurements.update(
        cpu=sysctl("machdep.cpu.brand_string") if mac else platform.processor() or None,
        cpu_cores=integer(sysctl("hw.physicalcpu")) if mac else None,
        logical_cores=os.cpu_count(),
        ram_bytes=integer(sysctl("hw.memsize")) if mac else None,
        os=f"{platform.system()} {platform.mac_ver()[0] if mac else platform.release()}",
        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if mac else 1024),
        ollama_models=resident_models(),
        model_ready=False,
    )
    measurements["model_ready"] = (
        mac
        and measurements["cpu"] is not None
        and measurements["ram_bytes"] is not None
        and measurements["pressure"] == 1
        and measurements["swap_mib"] is not None
        and measurements["free_mib"] >= 20480
        and measurements["peak_rss_mib"] < 12 * 1024
        and measurements["ollama_models"] == []
    )
    return measurements


def guard(initial, current, seconds, new_bytes):
    """Enforce CPU task limits. Model work additionally requires model_ready."""
    if sys.platform == "darwin" and (
        initial["swap_mib"] is None or current["swap_mib"] is None or current["pressure"] is None
    ):
        raise RuntimeError("Cannot measure memory budget")
    cooperation_guard(initial, current, seconds, new_bytes)
    if current["peak_rss_mib"] >= 12 * 1024:
        raise RuntimeError("RSS budget exceeded")
