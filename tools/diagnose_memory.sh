#!/bin/sh
# Read-only diagnostic; no service or memory settings are modified.
set -u
printf '\n=== RAM / swap / disk ===\n'
free -h
swapon --show
df -h /
printf '\n=== Service / cgroup ===\n'
systemctl show lighterbot -p MemoryCurrent -p MemoryPeak -p MemoryMax -p MemoryHigh -p MemorySwapMax -p OOMPolicy -p MainPID
printf '\n=== Recent kernel OOM messages ===\n'
journalctl -k --since '3 days ago' --no-pager | grep -Ei 'oom|out of memory|killed process|memory cgroup' || true
printf '\n=== Application memory log ===\n'
journalctl -u lighterbot --since '3 days ago' --no-pager | grep -E 'memory peak|oom-kill|Research memory' | tail -30 || true
