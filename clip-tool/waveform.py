"""Read waveform RMS buckets without copying the full recording on each timeline pan."""
from collections import OrderedDict
from threading import Lock
import os

BLOCK = 256
CHUNK = BLOCK * 2048
_indexes = OrderedDict()
_lock = Lock()


def _build_index(stream, length):
    import numpy as np

    # A boundary in any zoom range can be reconstructed from one prefix and up to
    # BLOCK-1 raw samples. Scan the file in chunks so a long live has bounded scratch space.
    energies = np.empty(1 + length // BLOCK, dtype=np.float64)
    energies[0] = 0
    levels = np.empty((length + 96) // 97, dtype=np.float32)
    offset = 0
    stream.seek(0)
    while offset < length:
        data = np.fromfile(stream, dtype=np.float32, count=min(CHUNK, length - offset))
        if not data.size:
            raise OSError("Audio changed while reading the waveform")
        first = (-offset) % 97
        sampled = data[first::97]
        i = (offset + first) // 97
        np.abs(sampled, out=levels[i:i + len(sampled)])
        full = len(data) // BLOCK
        if full:
            blocks = data[:full * BLOCK].reshape(full, BLOCK)
            at = 1 + offset // BLOCK
            energies[at:at + full] = np.einsum("ij,ij->i", blocks, blocks, dtype=np.float64)
        offset += data.size
    np.cumsum(energies, out=energies)
    peak = float(np.percentile(levels, 99.5, overwrite_input=True)) or 1.0
    return energies, peak


def peaks(path, start, end, n):
    import numpy as np

    try:
        stream = path.open("rb")
    except FileNotFoundError:
        return []
    with stream:
        stat = os.fstat(stream.fileno())
        length = stat.st_size // 4
        start, end = max(0, start), min(end, length)
        if n <= 0 or end - start < n:
            return []
        key = (path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        with _lock:
            if key not in _indexes:
                _indexes[key] = _build_index(stream, length)
                if len(_indexes) > 3:
                    _indexes.popitem(last=False)
            _indexes.move_to_end(key)
            energies, peak = _indexes[key]
        width = (end - start) // n
        samples = np.memmap(stream, dtype="float32", mode="r", shape=(length,))
        if width <= BLOCK:
            buckets = samples[start:start + n * width].reshape(n, width)
            power = np.einsum("ij,ij->i", buckets, buckets, dtype=np.float64)
        else:
            edges = start + np.arange(n + 1, dtype=np.int64) * width
            blocks = edges // BLOCK
            cumulative = energies[blocks]
            for i, edge in enumerate(edges):
                tail = samples[blocks[i] * BLOCK:edge]
                cumulative[i] += np.dot(tail, tail)
            power = np.maximum(0, np.diff(cumulative))
        return np.round(np.minimum(np.sqrt(power / width) / (peak * .35), 1), 3).tolist()
