"""Anonymous Twitch chat counts. Message bodies are never stored or logged.

Use IRC over TLS on ordinary networks and secure WebSocket on networks with an HTTP
proxy. Both speak the same IRC protocol and verify TLS certificates. No Twitch token
is required to receive public chat.
"""
import re
import secrets
import socket
import ssl
import time
from urllib.request import getproxies

HOST = "irc.chat.twitch.tv"
WSS = "wss://irc-ws.chat.twitch.tv:443/"
MAX_BUFFER = 65536


class Reconnect(ConnectionError):
    pass


def parse(line):
    """Only the routing information, never the message body."""
    line = line.strip("\r\n")
    if line.startswith("@"):
        _, _, line = line.partition(" ")
    prefix = ""
    if line.startswith(":"):
        prefix, _, line = line[1:].partition(" ")
    command, _, rest = line.partition(" ")
    params = rest.split(" :", 1)[0].split()
    sender = prefix.split("!", 1)[0] if "!" in prefix else ""
    return command.upper(), params, sender


class IRC:
    def __init__(self):
        raw = socket.create_connection((HOST, 6697), timeout=8)
        try:
            self.socket = ssl.create_default_context().wrap_socket(raw, server_hostname=HOST)
            self.socket.settimeout(2)
        except Exception:
            raw.close()
            raise

    def send(self, line):
        self.socket.sendall(line.encode("utf-8"))

    def recv(self):
        return self.socket.recv(8192).decode("utf-8", "replace")

    def close(self):
        self.socket.close()


class WebSocket:
    def __init__(self):
        from websockets.sync.client import connect
        # websockets honours the system HTTP(S) proxy and the system TLS trust store.
        self.socket = connect(WSS, open_timeout=10, close_timeout=2, user_agent_header="PeakCut")

    def send(self, line):
        self.socket.send(line)

    def recv(self):
        got = self.socket.recv(timeout=2)
        return got.decode("utf-8", "replace") if isinstance(got, bytes) else got

    def close(self):
        self.socket.close()


def consume(connection, channel, nick, stopped, on_message, on_ready):
    """Read a connected transport. Joining is confirmed before the page says connected."""
    connection.send("PASS SCHMOOPIIE\r\n")   # Twitch's anonymous login still requires a PASS command
    connection.send(f"NICK {nick}\r\n")
    connection.send(f"JOIN #{channel}\r\n")
    pending, joined = "", False
    deadline = time.monotonic() + 20
    while not stopped():
        try:
            data = connection.recv()
        except (socket.timeout, TimeoutError):
            if not joined and time.monotonic() >= deadline:
                raise Reconnect("Twitch chat did not confirm the channel")
            continue
        if not data:
            raise Reconnect("Twitch chat connection closed")
        pending += data
        if len(pending) > MAX_BUFFER:
            raise Reconnect("Twitch chat sent an oversized line")
        *lines, pending = pending.split("\r\n")
        for line in lines:
            command, params, sender = parse(line)
            if command == "PING":
                connection.send("PONG " + line.partition(" ")[2] + "\r\n")
            elif command == "RECONNECT":
                raise Reconnect("Twitch requested a reconnect")
            elif command == "NOTICE" and not joined:
                raise Reconnect("Twitch chat login was not accepted")
            elif ((command == "366" and f"#{channel}" in params)
                  or (command == "JOIN" and sender.lower() == nick and f"#{channel}" in params)):
                if not joined:
                    joined = True
                    on_ready()
            elif command == "PRIVMSG" and params and params[0].lower() == f"#{channel}":
                # A message from this channel is also proof that the join succeeded.
                if not joined:
                    joined = True
                    on_ready()
                if re.fullmatch(r"[A-Za-z0-9_]{1,25}", sender):
                    on_message(sender.lower())


def run(channel, stop, on_message, on_state, transport="auto", ended=lambda: False):
    """Reconnect without leaking proxy addresses, message text or credentials into errors."""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,25}", channel or ""):
        on_state(False, "", "Invalid Twitch channel")
        return
    channel = channel.lower()
    if transport not in ("auto", "irc", "websocket"):
        on_state(False, "", "Choose auto, irc or websocket for Twitch chat")
        return
    proxies = getproxies()
    websocket_first = bool(proxies.get("http") or proxies.get("https"))
    order = (["websocket", "irc"] if websocket_first else ["irc", "websocket"]) if transport == "auto" else [transport]
    factories = {"irc": IRC, "websocket": WebSocket}
    stopped = lambda: stop.is_set() or ended()
    n = 0
    while not stopped():
        kind = order[n % len(order)]
        connection = None
        try:
            on_state(False, kind, "Connecting to Twitch chat")
            connection = factories[kind]()
            nick = "justinfan" + str(secrets.randbelow(900000) + 100000)
            consume(connection, channel, nick, stopped, on_message, lambda: on_state(True, kind, ""))
        except Reconnect as exc:
            # Reconnect's text is made here, not copied from the network or the proxy.
            on_state(False, kind, str(exc))
        except Exception:  # noqa: BLE001 - networking errors can contain proxy credentials
            on_state(False, kind, "Could not connect to Twitch chat")
        finally:
            if connection:
                try:
                    connection.close()
                except Exception:  # noqa: BLE001
                    pass
        n += 1
        if not stopped():
            stop.wait(1 if n < len(order) else 5)
    on_state(False, "", "")
