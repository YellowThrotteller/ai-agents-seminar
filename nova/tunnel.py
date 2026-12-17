"""A free Cloudflare quick tunnel (cloudflared, open source) to the audience door, so any phone on any network
(mobile data or college Wi-Fi) can reach it. No account needed. The address changes each time the tunnel starts;
Nova's QR code follows it automatically. If the tunnel drops, it is restarted and the QR updates.

Install cloudflared:  macOS: brew install cloudflared   Windows: winget install Cloudflare.cloudflared
                      Linux: see https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
"""
import re
import shutil
import subprocess
import threading
import time
import urllib.request


class Tunnel:
    def __init__(self, port, on_url, log=print, warn=None):
        self.port, self.on_url, self.log = port, on_url, log
        self.warn = warn or log
        self.url = ""
        self.proc = None
        self.ok = False
        self.stopping = False
        self.fallback = False
        self.proc2 = None

    def start(self):
        if not shutil.which("cloudflared"):
            self.log("tunnel: cloudflared is not installed; phones must use the same Wi-Fi (see STAGE_GUIDE.md)")
            return False
        threading.Thread(target=self._keep_alive, daemon=True).start()
        return True

    def stop(self):
        self.stopping = True
        for p in (self.proc, self.proc2):
            if p and p.poll() is None:
                p.terminate()

    def _keep_alive(self):
        while not self.stopping:
            # http2 runs over TCP: it gets through firewalls that block QUIC (UDP), which many campus networks do
            self.proc = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--protocol", "http2",
                                          "--url", f"http://127.0.0.1:{self.port}"],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.connected = False
            threading.Thread(target=self._watch_connect, args=(self.proc,), daemon=True).start()
            for line in self.proc.stdout:
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
                if m and m.group(0) != self.url:
                    self.url = m.group(0)
                if "Registered tunnel connection" in line and not self.connected and not self.fallback:
                    self.connected = True
                    threading.Thread(target=self._verify, daemon=True).start()
            if self.stopping:
                break
            self.ok = False
            self.log("tunnel: cloudflared stopped; restarting in 3 s")
            time.sleep(3)

    def _watch_connect(self, proc):
        """If Cloudflare can't be reached (the network blocks port 7844), switch to a tunnel over port 443."""
        time.sleep(30)
        if proc.poll() is None and not self.connected and not self.fallback:
            self.fallback = True
            self.log("tunnel: Cloudflare's port 7844 is blocked here; trying the port-443 tunnel (Pinggy over SSH)")
            threading.Thread(target=self._pinggy, daemon=True).start()

    def _pinggy(self):
        """Free Pinggy tunnel over SSH on port 443 (which almost every network allows). Free tunnels last 60 minutes,
        so it reconnects by itself; each reconnect gets a new address and the QR follows it."""
        if not shutil.which("ssh"):
            self.warn("The internet tunnel can't connect on this network. Phones must be on the same Wi-Fi, or use a phone hotspot.")
            return
        fails = 0
        while not self.stopping and not self.connected:
            p = subprocess.Popen(["ssh", "-p", "443", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=20",
                                  "-o", "ServerAliveCountMax=3", "-o", "ExitOnForwardFailure=yes", "-o", "BatchMode=yes", "-T",
                                  f"-R0:127.0.0.1:{self.port}", "a.pinggy.io"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.proc2 = p
            got = False
            for line in p.stdout:
                m = re.search(r"https://[a-z0-9.-]+\.(?:pinggy\.net|pinggy-free\.link|pinggy\.link)", line)
                if m and not got:
                    got = True
                    fails = 0
                    self.url = m.group(0)
                    threading.Thread(target=self._verify, daemon=True).start()
            if self.stopping or self.connected:
                break
            fails += 1
            self.ok = False
            if fails >= 3:
                self.warn("The internet tunnel can't connect on this network. Phones must be on the same Wi-Fi as this "
                          "laptop, or connect the laptop to a phone hotspot and restart Nova.")
                fails = 0
                time.sleep(60)
            self.log("tunnel: port-443 tunnel ended; reconnecting (the QR will update)")
            time.sleep(3)

    def _verify(self):
        """Connected to Cloudflare: publish the address now, then check it from outside for the log."""
        url = self.url
        self.ok = True
        self.on_url(url)
        self.log(f"tunnel: connected. Phones join at {url}/ask")
        for _ in range(30):
            try:
                with urllib.request.urlopen(url + "/api/live", timeout=8) as r:
                    if r.status == 200:
                        self.log("tunnel: checked from outside, it answers")
                        return
            except Exception:
                pass
            time.sleep(2)
        self.log("tunnel: couldn't confirm from this laptop (a proxy may block the check); test with a phone on mobile data")
