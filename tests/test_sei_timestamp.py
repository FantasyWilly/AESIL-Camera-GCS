import sys
import struct
import threading
import unittest
from collections import OrderedDict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ground_station.video.sei import UUID, START, escape, unescape, make_sei, read_timestamps, insert_timestamp
from ground_station.video.receiver import RtspReceiver


class SeiTests(unittest.TestCase):
    def test_protocol_and_escaping(self):
        for frame_id, stamp in [(0, 0), (1, 1794960000123456789), (2**64 - 1, 2**64 - 1)]:
            packet = make_sei(frame_id, stamp)
            self.assertEqual(read_timestamps(packet), [(frame_id, stamp)])
            self.assertEqual(read_timestamps(packet[1:]), [(frame_id, stamp)])
            self.assertEqual(unescape(packet[5:]), b'\x05\x21' + UUID + struct.pack('>BQQ', 1, frame_id, stamp) + b'\x80')
        raw = b'\x00\x00\x00\x00\x01\x00\x00\x02\x00\x00\x03'
        self.assertEqual(unescape(escape(raw)), raw)

    def test_insertion_and_unrelated_extended_payload(self):
        prefix = START + b'\x09\xf0' + START + b'\x67\x42'
        vcl = START + b'\x65\x88'
        packet = insert_timestamp(prefix + vcl, 42, 123)
        self.assertEqual(packet, prefix + make_sei(42, 123) + vcl)
        other = START + b'\x06' + escape(b'\x05\xff\x05' + b'x'*260 + b'\x80')
        self.assertEqual(read_timestamps(other + packet), [(42, 123)])
        with self.assertRaises(ValueError):
            insert_timestamp(prefix, 1, 2)

    def test_invalid_payloads(self):
        for rbsp in [b'\xff', b'\x05\x21short', b'\x05\x10' + UUID + b'\x80',
                     b'\x05\x21' + UUID + struct.pack('>BQQ', 2, 1, 2) + b'\x80']:
            with self.assertRaises(ValueError):
                read_timestamps(START + b'\x06' + escape(rbsp))
        self.assertEqual(read_timestamps(START + b'\x65\x88'), [])

    def test_pts_matching_reordering_missing_and_invalid(self):
        gst = SimpleNamespace(CLOCK_TIME_NONE=2**64-1,
            PadProbeType=SimpleNamespace(EVENT_DOWNSTREAM=2), PadProbeReturn=SimpleNamespace(OK=1),
            BufferFlags=SimpleNamespace(DISCONT=1), FlowReturn=SimpleNamespace(OK=1, EOS=0, ERROR=2))
        receiver = SimpleNamespace(Gst=gst, _lock=threading.Lock(), _sei_frames=OrderedDict(),
            _frames={}, timestamp_mode='sei', error=None)
        def encoded(pts, data):
            buffer = SimpleNamespace(pts=pts, get_size=lambda: len(data), extract_dup=lambda *_: data,
                                     has_flags=lambda _: False)
            RtspReceiver._sei(receiver, None, SimpleNamespace(type=1, get_buffer=lambda: buffer))
        encoded(10, make_sei(1, 1_000_000_000))
        encoded(20, make_sei(2, 1_010_000_000))
        encoded(30, START + b'\x65\x88')
        encoded(40, START + b'\x06\x05\x21bad')
        encoded(50, make_sei(5, 1) + make_sei(6, 2))
        frame = np.zeros((80,144,3), np.uint8).tobytes()
        receiver.GstVideo = SimpleNamespace(VideoInfo=SimpleNamespace(new_from_caps=lambda _: SimpleNamespace(
            height=80, width=144, offset=[0], stride=[432])))
        for pts, expected in [(20, 15), (10, 25), (30, None), (40, None), (50, None), (10, None), (999, None)]:
            buffer = SimpleNamespace(pts=pts, get_size=lambda: len(frame), extract_dup=lambda *_: frame)
            sample = SimpleNamespace(get_buffer=lambda: buffer, get_caps=lambda: None)
            with patch('ground_station.video.receiver.time.time_ns', return_value=1_025_000_000):
                self.assertEqual(RtspReceiver._sample(receiver, SimpleNamespace(emit=lambda _: sample)), 1)
            self.assertEqual(receiver._latest[1], expected)
        for pts in range(600):
            encoded(pts, make_sei(pts, 1))
        self.assertLessEqual(len(receiver._sei_frames), 512)


if __name__ == '__main__':
    unittest.main()
