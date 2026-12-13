"""The Waveshare 5inch USB Monitor in USB picture mode: find it and show JPEG pictures on it.

Protocol from github.com/chuanjinpang/t113_usb_display_kernel_driver_module (f_udisp.c):
one bulk write of a 16-byte header and the JPEG; the screen takes a packet shorter than
512 bytes as the end of the picture.
"""
import re
import struct

import libusb_package
import usb.core
import usb.util

VENDOR_ID = 0x303A
PRODUCT_ID = 0x2986
TYPE_JPEG = 3
HEADER = struct.Struct("<HBBHHHHI")
PACKET = 512
FRAME_ID_BITS = 10
TIMEOUT_MS = 5000


class ScreenMissing(Exception):
    pass


def _crc16_modbus_table():
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
        table.append(crc)
    return table


CRC_TABLE = _crc16_modbus_table()


def crc16_modbus(data):
    crc = 0xFFFF
    for byte in data:
        crc = (crc >> 8) ^ CRC_TABLE[(crc ^ byte) & 0xFF]
    return crc


class Screen:
    def __init__(self):
        self.device = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID,
                                    backend=libusb_package.get_libusb1_backend())
        if self.device is None:
            raise ScreenMissing("screen not found in picture mode (USB 303a:2986)")
        try:
            product = self.device.product or ""
        except ValueError as error:
            raise ScreenMissing(f"screen found but not answering yet, as while it is plugged in or out ({error})")
        size = re.search(r"_R(\d+)x(\d+)_", product)
        if not size:
            raise SystemExit(f"no size in the screen's product name {product!r}")
        self.width, self.height = int(size[1]), int(size[2])
        self._configure()
        self.endpoint = usb.util.find_descriptor(
            self.device.get_active_configuration()[(0, 0)],
            custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
        self.frame_id = 0

    def _configure(self):
        """Windows may refuse to set the configuration of a screen with more than one function (pictures and a serial
        port); it has already set the only one there is, so that one is used."""
        try:
            self.device.set_configuration()
        except (usb.core.USBError, NotImplementedError):
            self.device.get_active_configuration()

    def show_jpeg(self, jpeg):
        if (HEADER.size + len(jpeg)) % PACKET == 0:
            jpeg += b"\0"
        self.frame_id = (self.frame_id + 1) % (1 << FRAME_ID_BITS)
        header = HEADER.pack(crc16_modbus(jpeg), TYPE_JPEG, 0, 0, 0, self.width, self.height,
                             (len(jpeg) << FRAME_ID_BITS) | self.frame_id)
        self.endpoint.write(header + jpeg, timeout=TIMEOUT_MS)

    def close(self):
        usb.util.dispose_resources(self.device)
