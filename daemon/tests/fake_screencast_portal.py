"""A fake xdg-desktop-portal ScreenCast service, for the portal client tests.

Runs in a thread on a private dbus-daemon and answers the way the real portal does:
each request returns its Request path (built from the caller's unique name and
handle_token), then emits Request.Response there. Settings (attributes) pick the answers;
``calls`` records every method call's arguments.
"""

import os
import socket
import threading

from jeepney import (
    DBusAddress,
    HeaderFields,
    MessageType,
    message_bus,
    new_error,
    new_method_return,
    new_signal,
)
from jeepney.io.blocking import open_dbus_connection

BUS_NAME = "org.freedesktop.portal.Desktop"
ROOT = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"


class FakePortal:
    def __init__(self, address):
        self.version = 5
        self.select_response = 0
        self.start_response = 0
        self.start_token = "token-2"
        self.answer_start = True  # False: never answer Start (the prompt stays open)
        self.streams = [
            (
                41,
                {
                    "position": ("(ii)", (0, 0)),
                    "size": ("(ii)", (2560, 1440)),
                    "source_type": ("u", 1),
                },
            ),
            (
                42,
                {
                    "position": ("(ii)", (2560, 0)),
                    "size": ("(ii)", (1920, 1080)),
                    "source_type": ("u", 1),
                },
            ),
        ]
        self.calls = []
        self.session_path = None
        self.session_closed = threading.Event()
        self._remote = socket.socketpair()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.conn = open_dbus_connection(bus=address, enable_fds=True)
        self.conn.send_and_get_reply(message_bus.RequestName(BUS_NAME), timeout=5)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join(5)
        self.conn.close()
        for s in self._remote:
            s.close()

    def end_session(self):
        """What GNOME's "Stop sharing" does: Session.Closed."""
        self._send(
            new_signal(
                DBusAddress(self.session_path, interface="org.freedesktop.portal.Session"),
                "Closed",
                "a{sv}",
                ({},),
            )
        )

    def call_names(self):
        return [name for name, _ in self.calls]

    def options(self, name):
        return next(args for n, args in self.calls if n == name)[-1]

    # Serving

    def _send(self, msg):
        with self._lock:
            self.conn.send(msg)

    def _serve(self):
        while not self._stop.is_set():
            try:
                msg = self.conn.receive(timeout=0.2)
            except TimeoutError:
                continue
            if msg.header.message_type == MessageType.method_call:
                self._handle(msg)

    def _handle(self, msg):
        fields = msg.header.fields
        iface, member = fields.get(HeaderFields.interface), fields.get(HeaderFields.member)
        sender = fields[HeaderFields.sender].lstrip(":").replace(".", "_")
        self.calls.append((member, msg.body))
        if iface == "org.freedesktop.DBus.Properties" and member == "Get":
            self._send(new_method_return(msg, "v", (("u", self.version),)))
        elif iface == "org.freedesktop.portal.Session" and member == "Close":
            self.session_closed.set()
            self._send(new_method_return(msg))
        elif iface != SCREENCAST:
            self._send(new_error(msg, "org.freedesktop.DBus.Error.UnknownInterface"))
        elif member == "OpenPipeWireRemote":
            self._send(new_method_return(msg, "h", (self._remote[1].fileno(),)))
        elif member in ("CreateSession", "SelectSources", "Start"):
            options = msg.body[-1]
            request = f"{ROOT}/request/{sender}/{options['handle_token'][1]}"
            self._send(new_method_return(msg, "o", (request,)))
            if member == "CreateSession":
                self.session_path = f"{ROOT}/session/{sender}/{options['session_handle_token'][1]}"
                self._respond(request, 0, {"session_handle": ("s", self.session_path)})
            elif member == "SelectSources":
                self._respond(request, self.select_response, {})
            elif self.answer_start:
                results = {"streams": ("a(ua{sv})", self.streams)} if self.streams else {}
                if self.start_token:
                    results["restore_token"] = ("s", self.start_token)
                self._respond(request, self.start_response, results)
        else:
            self._send(new_error(msg, "org.freedesktop.DBus.Error.UnknownMethod"))

    def _respond(self, request, code, results):
        self._send(
            new_signal(
                DBusAddress(request, interface="org.freedesktop.portal.Request"),
                "Response",
                "ua{sv}",
                (code, results),
            )
        )


def fd_is_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False
