"""Version-1 user_data_unregistered timestamps in H.264 Annex B access units."""
import re
import struct
import uuid

UUID = uuid.UUID("c852787a-d31a-4a4a-8275-8de2726d741a").bytes
START = b"\x00\x00\x00\x01"


def nals(data):
    markers = list(re.finditer(b"\x00\x00\x00\x01|\x00\x00\x01", data))
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(data)
        yield marker.start(), data[marker.end():end]


def escape(rbsp):
    output = bytearray()
    zeros = 0
    for value in rbsp:
        if zeros >= 2 and value <= 3:
            output.append(3)
            zeros = 0
        output.append(value)
        zeros = zeros + 1 if value == 0 else 0
    return bytes(output)


def unescape(ebsp):
    output = bytearray()
    zeros = 0
    for value in ebsp:
        if zeros >= 2 and value == 3:
            zeros = 0
            continue
        output.append(value)
        zeros = zeros + 1 if value == 0 else 0
    return bytes(output)


def make_sei(frame_id, received_ns):
    payload = UUID + struct.pack(">BQQ", 1, frame_id, received_ns)
    return START + b"\x06" + escape(bytes([5, len(payload)]) + payload + b"\x80")


def read_timestamps(data):
    result = []
    for _, nal in nals(data):
        if not nal or nal[0] & 31 != 6:
            continue
        rbsp = unescape(nal[1:]).rstrip(b"\x00")
        offset = 0
        while offset < len(rbsp) and rbsp[offset:] != b"\x80":
            fields = []
            for _ in range(2):
                value = 0
                while offset < len(rbsp) and rbsp[offset] == 255:
                    value += 255
                    offset += 1
                if offset >= len(rbsp):
                    raise ValueError("SEI header truncated")
                value += rbsp[offset]
                offset += 1
                fields.append(value)
            kind, size = fields
            payload = rbsp[offset:offset + size]
            if len(payload) != size:
                raise ValueError("SEI payload truncated")
            offset += size
            if kind == 5 and payload[:16] == UUID:
                if len(payload) != 33:
                    raise ValueError("Invalid timestamp payload size")
                version, frame_id, received_ns = struct.unpack(">BQQ", payload[16:])
                if version != 1:
                    raise ValueError("Unknown timestamp version")
                result.append((frame_id, received_ns))
        if rbsp[offset:] != b"\x80":
            raise ValueError("Missing SEI trailing bits")
    return result


def insert_timestamp(data, frame_id, received_ns):
    position = next((offset for offset, nal in nals(data)
                     if nal and 1 <= (nal[0] & 31) <= 5), None)
    if position is None:
        raise ValueError("No VCL NAL in access unit")
    return data[:position] + make_sei(frame_id, received_ns) + data[position:]
