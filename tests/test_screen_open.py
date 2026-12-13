"""Tests for opening the screen (tools/screen.py, connect in tools/live_display.py) when it has a second function."""
import unittest
from unittest import mock

import setup_tools  # noqa: E402,F401
import live_display  # noqa: E402
import screen  # noqa: E402


def two_function_screen():
    device = mock.MagicMock(product="t113udisp1_R800x480_Ejpg5_Ergb16_Ergb32")
    device.set_configuration.side_effect = NotImplementedError("Operation not supported or unimplemented on this platform")
    return device


class ScreenOpenTest(unittest.TestCase):
    def test_uses_the_configuration_windows_set_when_setting_one_is_refused(self):
        device = two_function_screen()
        with mock.patch.object(screen.usb.core, "find", return_value=device), \
                mock.patch.object(screen.libusb_package, "get_libusb1_backend"), \
                mock.patch.object(screen.usb.util, "find_descriptor", return_value="endpoint"):
            opened = screen.Screen()
        self.assertEqual((opened.width, opened.height, opened.endpoint), (800, 480, "endpoint"))

    def test_connect_waits_and_retries_on_any_error(self):
        ready = mock.Mock(width=live_display.layout.WIDTH, height=live_display.layout.HEIGHT)
        with mock.patch.object(live_display, "Screen", side_effect=[NotImplementedError("no driver"), ready]), \
                mock.patch.object(live_display.time, "sleep") as sleep:
            self.assertIs(live_display.connect(), ready)
        sleep.assert_called_once_with(live_display.RECONNECT_SECONDS)


if __name__ == "__main__":
    unittest.main()
