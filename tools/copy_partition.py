"""Copies one partition of a disk into a file, reading only. Needs admin rights for the raw disk.

Usage: python copy_partition.py <disk number> <offset bytes> <size bytes> <output file>
"""
import sys

disk, offset, size, out = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
chunk = 4 * 1024 * 1024
try:
    with open(rf"\\.\PhysicalDrive{disk}", "rb", buffering=0) as src, open(out, "wb") as dst:
        src.seek(offset)
        left = size
        while left:
            data = src.read(min(chunk, left))
            if not data:
                raise SystemExit(f"disk ended early, {size - left} of {size} bytes copied")
            dst.write(data)
            left -= len(data)
    print(f"copied {size} bytes")
except Exception as e:
    with open(out + ".error.txt", "w") as f:
        f.write(repr(e))
    raise
