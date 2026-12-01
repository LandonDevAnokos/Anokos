"""Remote console for Anokos: run TerryC and take screenshots over the
network (UDP port 5150, see src/Anokos/Remote.TC).

    python tools/anoremote.py hello
    python tools/anoremote.py run "Ver;"
    python tools/anoremote.py run "HidTest(5);" --timeout 30
    python tools/anoremote.py shot screen.png --scale 2
    python tools/anoremote.py put Driver.TC "~/Driver.TC"   # send a file to Anokos
    python tools/anoremote.py shell              # type commands, Ctrl+C to quit
    python tools/anoremote.py find 192.168.1     # look for Anokos on a /24 network

Anokos uses 192.168.77.2 by default (--host to change). With a cable
between this computer and the Anokos machine's Ethernet adapter, give this
computer's Ethernet port the address 192.168.77.1, mask 255.255.255.0.
Screenshots need Pillow.
"""
import argparse
import os
import random
import re
import socket
import struct
import sys
import time

SIG = b"ANR1"
OP_RUN, OP_SHOT, OP_STAT, OP_GET, OP_HELLO, OP_PUT, OP_PUT_DATA, OP_PUT_END = 1, 2, 3, 4, 5, 6, 7, 8
CHUNK = 1400


class Remote:
    def __init__(self, host, port, verbose=False):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.3)
        self.verbose = verbose

    def send(self, rid, op, data=b""):
        self.sock.sendto(SIG + struct.pack("<IB", rid, op) + data, self.addr)

    def recv(self, rid, op, timeout):
        """The next reply to request rid with op, or None."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                pkt, _ = self.sock.recvfrom(2048)
            except socket.timeout:
                return None
            if len(pkt) >= 9 and pkt[:4] == SIG:
                pid, pop = struct.unpack_from("<IB", pkt, 4)
                if pid == rid and pop == (op | 0x80):
                    return pkt[9:]
        return None

    def request(self, rid, op, data=b"", tries=10):
        for _ in range(tries):
            self.send(rid, op, data)
            r = self.recv(rid, op, 0.5)
            if r is not None:
                return r
        raise SystemExit(f"no answer from {self.addr[0]}:{self.addr[1]}")

    def hello(self):
        return self.request(random.getrandbits(31), OP_HELLO).decode("latin-1")

    def find(self, net):
        """Say hello to every address of a /24 network ("192.168.1"); return
        the Anokos machines that answer."""
        rid = random.getrandbits(31)
        found = {}
        for _ in range(3):
            for i in range(1, 255):
                try:
                    self.sock.sendto(SIG + struct.pack("<IB", rid, OP_HELLO), (f"{net}.{i}", self.addr[1]))
                except OSError:
                    pass
            t0 = time.time()
            while time.time() - t0 < 2:
                try:
                    pkt, a = self.sock.recvfrom(2048)
                except (socket.timeout, OSError):  # Windows reports ICMP unreachable as an error
                    continue
                if pkt[:4] == SIG and len(pkt) >= 9:
                    found[a[0]] = pkt[9:].decode("latin-1")
            if found:
                break
        return found

    def job(self, op, data, timeout):
        """Start a RUN or SHOT, wait for it, fetch the whole result."""
        rid = random.getrandbits(31) | 1
        r = self.request(rid, op, data)
        t0 = time.time()
        while True:
            state, length = r[0], struct.unpack_from("<I", r, 1)[0]
            if state == 2:
                raise SystemExit("Anokos is busy with another request; try again")
            if state == 1:
                break
            if time.time() - t0 > timeout:
                raise SystemExit(f"still running after {timeout} s (it keeps running in Anokos)")
            time.sleep(0.05)
            # A busy command can starve the network task on the Anokos side:
            # keep asking until the timeout, not just for the usual 5 s.
            r = self.request(rid, OP_STAT, tries=max(10, int((timeout - (time.time() - t0)) * 2)))
        return self.fetch(rid, length)

    def fetch(self, rid, length):
        """Get length bytes of a result, several chunks in flight."""
        out = bytearray(length)
        missing = set(range(0, length, CHUNK))
        window = 128
        while missing:
            batch = sorted(missing)[:window]
            for off in batch:
                self.send(rid, OP_GET, struct.pack("<I", off))
            t0 = time.time()
            got = 0
            while time.time() - t0 < 0.5 and got < len(batch):
                r = self.recv(rid, OP_GET, 0.3)
                if r is None:
                    break
                off = struct.unpack_from("<I", r)[0]
                if off in missing:
                    out[off:off + len(r) - 4] = r[4:]
                    missing.discard(off)
                    got += 1
            if self.verbose:
                print(f"\r{length - len(missing) * CHUNK} / {length} bytes", end="", file=sys.stderr)
        if self.verbose:
            print(file=sys.stderr)
        return bytes(out)

    def put(self, local, remote):
        """Send a file to the Anokos machine and write it there."""
        data = open(local, "rb").read()
        rid = random.getrandbits(31) | 1
        self.request(rid, OP_PUT, struct.pack("<I", len(data)) + remote.encode("latin-1"))
        missing = set(range(0, len(data), CHUNK))
        while missing:
            batch = sorted(missing)[:128]
            for off in batch:
                self.send(rid, OP_PUT_DATA, struct.pack("<I", off) + data[off:off + CHUNK])
            t0 = time.time()
            got = 0
            while time.time() - t0 < 0.5 and got < len(batch):
                r = self.recv(rid, OP_PUT_DATA, 0.3)
                if r is None:
                    break
                off = struct.unpack_from("<I", r)[0]
                if off in missing:
                    missing.discard(off)
                    got += 1
        out = self.job(OP_PUT_END, b"", 20).decode("latin-1")
        return out

    def run(self, cmd, timeout=20):
        if not cmd.rstrip().endswith((";", "}")):
            cmd += ";"
        out = self.job(OP_RUN, cmd.encode("latin-1"), timeout).decode("latin-1")
        out = re.sub(r"\$\$", "\x00", out)                  # DolDoc: $$ is a dollar sign,
        out = re.sub(r"\$[^$\n]*\$", "", out)               # $...$ are formatting commands
        return out.replace("\x00", "$")

    def shot(self, path, scale=1):
        data = self.job(OP_SHOT, bytes([scale]), 30)
        if data[:4] != b"RGB3":
            raise SystemExit(data.decode("latin-1"))
        w, h = struct.unpack_from("<ii", data, 4)
        from PIL import Image
        Image.frombytes("RGB", (w, h), data[12:12 + w * h * 3]).save(path)
        return w, h


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["hello", "run", "shot", "put", "shell", "find"])
    ap.add_argument("arg", nargs="?", help="run: TerryC to run; shot: the PNG file; put: local file")
    ap.add_argument("dest", nargs="?", help="put: path in Anokos, like ~/Driver.TC")
    ap.add_argument("--host", default=os.environ.get("ANOKOS_HOST", "192.168.77.2"))
    ap.add_argument("--port", type=int, default=5150)
    ap.add_argument("--scale", type=int, default=1, help="shot: 2 makes it half size")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    r = Remote(a.host, a.port, a.verbose)
    if a.cmd == "hello":
        print(r.hello())
    elif a.cmd == "find":
        found = r.find(a.arg or "192.168.1")
        for ip, info in sorted(found.items()):
            print(f"{ip}: {info}")
        if not found:
            print("no Anokos machine answered")
    elif a.cmd == "run":
        print(r.run(a.arg or "Ver;", a.timeout), end="")
    elif a.cmd == "put":
        print(r.put(a.arg, a.dest or "~/" + os.path.basename(a.arg)), end="")
    elif a.cmd == "shot":
        w, h = r.shot(a.arg or "anokos.png", a.scale)
        print(f"{a.arg or 'anokos.png'}: {w}x{h}")
    else:
        print(r.hello())
        try:
            while True:
                line = input("Anokos> ")
                if line.strip():
                    print(r.run(line, a.timeout), end="")
        except (KeyboardInterrupt, EOFError):
            print()


if __name__ == "__main__":
    main()
