#!/usr/bin/env bash
# Lets Docker's private networks (the reverse proxy) reach the model host that runs on this machine itself (port 7860, Sham Pro). Idempotent; called by the updater.
# Only source addresses inside Docker's own ranges are accepted, so the port stays closed to the internet (the host also checks its bearer token).
set -u
for src in 172.16.0.0/12; do
  iptables -C INPUT -s "$src" -p tcp --dport 7860 -j ACCEPT 2>/dev/null || {
    iptables -I INPUT 1 -s "$src" -p tcp --dport 7860 -j ACCEPT 2>/dev/null && { command -v netfilter-persistent >/dev/null 2>&1 && netfilter-persistent save >/dev/null 2>&1 || true; }
  }
done
exit 0
