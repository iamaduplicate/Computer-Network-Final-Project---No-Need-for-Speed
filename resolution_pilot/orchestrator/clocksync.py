"""NTP-style clock offset between this machine (viewer) and the sender agent.

theta = sender_clock - viewer_clock, estimated from the probe with the
smallest round-trip time. Latency is then L = present_viewer - src_ts + theta.

  python clocksync.py SENDER_IP 8766
"""
import socket, statistics, struct, sys, time


def measure(host, port=8766, n=60, timeout=0.5, gap=0.02):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    probes = []
    for _ in range(n):
        t1 = time.time_ns()
        try:
            s.sendto(struct.pack(">q", t1), (host, port))
            data, _ = s.recvfrom(64)
        except socket.timeout:
            continue
        t4 = time.time_ns()
        _, t2, t3 = struct.unpack(">qqq", data[:24])
        rtt = (t4 - t1) - (t3 - t2)
        theta = ((t2 - t1) + (t3 - t4)) / 2
        probes.append((rtt / 1e6, theta / 1e6))
        time.sleep(gap)
    if not probes:
        return {"ok": False, "n": 0}
    probes.sort()
    best = probes[: max(3, len(probes) // 5)]           # lowest-RTT 20%
    thetas = [t for _, t in best]
    return {"ok": True, "n": len(probes), "offset_ms": probes[0][1], "rtt_ms": probes[0][0],
            "offset_median_best_ms": statistics.median(thetas),
            "offset_spread_ms": max(thetas) - min(thetas),
            "uncertainty_ms": probes[0][0] / 2,          # offset error is bounded by RTT/2
            "time_ms": int(time.time() * 1000)}


if __name__ == "__main__":
    print(measure(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8766))
