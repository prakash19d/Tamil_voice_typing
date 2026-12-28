from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import pyperclip
from pynput import keyboard

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GA_ROOT = 2
SW_RESTORE = 9
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]

_key_controller = keyboard.Controller()


def get_foreground_window() -> int:
    return int(user32.GetForegroundWindow() or 0)


def root_window(hwnd: int) -> int:
    return int(user32.GetAncestor(hwnd, GA_ROOT) or hwnd)


def window_title(hwnd: int) -> str:
    if not hwnd or not user32.IsWindow(hwnd):
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def bring_to_front(hwnd: int) -> bool:
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    if not user32.IsWindowVisible(hwnd):
        user32.ShowWindow(hwnd, 5)

    foreground = get_foreground_window()
    if foreground == hwnd:
        return True

    current_tid = kernel32.GetCurrentThreadId()
    foreground_tid = user32.GetWindowThreadProcessId(foreground, None)
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)

    attached_fg = foreground_tid != current_tid and user32.AttachThreadInput(current_tid, foreground_tid, True)
    attached_target = target_tid != current_tid and user32.AttachThreadInput(current_tid, target_tid, True)

    try:
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        user32.BringWindowToTop(hwnd)
        result = user32.SetForegroundWindow(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(current_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(current_tid, foreground_tid, False)
    return bool(result) or get_foreground_window() == hwnd


def paste_text(text: str, hwnd: int | None = None, restore_clipboard: bool = False) -> bool:
    if not text:
        return False
    if hwnd:
        bring_to_front(hwnd)
    previous = None
    if restore_clipboard:
        try:
            previous = pyperclip.paste()
        except Exception:
            previous = None
    try:
        pyperclip.copy(text)
    except Exception:
        return False
    time.sleep(0.06)
    _key_controller.press(keyboard.Key.ctrl)
    try:
        _key_controller.press("v")
        _key_controller.release("v")
    finally:
        _key_controller.release(keyboard.Key.ctrl)
    if previous is not None:
        time.sleep(0.3)
        try:
            pyperclip.copy(previous)
        except Exception:
            pass
    return True


_SPECIAL_KEYS = {
    "ctrl": "<ctrl>", "control": "<ctrl>",
    "alt": "<alt>", "shift": "<shift>", "win": "<cmd>", "super": "<cmd>",
    "space": "<space>", "enter": "<enter>", "tab": "<tab>",
    "esc": "<esc>", "escape": "<esc>", "backspace": "<backspace>",
    "delete": "<delete>", "home": "<home>", "end": "<end>",
    "pageup": "<page_up>", "pagedown": "<page_down>",
}
for _i in range(1, 13):
    _SPECIAL_KEYS[f"f{_i}"] = f"<f{_i}>"


def normalize_hotkey(value: str) -> str:
    parts = [part.strip().lower() for part in value.replace("<", "").replace(">", "").split("+") if part.strip()]
    if not parts:
        raise ValueError("Hotkey cannot be empty")
    return "+".join(_SPECIAL_KEYS.get(part, part) for part in parts)
