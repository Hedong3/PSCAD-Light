"""Read small X4 legacy .inf + numbered EMTDC text shards without rounding."""
from decimal import Decimal, InvalidOperation
import math
from pathlib import PurePosixPath
import re

from .store import decode_text


def index(data):
    channels = []
    for line in decode_text(data).splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r'\s*PGB\s*\(\s*(\d+)\s*\)\s+(.+)', line, re.I)
        n = len(channels) + 1
        if not match or int(match[1]) != n:
            raise ValueError("unresolved PGB index")
        fields = dict(re.findall(r'(\w+)\s*=\s*"((?:[^"]|"")*)"', match[2]))
        channels.append(dict(pgb=n, name=fields["Desc"], group=fields.get("Group"),
                             units=fields.get("Units"), raw=line))
    if not channels:
        raise ValueError("empty index")
    return channels


def rows(data, width):
    lines = data.decode("ascii").splitlines()
    if lines and len(lines[0]) == 72 and re.fullmatch("[A-Za-z][ -~]* +", lines[0]):
        lines.pop(0)
    result = []
    times = []
    for line in lines:
        fields = line.split()
        if not fields:
            continue
        numbers = [Decimal(x) for x in fields]
        if len(numbers) != width + 1 or not all(x.is_finite() for x in numbers):
            raise ValueError("invalid row")
        if times and numbers[0] <= times[-1]:
            raise ValueError("time order")
        times.append(numbers[0])
        result.append(fields)
    if not result:
        raise ValueError("empty shard")
    return times, result


def _line_constants_report(read_blob, key):
    try:
        data = read_blob(key)
    except (OSError, TypeError, ValueError):
        return False
    return re.match(
        rb" ={53}\r?\n  PSCAD LINE CONSTANTS PROGRAM OUTPUT FILE \(\*\.out\)\r?\n", data
    ) is not None


def _output_stem(filename, project):
    # Review independently checks both EMTDC events against this same Case.
    if filename == "$(Namespace).out":
        if not isinstance(project, str) or not project.strip() or "$(" in project:
            raise ValueError("missing or unresolved Case name")
        return project
    if not isinstance(filename, str) or "$(" in filename:
        raise ValueError("unsupported output filename")
    return PurePosixPath(filename).stem


def read(job, read_blob):
    outputs = job.get("outputs", {})
    settings = job["input"]["settings"]
    table = {}
    issues = []
    summary = dict(issues=issues, complete=False, channels=[], shards=[])
    if not isinstance(settings, dict):
        issues.append("output settings unavailable")
        return summary, table
    indexes = [key for key in outputs if key.lower().endswith(".inf")]
    try:
        key, = indexes
        stem = _output_stem(settings["output_filename"], job.get("project"))
        if PurePosixPath(key).stem.casefold() != stem.casefold():
            raise ValueError("index name")
        channels = index(read_blob(outputs[key]))
    except ValueError as exc:
        if str(exc).startswith("unsupported text encoding"):
            raise
        issues.append("missing, ambiguous, invalid or changed index")
        return summary, table
    except (OSError, KeyError):
        issues.append("missing, ambiguous, invalid or changed index")
        return summary, table
    summary.update(index=key, index_sha256=outputs[key], channels=channels)
    try:
        step = Decimal(str(settings["sample_step"])) / 1_000_000
        duration = Decimal(str(settings["time_duration"]))
        if not (step.is_finite() and duration.is_finite() and step > 0 and duration >= 0):
            raise ValueError("bad settings")
    except (KeyError, ValueError, InvalidOperation):
        issues.append("expected time range unavailable")
        step = None
    expected = set()
    reference = None
    for start in range(0, len(channels), 10):
        name = f"{key[:-4]}_{start // 10 + 1:02d}.out"
        expected.add(name)
        group = channels[start:start + 10]
        item = dict(file=name, sha256=outputs.get(name), pgb=[c["pgb"] for c in group])
        summary["shards"].append(item)
        for i, c in enumerate(group, 1):
            c.update(file=name, column_after_time=i, available=False)
        try:
            times, values = rows(read_blob(outputs[name]), len(group))
        except (OSError, ValueError, KeyError, InvalidOperation):
            issues.append(f"{name}: missing, invalid or digest mismatch")
            continue
        item.update(samples=len(times), first=values[0][0], last=values[-1][0])
        if reference is None:
            reference = times
        elif reference != times:
            issues.append(f"{name}: different time axis")
        if step and (times[-1] != duration or any(
            abs(t - step * i) > step * Decimal("1e-8") for i, t in enumerate(times)
        )):
            issues.append(f"{name}: time coverage")
        for i, c in enumerate(group, 1):
            c["available"] = True
            table[c["pgb"]] = times, values, i
    actual = {k for k in outputs if k.lower().endswith(".out")}
    if not expected <= actual or any(
        not _line_constants_report(read_blob, outputs[name]) for name in actual - expected
    ):
        issues.append("output set mismatch")
    summary["complete"] = not issues
    return summary, table


def channel_stats(table, pgb):
    times = table[pgb[0]][0]
    def _num(raw):
        v = float(raw)
        if not math.isfinite(v):
            raise ValueError("non-finite waveform value")
        return v
    channels = {}
    for i in pgb:
        vals, col = table[i][1], table[i][2]
        if not vals:
            channels[str(i)] = {"count": 0, "min": None, "max": None, "mean": None, "first": None, "last": None}
            continue
        vmin = vmax = first = last = mean = _num(vals[0][col])
        for k, row in enumerate(vals[1:], 2):
            v = _num(row[col])
            mean += (v - mean) / k
            if v < vmin: vmin = v
            if v > vmax: vmax = v
            last = v
        channels[str(i)] = {"count": len(vals), "min": vmin, "max": vmax, "mean": mean, "first": first, "last": last}
    return {"t_start": _num(times[0]) if times else None, "t_end": _num(times[-1]) if times else None, "channels": channels}
