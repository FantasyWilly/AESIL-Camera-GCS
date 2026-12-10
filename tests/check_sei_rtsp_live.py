import sys, threading, time
import numpy as np
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstRtspServer', '1.0')
from gi.repository import Gst, GstRtspServer, GLib
from ground_station.video.receiver import RtspReceiver
from ground_station.video.sei import insert_timestamp
from ground_station.video.stream import CameraStreamController

def main():
    Gst.init(None)
    server = GstRtspServer.RTSPServer.new()
    server.set_address('127.0.0.1')
    server.set_service('0')
    factory = GstRtspServer.RTSPMediaFactory.new()
    factory.set_launch(
        '( videotestsrc is-live=true ! video/x-raw,width=320,height=240,framerate=30/1 ! '
        'x264enc tune=zerolatency ! video/x-h264,stream-format=byte-stream,alignment=au ! '
        'appsink name=encoded emit-signals=true sync=false '
        'appsrc name=marked is-live=true format=time '
        'caps=video/x-h264,stream-format=byte-stream,alignment=au ! rtph264pay name=pay0 pt=96 )')
    def configure(factory, media):
        element = media.get_element()
        source = element.get_by_name('marked')
        counter = [0]
        origin = [None]
        def push(sink):
            sample = sink.emit('pull-sample')
            if sample is None:
                return Gst.FlowReturn.EOS
            original = sample.get_buffer()
            if origin[0] is None:
                origin[0] = original.pts
            raw = insert_timestamp(original.extract_dup(0, original.get_size()),
                                   counter[0], time.time_ns())
            counter[0] += 1
            buffer = Gst.Buffer.new_allocate(None, len(raw), None)
            buffer.fill(0, raw)
            buffer.pts = original.pts - origin[0]
            buffer.dts = buffer.pts
            buffer.duration = original.duration
            return source.emit('push-buffer', buffer)
        element.get_by_name('encoded').connect('new-sample', push)
    factory.connect('media-configure', configure)
    server.get_mount_points().add_factory('/test', factory)
    source_id = server.attach(None)
    assert source_id, 'Cannot bind local test RTSP server'
    loop = GLib.MainLoop(); thread = threading.Thread(target=loop.run); thread.start()
    receiver = None
    try:
        receiver = RtspReceiver(f'rtsp://127.0.0.1:{server.get_bound_port()}/test')
        deadline = time.monotonic() + 18
        count = 0; latencies = []
        while time.monotonic() < deadline:
            item = receiver.read()
            assert not receiver.error, receiver.error
            if item:
                frame, latency, received_at = item
                assert frame.shape == (240, 320, 3)
                count += 1
                if latency is not None:
                    latencies.append(latency)
                    if len(latencies) >= 10:
                        break
            time.sleep(.02)
        assert count >= 10, count
        assert len(latencies) >= 10, len(latencies)
        assert all(0 <= x < 5000 for x in latencies), latencies
        print('PASS: H264 RTSP decoding and SEI timestamps; latency range:', min(latencies), max(latencies))
        receiver.close()
        receiver = None
        controller = CameraStreamController(f'rtsp://127.0.0.1:{server.get_bound_port()}/test')
        try:
            controller.start()
            deadline = time.monotonic() + 8
            received = 0
            while time.monotonic() < deadline:
                frame = controller.read_frame()
                if frame is not None:
                    assert frame.shape == (240, 320, 3)
                    assert controller.latency_ms is not None, controller.latency_text()
                    received += 1
                    if received >= 10:
                        break
                time.sleep(.016)
            assert received >= 10, received
            print('PASS: process-isolated controller received 10 timestamped frames;', controller.latency_text())
        finally:
            controller.stop()
    finally:
        if receiver: receiver.close()
        loop.quit(); thread.join(timeout=2)
        GLib.source_remove(source_id)

if __name__ == '__main__':
    main()
