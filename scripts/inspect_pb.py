"""Full shape inventory of saved GTFS-RT snapshots. Makes NO API calls.

Usage:
    python inspect_pb.py sample_trip_updates.pb sample_vehicle_positions.pb

For each file it prints:
  - every field path that appears anywhere in the feed, with how many times it appears,
    an example value, and (for enums) the distribution of values
  - any UNKNOWN fields (data outside the standard GTFS-RT schema, e.g. agency extensions)
and writes the complete decoded feed to <file>.txt so you can read every entity.
"""
import collections
import sys

from google.protobuf.descriptor import FieldDescriptor
from google.transit import gtfs_realtime_pb2

MAX_ENUM_VALUES = 12


def is_repeated(field):
    # protobuf >= 5.x exposes is_repeated; older versions use label
    if hasattr(field, "is_repeated"):
        return field.is_repeated
    return field.label == FieldDescriptor.LABEL_REPEATED


def walk(msg, path, counts, examples, enums, unknown):
    for field, value in msg.ListFields():
        p = f"{path}.{field.name}" if path else field.name
        repeated = is_repeated(field)
        items = list(value) if repeated else [value]
        key = p + ("[]" if repeated else "")
        counts[key] += len(items)
        for v in items:
            if field.type == FieldDescriptor.TYPE_MESSAGE:
                walk(v, key, counts, examples, enums, unknown)
            elif field.type == FieldDescriptor.TYPE_ENUM:
                enums[key][field.enum_type.values_by_number[v].name] += 1
            elif key not in examples:
                examples[key] = repr(v)[:60]


def unknown_fields_check(raw_bytes):
    """Re-parse and count unknown fields via the pure-python API when available."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(raw_bytes)
    found = collections.Counter()

    def rec(m, path):
        try:
            from google.protobuf import unknown_fields
            uf = unknown_fields.UnknownFieldSet(m)
            if len(uf):
                found[path or "<root>"] += len(uf)
        except Exception:
            pass
        for f, v in m.ListFields():
            if f.type == FieldDescriptor.TYPE_MESSAGE:
                items = list(v) if is_repeated(f) else [v]
                for it in items:
                    rec(it, f"{path}.{f.name}" if path else f.name)

    rec(feed, "")
    return found


for path in sys.argv[1:]:
    raw = open(path, "rb").read()
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(raw)

    counts, examples = collections.Counter(), {}
    enums = collections.defaultdict(collections.Counter)
    unknown = collections.Counter()
    walk(feed, "", counts, examples, enums, unknown)

    print(f"\n=== {path}  ({len(raw)/1024:.0f} KB, {len(feed.entity)} entities) ===")
    print(f"{'field path':70} {'count':>8}  example / values")
    for key in sorted(counts):
        extra = ""
        if key in enums:
            vals = enums[key].most_common(MAX_ENUM_VALUES)
            extra = ", ".join(f"{k}={n}" for k, n in vals)
        elif key in examples:
            extra = examples[key]
        print(f"{key:70} {counts[key]:>8}  {extra}")

    uf = unknown_fields_check(raw)
    if uf:
        print("\nUNKNOWN FIELDS (outside the standard schema):")
        for k, n in uf.most_common():
            print(f"  {k}: {n}")
    else:
        print("\nNo unknown fields: everything in the file is covered by the standard GTFS-RT schema.")

    out = path + ".txt"
    with open(out, "w", encoding="utf-8") as f:
        f.write(str(feed))
    print(f"Full decoded feed written to {out}")
