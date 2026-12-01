"""Free the space this project is holding, without touching anything else.

The home quota is 40 GB and it is full, so every write anywhere under
/nfs/slurm/zag012/HPC now fails. This removes only:

  * the pip cache (re-downloadable)
  * HF blobs not referenced by the models we actually need (gpt2)

It never touches another experiment, the shared venv, or any user file.
"""

from __future__ import annotations

import os
import shutil
import sys

ROOT = "/nfs/slurm/zag012/HPC/tmp/be_pipe_v1"
HF = os.path.join(ROOT, "hf")
KEEP = ("gpt2",)


def size_mb(path: str) -> float:
    total = 0
    for base, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return total / (1024 * 1024)


def main() -> int:
    freed = 0.0

    pip_cache = "/nfs/slurm/zag012/.cache/pip"
    if os.path.isdir(pip_cache):
        freed += size_mb(pip_cache)
        shutil.rmtree(pip_cache, ignore_errors=True)
        print(f"removed pip cache ({freed:,.0f} MB)")

    hub = os.path.join(HF, "hub")
    if not os.path.isdir(hub):
        print("no hub cache")
        return 0

    keep_prefixes = tuple(f"models--{k}" for k in KEEP)
    for name in sorted(os.listdir(hub)):
        path = os.path.join(hub, name)
        if not os.path.isdir(path) or name.startswith(keep_prefixes):
            continue
        freed += size_mb(path)
        shutil.rmtree(path, ignore_errors=True)
        print(f"removed {name}")

    # blobs that no surviving snapshot points at
    referenced = set()
    for base, _dirs, files in os.walk(hub):
        for f in files:
            full = os.path.join(base, f)
            if os.path.islink(full):
                target = os.path.realpath(full)
                referenced.add(os.path.basename(target))
    blobs = os.path.join(HF, "blobs")
    if os.path.isdir(blobs):
        for name in sorted(os.listdir(blobs)):
            if name in referenced:
                continue
            full = os.path.join(blobs, name)
            try:
                freed += os.path.getsize(full) / (1024 * 1024)
                os.remove(full)
            except OSError:
                pass
        print("pruned unreferenced blobs")

    print(f"total freed about {freed:,.0f} MB")
    print(f"hf cache now {size_mb(HF):,.0f} MB")
    print(f"project root now {size_mb(ROOT):,.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
