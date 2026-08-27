"""Strict little-endian readers and writers for the frozen HeatRx bundle formats."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

VERSION = 1
GRID_FIELDS = (
    "land_class",
    "albedo",
    "emissivity",
    "admittance",
    "height",
    "sky_view_ground",
    "sky_view_ped",
    "canopy_frac",
    "porosity",
    "f_veg",
    "population",
    "q_anth",
    "road_class",
    "building_id",
    "height_inferred",
)
_DTYPES = {0: np.dtype("u1"), 1: np.dtype("<i2"), 2: np.dtype("<f4"), 3: np.dtype("<i4")}


class BundleFormatError(ValueError):
    """Raised when a bundle is truncated, incompatible, or internally inconsistent."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GridHeader:
    width: int
    height: int
    cell_size_m: float
    epsg: int
    origin_east: float
    origin_north: float
    scene_epoch_utc: int
    block_id_hash: int


def block_id_hash(block_id: str) -> int:
    """64-bit FNV-1a, matching the format contract."""
    value = 0xCBF29CE484222325
    for byte in block_id.encode("utf-8"):
        value ^= byte
        value = (value * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return value


def _header(data: bytes, magic: bytes, minimum: int) -> None:
    if len(data) < minimum:
        raise BundleFormatError("TRUNCATED", f"{magic.decode()} file is truncated")
    if data[:4] != magic:
        raise BundleFormatError("WRONG_MAGIC", f"expected {magic!r}, received {data[:4]!r}")
    version = struct.unpack_from("<I", data, 4)[0]
    if version != VERSION:
        raise BundleFormatError("WRONG_VERSION", f"unsupported version {version}")


def write_grid(
    path: Path,
    *,
    header: GridHeader,
    fields: dict[str, np.ndarray],
) -> None:
    if tuple(fields) != GRID_FIELDS:
        raise BundleFormatError("FIELD_ORDER", "grid fields must use the frozen order")
    count = header.width * header.height
    encodings = {
        "land_class": (0, 1.0, 0.0),
        "albedo": (0, 1 / 255, 0.0),
        "emissivity": (0, 0.15 / 255, 0.85),
        "admittance": (2, 1.0, 0.0),
        "height": (2, 1.0, 0.0),
        "sky_view_ground": (0, 1 / 255, 0.0),
        "sky_view_ped": (0, 1 / 255, 0.0),
        "canopy_frac": (0, 1 / 255, 0.0),
        "porosity": (0, 1 / 255, 0.0),
        "f_veg": (0, 1 / 255, 0.0),
        "population": (2, 1.0, 0.0),
        "q_anth": (2, 1.0, 0.0),
        "road_class": (0, 1.0, 0.0),
        "building_id": (3, 1.0, 0.0),
        "height_inferred": (0, 1.0, 0.0),
    }
    table_size = len(fields) * 32
    offset = 128 + table_size
    table = bytearray()
    blobs = bytearray()
    for name, values in fields.items():
        array = np.asarray(values).reshape(-1)
        if array.size != count:
            raise BundleFormatError(
                "FIELD_SIZE", f"{name} has {array.size} values, expected {count}"
            )
        dtype_code, scale, add = encodings[name]
        if dtype_code == 0 and scale != 1.0:
            raw = np.rint((array - add) / scale).clip(0, 255).astype("u1")
        else:
            raw = array.astype(_DTYPES[dtype_code])
        table.extend(
            struct.pack(
                "<16sBB2xffI", name.encode().ljust(16, b"\0"), dtype_code, 0, scale, add, offset
            )
        )
        payload = raw.tobytes()
        blobs.extend(payload)
        offset += len(payload)
    packed = struct.pack(
        "<4sIIIfiddqIQ68s",
        b"HRXG",
        VERSION,
        header.width,
        header.height,
        header.cell_size_m,
        header.epsg,
        header.origin_east,
        header.origin_north,
        header.scene_epoch_utc,
        len(fields),
        header.block_id_hash,
        b"",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(packed + table + blobs)


def read_grid(path: Path) -> tuple[GridHeader, dict[str, np.ndarray]]:
    data = path.read_bytes()
    _header(data, b"HRXG", 128)
    width, height = struct.unpack_from("<II", data, 8)
    cell_size_m = struct.unpack_from("<f", data, 16)[0]
    epsg = struct.unpack_from("<i", data, 20)[0]
    origin_east, origin_north = struct.unpack_from("<dd", data, 24)
    scene_epoch_utc = struct.unpack_from("<q", data, 40)[0]
    n_fields = struct.unpack_from("<I", data, 48)[0]
    block_hash = struct.unpack_from("<Q", data, 52)[0]
    if 128 + n_fields * 32 > len(data):
        raise BundleFormatError("TRUNCATED", "grid field table is truncated")
    fields: dict[str, np.ndarray] = {}
    count = width * height
    for index in range(n_fields):
        entry = 128 + index * 32
        name = data[entry : entry + 16].split(b"\0", 1)[0].decode("ascii")
        dtype_code = data[entry + 16]
        if dtype_code not in _DTYPES:
            raise BundleFormatError("DTYPE", f"unknown dtype {dtype_code} for {name}")
        scale, add, offset = struct.unpack_from("<ffI", data, entry + 20)
        dtype = _DTYPES[dtype_code]
        end = offset + count * dtype.itemsize
        if end > len(data):
            raise BundleFormatError("TRUNCATED", f"grid field {name} is truncated")
        raw = np.frombuffer(data, dtype=dtype, count=count, offset=offset).copy()
        fields[name] = raw.astype(np.float64) * scale + add
    if tuple(fields) != GRID_FIELDS:
        raise BundleFormatError("FIELD_ORDER", "grid fields differ from the frozen contract")
    return (
        GridHeader(
            width,
            height,
            cell_size_m,
            epsg,
            origin_east,
            origin_north,
            scene_epoch_utc,
            block_hash,
        ),
        fields,
    )


def read_response(path: Path, expected_magic: bytes) -> dict:
    data = path.read_bytes()
    _header(data, expected_magic, 32)
    width, height = struct.unpack_from("<II", data, 8)
    if expected_magic in {b"HRXS", b"HRXE"}:
        n_tools = struct.unpack_from("<I", data, 16)[0]
        block_hash, wind_dir = struct.unpack_from("<QI", data, 20)
        offset = 32 + n_tools * 16
        if offset > len(data):
            raise BundleFormatError("TRUNCATED", "response tool table is truncated")
        tools = tuple(
            data[32 + index * 16 : 48 + index * 16].split(b"\0", 1)[0].decode("ascii")
            for index in range(n_tools)
        )
        expected = n_tools * width * height
        if offset + expected * 4 != len(data):
            raise BundleFormatError("FIELD_SIZE", "response data length is invalid")
        values = np.frombuffer(data, dtype="<f4", offset=offset).copy().reshape(n_tools, -1)
        return {
            "width": width,
            "height": height,
            "hash": block_hash,
            "wind_dir": wind_dir,
            "tools": tools,
            "values": values,
        }
    if expected_magic == b"HRXV":
        block_hash, wind_dir = struct.unpack_from("<QI", data, 16)
        values = np.frombuffer(data, dtype="<f4", offset=32).copy()
        if values.size != width * height:
            raise BundleFormatError("FIELD_SIZE", "vent data length is invalid")
        return {
            "width": width,
            "height": height,
            "hash": block_hash,
            "wind_dir": wind_dir,
            "values": values,
        }
    raise BundleFormatError("UNSUPPORTED", f"unsupported response magic {expected_magic!r}")


def read_kernels(path: Path) -> dict:
    data = path.read_bytes()
    _header(data, b"HRXK", 64)
    width, height, n_patches = struct.unpack_from("<III", data, 8)
    scale = struct.unpack_from("<f", data, 20)[0]
    block_hash = struct.unpack_from("<Q", data, 24)[0]
    wind_dir = struct.unpack_from("<I", data, 32)[0]
    min_captured, mean_captured = struct.unpack_from("<ff", data, 36)
    cell_count = width * height
    lookup_end = 64 + cell_count * 4
    index_end = lookup_end + n_patches * 16
    if index_end > len(data):
        raise BundleFormatError("TRUNCATED", "kernel lookup or index is truncated")
    lookup = np.frombuffer(data, dtype="<i4", count=cell_count, offset=64).copy()
    patches = []
    blob_offset = index_end
    for slot in range(n_patches):
        offset = lookup_end + slot * 16
        cell, x0, y0, patch_width, patch_height, data_offset = struct.unpack_from(
            "<IhhHHI", data, offset
        )
        length = patch_width * patch_height
        start = blob_offset + data_offset
        end = start + length * 2
        if end > len(data):
            raise BundleFormatError("TRUNCATED", f"kernel patch {slot} is truncated")
        values = (
            np.frombuffer(data, dtype="<i2", count=length, offset=start)
            .astype(np.float64)
            .reshape(patch_height, patch_width)
            * scale
        )
        patches.append((cell, x0, y0, patch_width, patch_height, values))
    if np.any((lookup < -1) | (lookup >= n_patches)):
        raise BundleFormatError("LOOKUP", "kernel lookup contains an invalid slot")
    return {
        "width": width,
        "height": height,
        "hash": block_hash,
        "wind_dir": wind_dir,
        "min_captured": min_captured,
        "mean_captured": mean_captured,
        "lookup": lookup,
        "patches": patches,
    }


def read_legality(path: Path) -> dict:
    data = path.read_bytes()
    _header(data, b"HRXL", 32)
    width, height, n_tools = struct.unpack_from("<III", data, 8)
    block_hash = struct.unpack_from("<Q", data, 20)[0]
    stride = (width * height + 7) // 8
    if len(data) != 32 + n_tools * stride:
        raise BundleFormatError("FIELD_SIZE", "legality data length is invalid")
    packed = np.frombuffer(data, dtype="u1", offset=32).reshape(n_tools, stride)
    values = np.unpackbits(packed, axis=1, bitorder="little")[:, : width * height].astype(bool)
    return {"width": width, "height": height, "hash": block_hash, "values": values}


def write_kernels(
    path: Path,
    bundle,
    block_hash: int,
    wind_dir_deg: int,
    scale: float = 1e-3,
) -> None:
    ordered = sorted(bundle.patches.values(), key=lambda patch: patch.cell)
    captured = np.asarray([patch.captured for patch in ordered], dtype=np.float64)
    header = struct.pack(
        "<4sIIIIfQIff20s",
        b"HRXK",
        VERSION,
        bundle.width,
        bundle.height,
        len(ordered),
        scale,
        block_hash,
        int(wind_dir_deg) % 360,
        float(captured.min()) if captured.size else 1.0,
        float(captured.mean()) if captured.size else 1.0,
        b"",
    )
    lookup = np.full(bundle.width * bundle.height, -1, dtype="<i4")
    index = bytearray()
    blob = bytearray()
    for slot, patch in enumerate(ordered):
        lookup[patch.cell] = slot
        offset = len(blob)
        quantized = np.rint(np.asarray(patch.values) / scale)
        if np.any((quantized < -32768) | (quantized > 32767)):
            raise BundleFormatError("QUANTIZATION", f"kernel patch {patch.cell} exceeds int16")
        blob.extend(quantized.astype("<i2").tobytes())
        index.extend(
            struct.pack(
                "<IhhHHI",
                patch.cell,
                patch.x0,
                patch.y0,
                patch.width,
                patch.height,
                offset,
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + lookup.tobytes() + index + blob)


def write_tool_response(
    path: Path,
    magic: bytes,
    values: np.ndarray,
    tools: tuple[str, ...],
    width: int,
    height: int,
    block_hash: int,
    wind_dir_deg: int,
) -> None:
    if magic not in {b"HRXS", b"HRXE"}:
        raise BundleFormatError("UNSUPPORTED", "tool response magic must be HRXS or HRXE")
    values = np.asarray(values, dtype=np.float32)
    if values.shape != (len(tools), width * height):
        raise BundleFormatError("FIELD_SIZE", "tool response shape is invalid")
    header = struct.pack(
        "<4sIIIIQI", magic, VERSION, width, height, len(tools), block_hash, wind_dir_deg % 360
    )
    table = b"".join(tool.encode().ljust(16, b"\0") for tool in tools)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + table + values.astype("<f4").tobytes())


def write_vent_response(
    path: Path,
    values: np.ndarray,
    width: int,
    height: int,
    block_hash: int,
    wind_dir_deg: int,
) -> None:
    values = np.asarray(values, dtype=np.float32).reshape(-1)
    if values.size != width * height:
        raise BundleFormatError("FIELD_SIZE", "vent response shape is invalid")
    header = struct.pack(
        "<4sIIIQII", b"HRXV", VERSION, width, height, block_hash, wind_dir_deg % 360, 0
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + values.astype("<f4").tobytes())


def write_legality(
    path: Path, legal: np.ndarray, width: int, height: int, block_hash: int
) -> None:
    legal = np.asarray(legal, dtype=bool)
    if legal.ndim != 2 or legal.shape[1] != width * height:
        raise BundleFormatError("FIELD_SIZE", "legality shape is invalid")
    header = struct.pack(
        "<4sIIIIQI", b"HRXL", VERSION, width, height, legal.shape[0], block_hash, 0
    )
    packed = np.packbits(legal, axis=1, bitorder="little")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + packed.tobytes())


def write_kernel_bundle(
    root: Path,
    bundle,
    block_hash: int,
    wind_dir_deg: int,
    *,
    include_legality: bool = True,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    write_kernels(root / "kernels.bin", bundle, block_hash, wind_dir_deg)
    write_tool_response(
        root / "source.bin",
        b"HRXS",
        bundle.source,
        bundle.tools,
        bundle.width,
        bundle.height,
        block_hash,
        wind_dir_deg,
    )
    write_tool_response(
        root / "exposure.bin",
        b"HRXE",
        bundle.exposure,
        bundle.tools,
        bundle.width,
        bundle.height,
        block_hash,
        wind_dir_deg,
    )
    write_vent_response(
        root / "vent.bin",
        bundle.vent,
        bundle.width,
        bundle.height,
        block_hash,
        wind_dir_deg,
    )
    if include_legality:
        write_legality(
            root / "legality.bin",
            np.isfinite(bundle.source),
            bundle.width,
            bundle.height,
            block_hash,
        )
        validate_response_bundle(root)


def validate_response_bundle(root: Path) -> None:
    source = read_response(root / "source.bin", b"HRXS")
    exposure = read_response(root / "exposure.bin", b"HRXE")
    vent = read_response(root / "vent.bin", b"HRXV")
    legality = read_legality(root / "legality.bin")
    identity = (source["width"], source["height"], source["hash"])
    if any(
        (item["width"], item["height"], item["hash"]) != identity
        for item in (exposure, vent, legality)
    ):
        raise BundleFormatError("IDENTITY", "response file dimensions or block hashes disagree")
    if source["tools"] != exposure["tools"]:
        raise BundleFormatError("TOOL_ORDER", "source and exposure tool tables disagree")
    source_legal = np.isfinite(source["values"])
    if not np.array_equal(source_legal, np.isfinite(exposure["values"])):
        raise BundleFormatError("NAN_MASK", "source and exposure NaN masks disagree")
    if not np.array_equal(source_legal, legality["values"]):
        raise BundleFormatError("LEGALITY", "legality bits disagree with response NaN masks")
