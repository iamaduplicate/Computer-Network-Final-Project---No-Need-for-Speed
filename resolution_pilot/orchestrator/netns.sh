#!/usr/bin/env bash
# One network namespace per viewer lane. Each viewer's traffic leaves through
# its own veth pair, so tc/netem on the host-side end (vhN) impairs that
# viewer's downloads only. The sender (root namespace or another machine) is
# never touched.
#
#   sudo ./netns.sh up 3 enp0s3      # create lanes 1..3, NAT out of enp0s3
#   sudo ./netns.sh down 3 enp0s3
#   sudo ./netns.sh check 3          # DNS + HTTPS reachability from each lane
#
#   lane N:  netns ytvN, host side vhN (10.200.N.1), viewer side vnN (10.200.N.2)
#   Viewers are IPv4-only (no IPv6 inside the namespaces), identically for all lanes.
set -euo pipefail
CMD=${1:?up|down|check}; N=${2:?number of lanes}; WAN=${3:-}
DNS=${DNS:-1.1.1.1}

up() {
  [ -n "$WAN" ] || { echo "need WAN interface (ip route | grep default)"; exit 1; }
  sysctl -qw net.ipv4.ip_forward=1
  modprobe sch_netem 2>/dev/null || true
  for i in $(seq 1 "$N"); do
    ns=ytv$i; vh=vh$i; vn=vn$i
    ip netns list | grep -qw "$ns" && { echo "$ns exists"; continue; }
    ip netns add "$ns"
    ip link add "$vh" type veth peer name "$vn"
    ip link set "$vn" netns "$ns"
    ip addr add "10.200.$i.1/24" dev "$vh"; ip link set "$vh" up
    ip netns exec "$ns" ip addr add "10.200.$i.2/24" dev "$vn"
    ip netns exec "$ns" ip link set "$vn" up
    ip netns exec "$ns" ip link set lo up
    ip netns exec "$ns" ip route add default via "10.200.$i.1"
    iptables -t nat -A POSTROUTING -s "10.200.$i.0/24" -o "$WAN" -j MASQUERADE
    iptables -I FORWARD 1 -i "$vh" -o "$WAN" -j ACCEPT
    iptables -I FORWARD 1 -i "$WAN" -o "$vh" -m state --state RELATED,ESTABLISHED -j ACCEPT
    mkdir -p "/etc/netns/$ns"; echo "nameserver $DNS" > "/etc/netns/$ns/resolv.conf"
    echo "lane $i ready: $ns ($vh <-> $vn)"
  done
}

down() {
  for i in $(seq 1 "$N"); do
    ns=ytv$i; vh=vh$i
    tc qdisc del dev "$vh" root 2>/dev/null || true
    if [ -n "$WAN" ]; then
      iptables -t nat -D POSTROUTING -s "10.200.$i.0/24" -o "$WAN" -j MASQUERADE 2>/dev/null || true
      iptables -D FORWARD -i "$vh" -o "$WAN" -j ACCEPT 2>/dev/null || true
      iptables -D FORWARD -i "$WAN" -o "$vh" -m state --state RELATED,ESTABLISHED -j ACCEPT 2>/dev/null || true
    fi
    ip link del "$vh" 2>/dev/null || true
    ip netns del "$ns" 2>/dev/null || true
    rm -rf "/etc/netns/$ns"
  done
}

check() {
  for i in $(seq 1 "$N"); do
    printf "lane %s: " "$i"
    ip netns exec "ytv$i" curl -s -o /dev/null -w "%{http_code} in %{time_total}s\n" https://www.youtube.com/ || echo FAIL
  done
}

"$CMD"
