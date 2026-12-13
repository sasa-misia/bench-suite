"""Tunables of the network domain, per level, each with its source."""

# --- network.latency -------------------------------------------------------------------------

# ICMP echo requests to the default gateway (system `ping`; Windows sends one per second).
GATEWAY_PINGS = {"quick": 10, "standard": 30, "deep": 60}
PING_TIMEOUT_MS = 1000  # per reply; LAN replies take < 10 ms, Wi-Fi with power save < 100 ms
# Interval between pings on Linux/macOS (0.2 s is the minimum allowed without root).
PING_INTERVAL_S = 0.2
# Whole `ping` process timeout = count x (interval + reply timeout) + slack.
PING_SLACK_S = 15.0

# TCP connect RTT (SYN -> SYN/ACK) to anycast resolvers on 443: no admin rights, crosses the
# same path as web traffic. Cloudflare and Google public DNS: largest anycast networks.
TCP_TARGETS = (("cloudflare", "1.1.1.1", 443), ("google", "8.8.8.8", 443))
TCP_PROBES = {"quick": 15, "standard": 40, "deep": 100}
TCP_TIMEOUT_S = 2.0
TCP_INTERVAL_S = 0.1  # spacing so probes do not queue behind each other

# DNS: resolved with the OS resolver (what applications use); the OS cache may answer some.
DNS_DOMAINS = (
    "wikipedia.org",
    "github.com",
    "microsoft.com",
    "apple.com",
    "debian.org",
    "steampowered.com",
    "spotify.com",
    "zoom.us",
)

# Percentile of the RTT reported next to the median.
RTT_PERCENTILE = 95.0

# Windows `ping` has 1 ms resolution and prints "<1ms": such replies are recorded as this upper
# bound (never as 0). Documented in the metric note.
SUB_MS_UPPER_BOUND_MS = 1.0

# Findings thresholds. Maintainer decisions 2026-12-13, with the sources they lean on:
# - A wired LAN gateway answers in < 1 ms; Wi-Fi in good conditions in 1-5 ms. A median above
#   GATEWAY_RTT_WARN_MS means a congested/distant Wi-Fi or power saving on the adapter.
GATEWAY_RTT_WARN_MS = 10.0
# - Jitter: ITU-T G.1010 / Cisco VoIP design guide recommend < 30 ms end-to-end jitter for
#   voice; on the first hop alone more than GATEWAY_JITTER_WARN_MS leaves little budget.
GATEWAY_JITTER_WARN_MS = 10.0
# - Any loss to the gateway is abnormal on a healthy LAN (it hurts calls and games).
LOSS_WARN_PCT = 0.0
# - Internet RTT: ITU-T G.114 one-way 150 ms for good voice quality, i.e. ~100 ms RTT leaves
#   room for the remote side; competitive gaming wants < 50 ms.
INTERNET_RTT_WARN_MS = 100.0
# - DNS: a cache miss on a good resolver takes 10-50 ms; > 150 ms median slows every new site.
DNS_WARN_MS = 150.0

# Interface names that indicate Wi-Fi (Windows "Wi-Fi"/"WLAN", Linux "wlan0"/"wlp2s0").
WIFI_NAME_HINTS = ("wi-fi", "wifi", "wlan", "wireless", "wlp", "wl0")
# Address used only to ask the OS which local interface routes to the Internet (UDP connect:
# no packet is sent).
ROUTE_PROBE_ADDR = ("1.1.1.1", 53)

# --- network.throughput ----------------------------------------------------------------------

SPEED_HOST = "speed.cloudflare.com"
SPEED_PORT = 443
DOWN_URL = "https://speed.cloudflare.com/__down?bytes={n}"
UP_URL = "https://speed.cloudflare.com/__up"
# Bytes per download request: Cloudflare refuses >= 100 MB (HTTP 403, tested 2026-12-13).
DOWN_REQUEST_BYTES = 25_000_000
# Bytes per upload request (POST body), sent in pieces of UPLOAD_PIECE_BYTES.
UP_REQUEST_BYTES = 10_000_000
UPLOAD_PIECE_BYTES = 64 * 1024
READ_PIECE_BYTES = 64 * 1024
HTTP_TIMEOUT_S = 15.0

# Parallel streams: speed tests use several TCP connections to fill fast links (Ookla: up to
# 4-16, Cloudflare speed test: several in parallel). 4 fills 1 Gbit/s on typical RTTs.
STREAMS = {"quick": 4, "standard": 6, "deep": 8}
# Seconds of transfer per direction; the first RAMP_S are excluded (TCP slow start).
TRANSFER_S = {"quick": 6.0, "standard": 10.0, "deep": 15.0}
RAMP_S = 1.5
THROUGHPUT_RUNS = {"quick": 2, "standard": 3, "deep": 5}
# Data cap per direction and run (metered connections): stop early beyond this.
MAX_BYTES_PER_RUN = 2_000_000_000

# Latency under load: TCP connect RTT to the speed host every LOADED_PROBE_INTERVAL_S during
# the transfer, compared with IDLE_PROBES probes before it (bufferbloat test, as Waveform /
# Cloudflare "loaded latency").
IDLE_PROBES = {"quick": 10, "standard": 20, "deep": 30}
LOADED_PROBE_INTERVAL_S = 0.25
# The probe runs in a separate process (no GIL contention with the transfer threads). Spawning
# a Python process and importing the package takes ~0.5-2 s on a laptop (measured 2026-12-13);
# 30 s leaves room for a cold disk cache and antivirus scanning the interpreter.
PROBE_STARTUP_TIMEOUT_S = 30.0
# After "stop", the child may be inside one handshake (<= TCP_TIMEOUT_S) and one poll interval;
# this slack covers process scheduling on a loaded machine.
PROBE_STOP_SLACK_S = 5.0

# Bufferbloat grades (Waveform bufferbloat test: A < 30 ms extra, B < 60, C < 200).
# Above BUFFERBLOAT_WARN_MS calls and games stutter while someone downloads.
BUFFERBLOAT_WARN_MS = 60.0

# --- Registry metadata and units -------------------------------------------------------------

BITS_PER_BYTE = 8
MEGA = 10**6  # Mbit/s is decimal (10^6 bit/s), as ISPs and speed tests report it
DOMAIN_ORDER = 90  # position of the domain in plans and reports
EST_MINUTES_LATENCY = {"quick": 0.5, "standard": 1.0, "deep": 2.0}
EST_MINUTES_THROUGHPUT = {"quick": 0.6, "standard": 1.5, "deep": 3.0}
