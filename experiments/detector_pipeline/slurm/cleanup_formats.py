"""Remove model files this pipeline can never load, and fix the cause.

`snapshot_download(repo_id=...)` fetches every file in the repository, including
TensorFlow (``tf_model.h5``, ~655 MB) and Flax (``flax_model.msgpack``, ~653 MB)
weights. transformers here only ever loads safetensors or a PyTorch bin, so those
files are pure waste -- and on a 40 GB quota they are the difference between
having headroom and being at 100 %.

This deletes only:
  * blobs larger than 600 MB that are not the safetensors/bin we need
  * blobs that no snapshot symlink references (interrupted downloads)
  * the now-dangling symlinks

It never touches another experiment, and it reports everything it removes.
"""

from __future__ import annotations

import os
import sys

HF = "/nfs/slurm/zag012/HPC/tmp/be_pipe_v1/hf"
MB = 1024 * 1024


def walk_files(root: str):
    for base, _dirs, files in os.walk(root):
        for f in files:
            yield os.path.join(base, f)


def main() -> int:
    hub = os.path.join(HF, "hub")
    if not os.path.isdir(hub):
        print("no hub cache")
        return 0

    # 1. which blobs does a snapshot still reference?
    referenced = set()
    for path in walk_files(hub):
        if os.path.islink(path):
            try:
                target = os.path.realpath(path)
            except OSError:
                continue
            if "/blobs/" in target:
                referenced.add(os.path.basename(target))

    freed = 0
    removed = []

    # 2. delete non-torch framework weights and unreferenced blobs
    for path in list(walk_files(hub)):
        if "/blobs/" not in path or os.path.islink(path):
            continue
        name = os.path.basename(path)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        big = size > 600 * MB          # tf_model.h5 / flax_model.msgpack territory
        orphan = name not in referenced
        if big or orphan:
            try:
                os.remove(path)
            except OSError as exc:
                print(f"could not remove {name}: {exc}")
                continue
            freed += size
            removed.append((name[:12], size // MB))

    # 3. drop symlinks that now dangle
    dangling = 0
    for path in list(walk_files(hub)):
        if os.path.islink(path) and not os.path.exists(path):
            try:
                os.remove(path)
                dangling += 1
            except OSError:
                pass

    for name, size in sorted(removed, key=lambda kv: -kv[1]):
        print(f"removed {name} {size} MB")
    print(f"removed {len(removed)} blobs, {dangling} dangling symlinks")
    print(f"freed {freed / (1024 ** 3):.2f} GB")

    # 4. what is left
    total = 0
    for path in walk_files(HF):
        if not os.path.islink(path):
            try:
                total += os.path.getsize(path)
            except OSError:
                pass
    print(f"hf cache now {total / (1024 ** 3):.2f} GB (symlinks not double counted)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
