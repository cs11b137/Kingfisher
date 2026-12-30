"""One-shot clipboard handoff to an already selected X11 desktop."""
import os
import subprocess as sp
import sys
import tempfile
import time


def run(*args, data=None):
    return sp.run(args, input=data, stdout=sp.PIPE, stderr=sp.DEVNULL,
                  check=True, timeout=4).stdout


def focus():
    return run("xdotool", "getactivewindow").strip()


def selection(name, mime, data):
    # xclip forks its selection owner. Do not inherit the Docker pipes.
    clip = ["xclip", "-selection", name, "-target", mime]
    sp.run(clip + ["-in"], input=data, stdout=sp.DEVNULL, stderr=sp.DEVNULL,
           check=True, timeout=5)
    for _ in range(12):
        try:
            if run(*clip, "-out") == data:
                return
        except sp.CalledProcessError:
            pass
        time.sleep(.025)
    raise RuntimeError("clipboard not confirmed")


def main():
    target = focus()
    wm = run("xprop", "-id", target, "WM_CLASS").lower()
    terminal = any(t in wm for t in (b'xfce4-terminal', b'gnome-terminal', b'tilix',
                                     b'konsole', b'xterm', b'kitty', b'alacritty'))
    print("READY", flush=True)
    data = sys.stdin.buffer.read(33554433)
    if not 0 < len(data) <= 33554432 or focus() != target:
        return
    image = sys.argv[1] == 'png'
    if image and not data.startswith(b'\x89PNG\r\n\x1a\n'):
        return
    key = 'ctrl+shift+v' if terminal else 'ctrl+v'
    if image and terminal:
        # XFCE consumes Ctrl+V. VTE pastes PRIMARY with Shift+Insert, so the
        # main clipboard never receives the temporary filename.
        with tempfile.TemporaryDirectory(prefix='cagedesk-image-', dir='/tmp') as tmp:
            path = os.path.join(tmp, 'screenshot.png')
            with open(path, 'xb') as stream:
                stream.write(data)
            selection('primary', 'UTF8_STRING', os.fsencode(path))
            press(target, 'shift+Insert')
            # Keep the file available until Claude Code imports the picture.
            time.sleep(30)
    else:
        selection('clipboard', 'image/png' if image else 'UTF8_STRING', data)
        press(target, key)


def press(target, key):
    if focus() == target:
        run("xdotool", "key", "--clearmodifiers", key)
        print("OK", flush=True)


if __name__ == '__main__':
    main()
