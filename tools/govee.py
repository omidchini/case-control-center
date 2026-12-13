"""Govee lights driven light by light over the local network, in Govee's streaming mode, with the same messages
OpenRGB 1.1 sends.

The lights sit on the IoT network, whose replies do not reach this PC, so everything is sent one way and nothing waits
for an answer. That is also why OpenRGB itself can't drive them light by light: it learns the model from a reply.
"""
import base64
import json
import socket
import time
from functools import reduce

PORT = 4003
STREAMING_ON = (0xBB, 0x00, 0x01, 0xB1, 0x01)
KEEP_STREAMING_SECONDS = 1


def command(name, data):
    return json.dumps({"msg": {"cmd": name, "data": data}}).encode()


def streaming(payload):
    payload = bytes(payload)
    return command("razer", {"pt": base64.b64encode(payload + bytes([reduce(int.__xor__, payload)])).decode()})


class Govee:
    def __init__(self, address, brightness):
        self.address = address
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.streaming_sent = 0.0
        self.sock.sendto(command("turn", {"value": 1}), (address, PORT))
        self.sock.sendto(command("brightness", {"value": brightness}), (address, PORT))

    def show(self, colours):
        if time.monotonic() - self.streaming_sent >= KEEP_STREAMING_SECONDS:
            self.sock.sendto(streaming(STREAMING_ON), (self.address, PORT))
            self.streaming_sent = time.monotonic()
        frame = [0xBB, 0x00, 2 + 3 * len(colours), 0xB0, 0x01, len(colours)]
        self.sock.sendto(streaming(frame + [value for colour in colours for value in colour]), (self.address, PORT))
