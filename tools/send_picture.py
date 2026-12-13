"""Show one JPEG picture on the case screen, or print the screen's USB details.

Usage:
  python send_picture.py info            print the screen's USB details and size
  python send_picture.py <picture.jpg>   show the picture on the screen
"""
import sys

from screen import Screen, ScreenMissing


def main(argument):
    screen = Screen()
    if argument == "info":
        print(screen.device)
        print(f"size: {screen.width} x {screen.height}")
        return
    with open(argument, "rb") as picture:
        jpeg = picture.read()
    screen.show_jpeg(jpeg)
    print(f"sent {len(jpeg)} bytes of JPEG to the {screen.width} x {screen.height} screen")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        main(sys.argv[1])
    except ScreenMissing as error:
        sys.exit(error)
