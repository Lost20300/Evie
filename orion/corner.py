"""A small sphere in a corner of the screen, so he can see she heard him from any app.

It's the orb from ui/orb.html, drawn again in Python, because a browser window can't
be see-through and would take the keyboard from whatever he's using. This is a plain
Windows layered window instead: every pixel has its own transparency, clicks go
through it, and it never becomes the active window. It only exists while she's
talking with him, so between conversations it costs nothing.

Her colours are light on black, so each pixel's brightness can also be its opacity.
"""

import ctypes
import math
import threading
import time
from ctypes import wintypes

import numpy as np

from .config import UIConfig

# The same numbers as STATES and RIBBONS in ui/orb.html, so she looks like herself.
STATES = {
    "idle":      {"speed": 0.35, "spread": 0.09, "radius": 1.00, "energy": 0.70, "hue": 0,   "sparkle": 0.6},
    "listening": {"speed": 0.55, "spread": 0.06, "radius": 1.12, "energy": 1.00, "hue": -30, "sparkle": 0.9},
    "thinking":  {"speed": 1.80, "spread": 0.20, "radius": 0.90, "energy": 1.05, "hue": 40,  "sparkle": 1.8},
    "speaking":  {"speed": 0.75, "spread": 0.13, "radius": 1.02, "energy": 1.15, "hue": 15,  "sparkle": 1.1},
}
RIBBONS = [
    {"tilt": 1.15, "rot": 0.2, "spin":  0.26, "lobes": 2, "phase": 0.0, "hue": 225},
    {"tilt": 0.95, "rot": 1.3, "spin": -0.21, "lobes": 3, "phase": 1.7, "hue": 248},
    {"tilt": 1.25, "rot": 2.4, "spin":  0.17, "lobes": 2, "phase": 3.1, "hue": 272},
    {"tilt": 0.70, "rot": 0.9, "spin": -0.14, "lobes": 3, "phase": 4.4, "hue": 235},
    {"tilt": 1.05, "rot": 3.6, "spin":  0.31, "lobes": 4, "phase": 5.2, "hue": 285},
    {"tilt": 0.45, "rot": 2.0, "spin":  0.11, "lobes": 2, "phase": 2.3, "hue": 212},
]
STRANDS = 5       # fewer than the big orb: at this size they blur into silk anyway
SEGMENTS = 360    # enough points that a line has no gaps
SPARKS = 36
ORB_SIZE = 0.31   # the orb's radius, as a share of the window
TRAIL = 0.58      # how much of the last frame stays, which leaves soft trails
STROKE_LIGHT = 0.17
GLOW_LIGHT = 1.3
GLOW_BLUR = 0.02
EDGE_START = 0.40  # where the light starts fading out, so nothing is cut off by the window

FRAME_SECONDS = 1 / 30
FADE_SECONDS = 0.25
# She goes idle for an instant between a reply and listening for what he says next.
LINGER_SECONDS = 1.0
MARGIN = 20

WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020  # clicks go through it
WS_EX_TOOLWINDOW = 0x00000080   # not in the taskbar or Alt+Tab
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000   # never takes the keyboard
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010
SPI_GETWORKAREA = 0x0030
PM_REMOVE = 0x0001
ULW_ALPHA = 0x00000002
AC_SRC_OVER, AC_SRC_ALPHA = 0, 1
DIB_RGB_COLORS = 0
DPI_AWARE_PER_MONITOR = wintypes.HANDLE(-4)  # so she's sharp on a scaled screen
BASE_DPI = 96

user32 = ctypes.WinDLL("user32")
gdi32 = ctypes.WinDLL("gdi32")


def hsl(hue: float, lightness: float) -> np.ndarray:
    """A fully saturated colour as red, green and blue from 0 to 1."""
    amount = min(lightness, 1 - lightness)
    points = (np.array([0.0, 8.0, 4.0]) + hue / 30) % 12
    return lightness - amount * np.clip(np.minimum(points - 3, 9 - points), -1, 1)


def box_blur(image: np.ndarray, radius: int) -> np.ndarray:
    """Averages each pixel with its neighbours down the first axis. Cumsum keeps it fast."""
    width = 2 * radius + 1
    padded = np.zeros((image.shape[0] + width, *image.shape[1:]), image.dtype)
    padded[radius + 1:radius + 1 + image.shape[0]] = image
    total = np.cumsum(padded, axis=0)
    return (total[width:] - total[:-width]) / width


def blur(image: np.ndarray, radius: int, passes: int = 1) -> np.ndarray:
    for _ in range(passes):
        image = box_blur(image, radius)
        image = box_blur(image.swapaxes(0, 1), radius).swapaxes(0, 1)
    return image


def half_size(image: np.ndarray) -> np.ndarray:
    side = image.shape[0] // 2
    return image.reshape(side, 2, side, 2, 3).mean(axis=(1, 3))


def double_size(image: np.ndarray) -> np.ndarray:
    return image.repeat(2, axis=0).repeat(2, axis=1)


class Sphere:
    """Draws her, one frame at a time, into a square of see-through pixels."""

    def __init__(self, size: int, hue_shift: float = 0, speed: float = 1.0):
        self.size = size
        self.hue_shift = hue_shift
        self.speed = speed
        self.center = (size - 1) / 2
        self.radius = size * ORB_SIZE
        self.live = dict(STATES["listening"])
        self.level = 0.0
        self.time = 0.0
        self.clock = 0.0
        self.layer = np.zeros((size, size, 3), np.float32)
        self.glow_radius = max(1, round(size * GLOW_BLUR))
        self.angles = np.linspace(0, 2 * np.pi, SEGMENTS, endpoint=False)
        self.across = (np.arange(STRANDS) / (STRANDS - 1) - 0.5)[:, None]

        y, x = np.mgrid[0:size, 0:size].astype(np.float32)
        from_center = np.hypot(x - self.center, y - self.center) / size
        self.edge = np.clip((0.5 - from_center) / (0.5 - EDGE_START), 0, 1)[..., None]
        pool = np.hypot(x - self.center - self.radius * 0.16, y - self.center - self.radius * 0.28)
        self.pool = np.interp(
            pool / self.radius, [0.55, 0.84, 1.01, 1.2], [0, 0.32, 0.12, 0]
        ).astype(np.float32)[..., None]

        random = np.random.default_rng(7)
        self.spark_angle = random.uniform(0, 2 * np.pi, SPARKS)
        self.spark_height = random.uniform(-1, 1, SPARKS)
        self.spark_distance = random.uniform(0.25, 0.65, SPARKS)
        self.spark_orbit = random.uniform(0.15, 0.65, SPARKS)
        self.spark_twinkle = random.uniform(0, 2 * np.pi, SPARKS)

    def add_ribbon(self, ribbon: dict, radius: float) -> None:
        live, phase, angles = self.live, ribbon["phase"], self.angles
        tilt = ribbon["tilt"] + 0.25 * math.sin(self.time * 0.6 + phase)
        rot = ribbon["rot"] + self.time * ribbon["spin"]
        wobble = live["spread"] * (
            np.sin(ribbon["lobes"] * angles + phase + self.time * 1.1)
            + 0.5 * np.sin((ribbon["lobes"] + 2) * angles - phase * 2 - self.time * 0.7)
        )
        # The strands pinch and fan out along the ring, which makes the twist.
        twist = self.across * 0.16 * np.sin(2 * angles + phase + self.time * 0.8)
        voice = self.level * 0.1 * np.sin(5 * angles + self.clock * 5 + phase)
        distance = radius * (1 + wobble + twist + voice)
        px = distance * np.cos(angles)
        py = distance * np.sin(angles) * math.cos(tilt)
        x = px * math.cos(rot) - py * math.sin(rot)
        y = px * math.sin(rot) + py * math.cos(rot)

        # Each ribbon is coloured by angle: a bright head fading to nothing.
        start = rot * 1.7 + phase
        along = ((np.arctan2(y, x) - start) % (2 * np.pi)).ravel() / (2 * np.pi)
        hue = ribbon["hue"] + live["hue"] + self.hue_shift
        tip = 18 + live["hue"] * 0.3 + self.hue_shift
        light = STROKE_LIGHT * live["energy"]
        stops = [0, 0.30, 0.62, 0.86, 1]
        colours = [
            hsl(hue, 0.60) * 0,
            hsl(hue, 0.60) * light,
            hsl(hue + 30, 0.68) * light * 1.3,
            hsl(tip, 0.66) * light * 0.7,
            hsl(tip, 0.60) * 0,
        ]
        index = np.rint(x + self.center).astype(int).ravel() + self.size * (
            np.rint(y + self.center).astype(int).ravel()
        )
        inside = (index >= 0) & (index < self.size ** 2)
        for channel in range(3):
            weights = np.interp(along, stops, [colour[channel] for colour in colours])
            self.layer[..., channel] += np.bincount(
                index[inside], weights[inside], self.size ** 2
            ).reshape(self.size, self.size).astype(np.float32)

    def add_sparks(self, image: np.ndarray, radius: float) -> None:
        angle = self.spark_angle + self.time * self.spark_orbit
        flat = np.sqrt(1 - self.spark_height ** 2)
        x = self.center + np.cos(angle) * flat * self.spark_distance * radius
        y = self.center + (self.spark_height * 0.75 + np.sin(angle) * flat * 0.3) * self.spark_distance * radius
        shine = 0.5 + 0.5 * np.sin(self.clock * 2.5 + self.spark_twinkle)
        strength = np.minimum(1, shine * 0.8 * self.live["sparkle"])[:, None]
        image[np.rint(y).astype(int), np.rint(x).astype(int)] += (hsl(38, 0.74) * strength).astype(np.float32)

    def frame(self, seconds: float, state: str, level: float) -> np.ndarray:
        """Blue, green, red and opacity for every pixel, ready for Windows."""
        target = STATES[state]
        self.clock += seconds
        ease = 1 - math.exp(-seconds * 4)
        for key in self.live:
            self.live[key] += (target[key] - self.live[key]) * ease
        self.level += (level - self.level) * (1 - math.exp(-seconds * 14))
        self.time += seconds * self.live["speed"] * self.speed

        breath = 1 + 0.015 * math.sin(self.clock * 1.2)
        radius = self.radius * self.live["radius"] * breath * (1 + self.level * 0.07)

        self.layer *= TRAIL
        for ribbon in RIBBONS:
            self.add_ribbon(ribbon, radius)

        # A half-size copy, blurred and stretched back up, is a cheap glow, as on the big orb.
        glow = double_size(blur(half_size(self.layer), self.glow_radius, passes=2))
        pool = hsl(222 + self.live["hue"] * 0.5 + self.hue_shift, 0.49).astype(np.float32)
        image = blur(self.layer + glow * GLOW_LIGHT, 1) + self.pool * pool * self.live["energy"]
        self.add_sparks(image, radius)
        image = np.clip(image * self.edge, 0, 1)
        # Windows wants colours already multiplied by opacity. Light on black already is.
        opacity = image.max(axis=2) ** 0.75
        pixels = np.dstack((image[..., 2], image[..., 1], image[..., 0], opacity))
        return (pixels * 255).astype(np.uint8)


def corner_position(area: tuple[int, int, int, int], size: int, where: str) -> tuple[int, int]:
    """Where the window goes inside the screen, not counting the taskbar."""
    left, top, right, bottom = area
    x = left + MARGIN if where.endswith("left") else right - size - MARGIN
    y = top + MARGIN if where.startswith("top") else bottom - size - MARGIN
    return x, y


class BlendFunction(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte),
    ]


class BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
    wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.POINTER(BlendFunction), wintypes.DWORD,
]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.SetThreadDpiAwarenessContext.restype = wintypes.HANDLE
user32.SetThreadDpiAwarenessContext.argtypes = [wintypes.HANDLE]
user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, wintypes.LPVOID, wintypes.UINT]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BitmapInfoHeader), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]


class LayeredWindow:
    """Made, used and destroyed on one thread, because Windows ties a window to its thread."""

    def __init__(self, size: int, where: str):
        user32.SetThreadDpiAwarenessContext(DPI_AWARE_PER_MONITOR)
        self.size = round(size * user32.GetDpiForSystem() / BASE_DPI / 2) * 2  # the glow needs an even size
        area = wintypes.RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        x, y = corner_position((area.left, area.top, area.right, area.bottom), self.size, where)
        self.position = wintypes.POINT(x, y)
        self.dimensions = wintypes.SIZE(self.size, self.size)
        # No title, so her "close an app" command can never find it.
        self.handle = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            "Static", None, WS_POPUP, x, y, self.size, self.size, None, None, None, None,
        )
        self.screen = user32.GetDC(None)
        self.memory = gdi32.CreateCompatibleDC(self.screen)
        header = BitmapInfoHeader(
            biSize=ctypes.sizeof(BitmapInfoHeader), biWidth=self.size, biHeight=-self.size,  # top row first
            biPlanes=1, biBitCount=32,
        )
        bits = ctypes.c_void_p()
        self.bitmap = gdi32.CreateDIBSection(self.memory, header, DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        self.previous = gdi32.SelectObject(self.memory, self.bitmap)
        buffer = (ctypes.c_ubyte * (self.size * self.size * 4)).from_address(bits.value)
        self.pixels = np.frombuffer(buffer, np.uint8).reshape(self.size, self.size, 4)
        self.shown = False

    def draw(self, pixels: np.ndarray, opacity: float) -> None:
        self.pixels[:] = pixels
        blend = BlendFunction(AC_SRC_OVER, 0, round(opacity * 255), AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(
            self.handle, self.screen, ctypes.byref(self.position), ctypes.byref(self.dimensions),
            self.memory, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        if not self.shown:
            self.shown = True
            user32.ShowWindow(self.handle, SW_SHOWNOACTIVATE)
            user32.SetWindowPos(self.handle, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def pump(self) -> None:
        message = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(message), self.handle, 0, 0, PM_REMOVE):
            user32.DispatchMessageW(ctypes.byref(message))

    def close(self) -> None:
        gdi32.SelectObject(self.memory, self.previous)
        gdi32.DeleteObject(self.bitmap)
        gdi32.DeleteDC(self.memory)
        user32.ReleaseDC(None, self.screen)
        user32.DestroyWindow(self.handle)


class Corner:
    """Shows the sphere, and takes it away by itself when she goes back to idle."""

    def __init__(self, config: UIConfig):
        self.config = config
        self.state = "idle"
        self.level = 0.0
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.leaving = False
        self.called_at = 0.0

    def show(self) -> None:
        if not (self.config.enabled and self.config.corner):
            return
        with self.lock:
            self.leaving = False
            self.called_at = time.monotonic()
            if self.thread is None:
                self.thread = threading.Thread(target=self.run, daemon=True)
                self.thread.start()

    def hide(self) -> None:
        self.leaving = True

    def stop(self) -> None:
        self.leaving = True
        thread = self.thread
        if thread:
            thread.join(timeout=2)

    def should_leave(self, now: float, idle_since: float | None) -> bool:
        if self.leaving:
            return True
        return idle_since is not None and now - max(idle_since, self.called_at) > LINGER_SECONDS

    def run(self) -> None:
        try:
            window = LayeredWindow(self.config.corner_size, self.config.corner_position)
            try:
                self.play(window)
            finally:
                window.close()
        finally:
            # Also after an error: the sphere must never stop her from answering.
            with self.lock:
                if self.thread is threading.current_thread():
                    self.thread = None

    def play(self, window: LayeredWindow) -> None:
        sphere = Sphere(window.size, self.config.orb_hue, self.config.orb_speed)
        opacity = 0.0
        last = time.monotonic()
        idle_since = None
        while True:
            now = time.monotonic()
            seconds, last = min(now - last, 0.05), now
            idle_since = (idle_since or now) if self.state == "idle" else None
            step = seconds / FADE_SECONDS
            leaving = self.should_leave(now, idle_since)
            opacity = max(0.0, opacity - step) if leaving else min(1.0, opacity + step)
            if leaving and opacity == 0:
                with self.lock:
                    if self.should_leave(now, idle_since):
                        self.thread = None
                        return
            window.draw(sphere.frame(seconds, self.state, self.level), opacity)
            window.pump()
            time.sleep(max(0.0, FRAME_SECONDS - (time.monotonic() - now)))
