"""Screen capture on Wayland: the ScreenCast portal hands over PipeWire streams.

- ``pipewire_pod``: the binary PipeWire parameters (SPA PODs) and frame conversion. Pure.
- ``pipewire_helper``: the ctypes PipeWire reader. Runs only in its own helper process.
- ``pipewire_capture``: the daemon side, which starts the helper and keeps its frames.
"""
