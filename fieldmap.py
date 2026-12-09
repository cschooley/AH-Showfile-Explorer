# Field maps: reverse-engineered layouts of A&H .DAT files, stored as JSON in
# formats/<mixer>/<kind>.json (mixer: qu / sq, kind: scene / library / show).
#
# A map looks like:
# {
#   "description": "Qu scene file (SCENExxx.DAT)",
#   "fields": [
#     {"name": "Name", "offset": "0x0C", "type": "str", "length": 8,
#      "confidence": "confirmed", "notes": "...", "enum": {"1": "Channel"}}
#   ],
#   "checksum": null | {"algorithm": "crc32", "offset": "0x10", "length": 4,
#                       "endian": "little", "range": ["0x14", "end"], "init": 0, "notes": "..."}
# }
#
# Optional per field:
#   "repeat": {"count": 60, "stride": "0xC0", "first": 1, "label": "Ch {n}"}
#       expands to count copies, offset + k * stride, named "<label> <name>"
#       ({n} counts from first). Labels can be listed instead: "labels": ["Ch 1", ...]
#   "transform": "qu-db"   raw u16: 0 = -inf, else (raw - 0x8000) / 256 dB
#   "when": {"offset": "0x08", "in": [6]}   field only applies when that byte has one of these values
import binascii
import json
import os
import struct
import sys

CONFIDENCE = ("confirmed", "likely", "guess")

# type name -> (struct format or None, fixed size or None)
TYPES = {
    "str": (None, None),
    "bytes": (None, None),
    "u8": ("<B", 1), "i8": ("<b", 1),
    "u16le": ("<H", 2), "u16be": (">H", 2), "i16le": ("<h", 2), "i16be": (">h", 2),
    "u32le": ("<I", 4), "u32be": (">I", 4), "i32le": ("<i", 4), "i32be": (">i", 4),
    "f32le": ("<f", 4), "f32be": (">f", 4),
}


def formats_dir():
    """formats/ next to the code (or bundled by PyInstaller)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "formats")


def map_path(mixer, kind):
    return os.path.join(formats_dir(), mixer, f"{kind}.json")


def parse_int(value):
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    return int(str(value), 0)


def load_map(mixer, kind):
    path = map_path(mixer, kind)
    if not mixer or not os.path.exists(path):
        return {"description": f"{mixer} {kind}", "fields": [], "checksum": None}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_map(mixer, kind, fmap):
    path = map_path(mixer, kind)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fmap["fields"].sort(key=lambda fld: (parse_int(fld.get("offset")) is None, parse_int(fld.get("offset")) or 0))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(fmap, f, indent=2)
        f.write("\n")


def expand_fields(fmap):
    """Fields with "repeat" expanded. Returns [(source_index, field)]."""
    out = []
    for i, field in enumerate(fmap.get("fields", [])):
        rep = field.get("repeat")
        offset = parse_int(field.get("offset"))
        if not rep or offset is None:
            out.append((i, field))
            continue
        stride = parse_int(rep["stride"])
        labels = rep.get("labels")
        count = len(labels) if labels else int(rep["count"])
        for k in range(count):
            label = labels[k] if labels else rep.get("label", "#{n}").format(n=k + int(rep.get("first", 1)))
            copy = {key: value for key, value in field.items() if key != "repeat"}
            copy["name"] = f"{label} {field['name']}"
            copy["offset"] = f"0x{offset + k * stride:X}"
            out.append((i, copy))
    return out


def applies(field, data):
    """False when the field's "when" condition rules it out for this file."""
    when = field.get("when")
    if not when:
        return True
    offset = parse_int(when["offset"])
    return offset is not None and offset < len(data) and data[offset] in when["in"]


def field_size(field):
    fmt, size = TYPES.get(field.get("type", "bytes"), (None, None))
    return size if size is not None else int(field.get("length", 1))


def decode(field, data):
    """Decode one field from data. Returns a display string."""
    offset = parse_int(field.get("offset"))
    if offset is None:
        return "(offset unknown)"
    if not applies(field, data):
        return "(n/a for this file)"
    size = field_size(field)
    raw = data[offset:offset + size]
    if len(raw) < size:
        return "(past end of file)"
    ftype = field.get("type", "bytes")
    if ftype == "str":
        return raw.split(b"\0", 1)[0].decode("latin-1")
    if ftype == "bytes":
        return raw.hex(" ").upper()
    value = struct.unpack(TYPES[ftype][0], raw)[0]
    if field.get("transform") == "qu-db":
        return "-inf dB" if value == 0 else f"{(value - 0x8000) / 256:+.2f} dB"
    enum = field.get("enum")
    if enum and str(value) in enum:
        return f"{value} ({enum[str(value)]})"
    return f"{value:g}" if isinstance(value, float) else str(value)


def highlight_fields(fmap, data=None):
    """{label: [(offset, length), ...]} for the hex view, checksum included.
    Repeated fields share one label (and colour)."""
    out = {}
    source = fmap.get("fields", [])
    for i, field in expand_fields(fmap):
        offset = parse_int(field.get("offset"))
        if offset is not None and (data is None or applies(field, data)):
            label = source[i]["name"] + (" (each strip)" if source[i].get("repeat") else "")
            out.setdefault(label, []).append((offset, field_size(field)))
    cs = fmap.get("checksum")
    if cs and cs.get("offset") is not None and cs.get("algorithm") != "none":
        out["Checksum"] = [(parse_int(cs["offset"]), int(cs.get("length", 4)))]
    return out


# --- checksums ---------------------------------------------------------------

def _crc16_ccitt(data, init=0xFFFF):
    crc = init
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def _crc16_modbus(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _crc32_table():
    table = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        table.append(c)
    return table


_CRC32_TABLE = _crc32_table()


def qu_crc(data, init=0):
    """Allen & Heath Qu checksum: CRC-32 table with the running state truncated to
    8 bits after each byte, final XOR 0xFF000000 (only 256 possible values).
    Reverse engineered in https://github.com/cschooley/qu-librarian docs/FORMAT.md"""
    state, idx = init, 0
    for b in data:
        idx = state ^ b
        state = _CRC32_TABLE[idx] & 0xFF
    return _CRC32_TABLE[idx] ^ 0xFF000000


# Algorithms that take an "init" value from the checksum spec
WITH_INIT = {"qu-crc": qu_crc}

# Too slow / too many variants to brute force; must be given explicitly
NOT_SEARCHED = {"qu-crc"}

ALGORITHMS = {
    "qu-crc": qu_crc,
    "sum8": lambda d: sum(d) & 0xFF,
    "sum16": lambda d: sum(d) & 0xFFFF,
    "sum32": lambda d: sum(d) & 0xFFFFFFFF,
    "xor8": lambda d: _xor(d),
    "crc16-ccitt": _crc16_ccitt,
    "crc16-xmodem": lambda d: _crc16_ccitt(d, 0),
    "crc16-modbus": _crc16_modbus,
    "crc32": lambda d: binascii.crc32(d) & 0xFFFFFFFF,
}


def _xor(data):
    x = 0
    for b in data:
        x ^= b
    return x


def _resolve(value, data):
    return len(data) if value in ("end", None) else parse_int(value)


def checksum_range(cs, data):
    """The bytes the checksum covers, with the checksum's own bytes skipped if inside."""
    start, end = (_resolve(v, data) for v in cs.get("range", [0, "end"]))
    covered = bytearray(data[start:end])
    offset, length = parse_int(cs["offset"]), int(cs.get("length", 4))
    if start <= offset < end:
        del covered[offset - start:offset - start + length]
    return bytes(covered)


def compute_checksum(cs, data):
    name = cs["algorithm"]
    if name in WITH_INIT:
        value = WITH_INIT[name](checksum_range(cs, data), parse_int(cs.get("init", 0)) or 0)
    else:
        value = ALGORITHMS[name](checksum_range(cs, data))
    if cs.get("complement"):
        value = (~value) & ((1 << (8 * int(cs.get("length", 4)))) - 1)
    return value


def stored_checksum(cs, data):
    offset, length = parse_int(cs["offset"]), int(cs.get("length", 4))
    return int.from_bytes(data[offset:offset + length], cs.get("endian", "little"))


def verify_checksum(fmap, data):
    """Returns (status, detail): status is 'unknown', 'ok' or 'mismatch'."""
    cs = fmap.get("checksum")
    if cs and cs.get("algorithm") == "none":
        return "none", "This file type has no checksum"
    if not cs or cs.get("algorithm") not in ALGORITHMS or cs.get("offset") is None:
        return "unknown", "No checksum defined in the map yet"
    stored, computed = stored_checksum(cs, data), compute_checksum(cs, data)
    width = 2 * int(cs.get("length", 4))
    detail = f"{cs['algorithm']}: stored 0x{stored:0{width}X}, computed 0x{computed:0{width}X}"
    return ("ok" if stored == computed else "mismatch"), detail


def write_checksum(fmap, data):
    """Return data with the checksum recomputed (for future editing features)."""
    cs = fmap["checksum"]
    offset, length = parse_int(cs["offset"]), int(cs.get("length", 4))
    value = compute_checksum(cs, data).to_bytes(length, cs.get("endian", "little"))
    return data[:offset] + value + data[offset + length:]


def search_checksums(data, offset, length=None):
    """Brute-force helper: which algorithm/range/endianness reproduces the value at offset?

    Tries every algorithm over [0, end) and [offset+length, end) and [0, offset),
    for each plausible length. Returns a list of matching checksum specs.
    """
    matches = []
    for size in ([length] if length else [1, 2, 4]):
        for endian in ("little", "big"):
            stored = int.from_bytes(data[offset:offset + size], endian)
            for start, end in ((0, "end"), (offset + size, "end"), (0, offset)):
                for name in ALGORITHMS:
                    if name in NOT_SEARCHED:
                        continue
                    for complement in (False, True):
                        cs = {"algorithm": name, "offset": offset, "length": size, "endian": endian,
                              "range": [start, end], "complement": complement}
                        try:
                            if compute_checksum(cs, data) == stored:
                                matches.append(cs)
                        except (ValueError, KeyError):
                            pass
            if size == 1:
                break  # endianness is meaningless for one byte
    return matches
