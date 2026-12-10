#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
File   : camera_communication.py
author : FantasyWilly
email  : bc697522h04@gmail.com

檔案大綱 : 
    A. 建立 / 關閉 TCP 連線
    B. 接收 回傳資訊
"""

# Python
import socket
import threading
import time
from typing import List

from camera_lib.ktg.decoder import ReceiveMsg


from camera_lib.telemetry import GimbalTelemetry

# -------------------- [CommunicationController] 用於連接、發送指令和接收響應 --------------------
class CommunicationController:
    def __init__(
        self,
        ip: str,
        port: int,
        width: int = 0,
        height: int = 0,
        timeout: float = 5.0,
        telemetry_timeout: float = 3.0,
    ):
        """
        - 說明 [CommunicationController]
            1. 接收 IP, Port 參數
            2. 管理 TCP 連線
            3. 發送 控制命令

        Args:
            ip (str)                  : 目標主機 IP
            port (int)                : 目標主機 Port
            timeout (float, [可動參數]) : Socket 超時時間 (預設 5 秒)
        """

        self.ip = ip
        self.port = port
        self.width = width
        self.height = height
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(timeout)

        # Serialize writes, but do not block controls while waiting for telemetry.
        self.lock = threading.Lock()
        self._receive_lock = threading.Lock()
        self.recv_buffer = bytearray()

        # 雲台資訊
        self.gimbal_msg = ReceiveMsg()
        self._telemetry_lock = threading.Lock()
        self._telemetry = None
        self.telemetry_timeout = telemetry_timeout
        self._connected_at = None
        self._closed = threading.Event()
        self.link_error = None

    # ---------- (connect) 開啟 TCP連接 ----------
    def connect(self) -> None:
        self.sock.connect((self.ip, self.port))
        self._connected_at = time.monotonic()
        print(f"已連接到 GCU: {self.ip}:{self.port}")

    # ---------- (disconnect) 關閉 TCP連接 ----------
    def disconnect(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # Already closed, reset by the peer, or never connected.
        finally:
            self.sock.close()
        print("連接已關閉")

    def get_link_error(self):
        if self.link_error:
            return self.link_error
        if self._connected_at is not None and not self._closed.is_set():
            snapshot = self.get_telemetry()
            last_received = snapshot.received_at if snapshot else self._connected_at
            if time.monotonic() - last_received >= self.telemetry_timeout:
                self._fail(f"超過 {self.telemetry_timeout:g} 秒未收到有效 GCU 回傳")
        return self.link_error

    def _fail(self, reason):
        if not self._closed.is_set():
            self.link_error = str(reason)
            self.disconnect()

    # ---------- (send_command) 發送 控制命令 ----------
    def send_command(self, cmd_bytes):
        error = self.get_link_error()
        if error or self._closed.is_set():
            raise ConnectionError(error or "GCU 連線已關閉")
        try:
            with self.lock:
                self.sock.sendall(cmd_bytes)
            print("[發送狀態]: 成功")
            print("-----------------------------")
        except socket.error as e:
            self._fail(f"GCU 發送失敗：{e}")
            raise ConnectionError(self.link_error or str(e)) from e

    # ---------- (send_command) 發送 回傳命令 ----------
    def loop_send_command(self, loop_cmd_bytes):
        # Only one request/reader may consume telemetry at a time.
        with self._receive_lock:
            return self._request_telemetry(loop_cmd_bytes)

    def _request_telemetry(self, loop_cmd_bytes):
        if self.get_link_error() or self._closed.is_set():
            return b""
        response = b""
        try:
            with self.lock:
                self.sock.sendall(loop_cmd_bytes)
            response = self.sock.recv(256)
            if not response:
                self._fail("GCU 已關閉 TCP 連線")
        except socket.timeout:
            self.get_link_error()
            return b""
        except socket.error as e:
            self._fail(f"GCU 通訊中斷：{e}")
            return response

        for packet in self._extract_packets(response):
            self._decode_and_publish(packet)

        return response

    # ---------- (_extract_packets) 從回傳資料取出完整封包 ----------
    def _extract_packets(
        self,
        data: bytes,
        packet_size: int = 32,
        header: bytes = b'\x4B\x4B',
    ) -> List[bytes]:
        packets = []

        if not data:
            return packets

        self.recv_buffer.extend(data)

        while len(self.recv_buffer) >= packet_size:
            start_idx = self.recv_buffer.find(header)
            if start_idx == -1:
                self.recv_buffer.clear()
                break

            if start_idx > 0:
                del self.recv_buffer[:start_idx]

            if len(self.recv_buffer) < packet_size:
                break

            packet = bytes(self.recv_buffer[:packet_size])
            del self.recv_buffer[:packet_size]
            packets.append(packet)

        return packets

    # ---------- (_decode_and_publish) 解碼封包並處理回傳資料 ----------
    def _decode_and_publish(self, packet: bytes) -> bool:
        if len(packet) != 32 or not packet.startswith(b'\x4B\x4B'):
            return False
        decoded = ReceiveMsg()
        if not decoded.parse(packet, len(packet), decoded):
            print("無法解析資料")
            return False
        snapshot = GimbalTelemetry(
            roll=float(decoded.rollAngle), yaw=float(decoded.yawAngle),
            pitch=float(decoded.pitchAngle), zoom=float(decoded.eoZoom),
            received_at=time.monotonic(),
        )
        with self._telemetry_lock:
            self.gimbal_msg = decoded
            self._telemetry = snapshot
        return True

    def get_telemetry(self):
        """Return one complete decoded packet without blocking on socket I/O."""
        with self._telemetry_lock:
            return self._telemetry

    # ---------- (recv_packets) 接收 回傳資訊 ----------
    @staticmethod
    def recv_packets(sock, packet_size=32, header=b'\x4B\x4B'):
        """
        - 說明 (recv_packets)
            從 socket 中接收資料並提取完整封包

        Args:
            sock:           已連線的 socket 物件
            packet_size:    每個封包的位元組數
            header:         封包起始的標識位元
        """
        
        # 建立資料緩衝區
        buffer = bytearray()  
        while True:
            data = sock.recv(256)
            if not data:
                break
            buffer.extend(data)

            # 當緩衝區內資料足夠一個封包時，開始尋找封包頭
            while len(buffer) >= packet_size:
                start_idx = buffer.find(header)
                if start_idx == -1:
                    buffer = bytearray()
                    break
                
                # 刪除封包頭前的雜訊資料
                if start_idx > 0:
                    del buffer[:start_idx]  
                
                # 資料不足完整封包則等待更多資料
                if len(buffer) < packet_size:
                    break

                # 提取出一個完整封包
                packet = buffer[:packet_size]
                del buffer[:packet_size]
                yield packet         
