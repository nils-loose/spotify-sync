#!/usr/bin/env python3
"""
Synchronized music playback between two MacBooks.

Uses Cristian's algorithm for clock synchronization over local network.
One device runs as server, other as client.

Usage:
    Server:  python sync_play.py server
    Client:  python sync_play.py client <server_ip>

Both devices should have the same song queued up and paused at position 0.
"""

import socket
import struct
import time
import sys
import threading
import statistics
from dataclasses import dataclass
from typing import Optional, Tuple

from media_control import play, pause, set_position, get_position

# Config
SYNC_PORT = 31337
BROADCAST_PORT = 31338
BUFFER_SIZE = 1024
SYNC_ROUNDS = 20  # Number of round trips for offset estimation
PLAY_DELAY = 3.0  # Seconds in future to schedule playback


@dataclass
class TimeSync:
    """Result of time synchronization."""
    offset: float  # Local clock is ahead of remote by this amount
    rtt: float     # Round-trip time
    accuracy: float  # Estimated accuracy (RTT/2)


def get_local_ip() -> str:
    """Get local IP address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        ip = s.getsockname()[0]
    except Exception:
        ip = '127.0.0.1'
    finally:
        s.close()
    return ip


def sync_time_client(server_addr: str, rounds: int = SYNC_ROUNDS) -> TimeSync:
    """
    Cristian's Algorithm implementation.

    For each round:
    1. Record local time T1
    2. Send request to server
    3. Server responds with its time Ts
    4. Record local time T2

    Offset = Ts - (T1 + RTT/2)
           = Ts - T1 - RTT/2

    Where RTT = T2 - T1
    """
    offsets = []
    rtts = []

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2.0)

    print(f"[*] Starting time sync with {server_addr} ({rounds} rounds)...")

    for i in range(rounds):
        try:
            t1 = time.time()

            # Send sync request
            sock.sendto(b'SYNC', (server_addr, SYNC_PORT))

            # Receive server time
            data, _ = sock.recvfrom(BUFFER_SIZE)
            t2 = time.time()

            ts = struct.unpack('!d', data)[0]

            rtt = t2 - t1
            offset = ts - t1 - (rtt / 2)

            offsets.append(offset)
            rtts.append(rtt)

            # Small delay between rounds
            time.sleep(0.05)

        except socket.timeout:
            print(f"  Round {i+1}: timeout")
            continue

    sock.close()

    if not offsets:
        raise Exception("No successful sync rounds")

    # Use median to filter outliers
    median_offset = statistics.median(offsets)
    median_rtt = statistics.median(rtts)

    # Filter to samples within 1 std dev of median RTT
    if len(rtts) > 5:
        rtt_std = statistics.stdev(rtts)
        filtered = [(o, r) for o, r in zip(offsets, rtts)
                    if abs(r - median_rtt) < rtt_std]
        if filtered:
            offsets, rtts = zip(*filtered)
            median_offset = statistics.median(offsets)
            median_rtt = statistics.median(rtts)

    accuracy = median_rtt / 2

    print(f"[+] Sync complete:")
    print(f"    Offset: {median_offset*1000:.2f}ms (local {'ahead' if median_offset > 0 else 'behind'})")
    print(f"    RTT: {median_rtt*1000:.2f}ms")
    print(f"    Accuracy: ±{accuracy*1000:.2f}ms")

    return TimeSync(offset=median_offset, rtt=median_rtt, accuracy=accuracy)


def run_sync_server(stop_event: threading.Event) -> None:
    """Run time sync server responding to Cristian's algorithm requests."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', SYNC_PORT))
    sock.settimeout(0.5)

    print(f"[*] Time sync server listening on port {SYNC_PORT}")

    while not stop_event.is_set():
        try:
            data, addr = sock.recvfrom(BUFFER_SIZE)
            if data == b'SYNC':
                # Respond with current time immediately
                ts = time.time()
                sock.sendto(struct.pack('!d', ts), addr)
        except socket.timeout:
            continue

    sock.close()


def wait_until(target_time: float, sync: Optional[TimeSync] = None) -> None:
    """
    Spin-wait until target time with high precision.

    Args:
        target_time: Unix timestamp to wait for (in server's time domain)
        sync: If provided, adjusts for clock offset
    """
    # Convert server time to local time
    if sync:
        local_target = target_time + sync.offset
    else:
        local_target = target_time

    # Coarse wait (sleep) until we're close
    while True:
        now = time.time()
        remaining = local_target - now
        if remaining <= 0.01:  # Last 10ms: spin
            break
        elif remaining > 0.1:
            time.sleep(remaining - 0.1)
        else:
            time.sleep(0.001)

    # Spin-wait for final precision
    while time.time() < local_target:
        pass


def run_server():
    """Run as coordination server."""
    local_ip = get_local_ip()
    print(f"[*] Server mode on {local_ip}")
    print(f"[*] Tell client to run: python sync_play.py client {local_ip}")

    # Start time sync server
    stop_sync = threading.Event()
    sync_thread = threading.Thread(target=run_sync_server, args=(stop_sync,))
    sync_thread.daemon = True
    sync_thread.start()

    # Wait for client connection on coordination channel
    coord_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    coord_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    coord_sock.bind(('', SYNC_PORT + 1))
    coord_sock.listen(1)

    print(f"[*] Waiting for client to connect...")
    client_sock, client_addr = coord_sock.accept()
    print(f"[+] Client connected from {client_addr[0]}")

    # Wait for client to report sync complete
    msg = client_sock.recv(BUFFER_SIZE)
    if msg != b'SYNC_DONE':
        print("[-] Unexpected message from client")
        return

    print("[+] Client sync complete")

    # Make sure music is paused at start
    pause()
    set_position(0)
    time.sleep(0.5)

    input("\n[?] Press ENTER when both devices have the same song queued and paused...")

    # Calculate play time: now + PLAY_DELAY seconds
    play_time = time.time() + PLAY_DELAY

    # Send play time to client
    print(f"[*] Scheduling playback in {PLAY_DELAY}s...")
    client_sock.send(struct.pack('!d', play_time))

    # Wait for acknowledgment
    ack = client_sock.recv(BUFFER_SIZE)
    if ack != b'ACK':
        print("[-] No acknowledgment from client")
        return

    print(f"[*] Waiting for synchronized moment...")

    # Wait until play time
    wait_until(play_time)

    # PLAY!
    play()
    actual_time = time.time()

    print(f"[+] PLAY! (drift: {(actual_time - play_time)*1000:.2f}ms)")

    # Cleanup
    client_sock.close()
    coord_sock.close()
    stop_sync.set()
    sync_thread.join(timeout=1)


def run_client(server_ip: str):
    """Run as client connecting to server."""
    print(f"[*] Client mode, connecting to {server_ip}")

    # Step 1: Synchronize clocks
    sync = sync_time_client(server_ip, rounds=SYNC_ROUNDS)

    # Step 2: Connect to coordination channel
    coord_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    coord_sock.connect((server_ip, SYNC_PORT + 1))
    print("[+] Connected to server")

    # Tell server we're synced
    coord_sock.send(b'SYNC_DONE')

    # Make sure music is paused at start
    pause()
    set_position(0)

    print("[*] Waiting for server to initiate playback...")

    # Receive play time from server
    data = coord_sock.recv(BUFFER_SIZE)
    play_time = struct.unpack('!d', data)[0]

    # Acknowledge
    coord_sock.send(b'ACK')

    # Calculate local wait time
    now = time.time()
    server_now = now - sync.offset  # What time server thinks it is
    wait_secs = play_time - server_now

    print(f"[*] Play scheduled in {wait_secs:.2f}s (server time: {play_time})")

    # Wait until play time (adjusting for offset)
    wait_until(play_time, sync)

    # PLAY!
    play()
    actual_time = time.time()
    local_play_time = play_time + sync.offset

    print(f"[+] PLAY! (drift: {(actual_time - local_play_time)*1000:.2f}ms)")

    coord_sock.close()


def discover_server(timeout: float = 5.0) -> Optional[str]:
    """Try to discover server via broadcast."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(timeout)

    print(f"[*] Searching for server...")

    try:
        sock.sendto(b'DISCOVER', ('<broadcast>', BROADCAST_PORT))
        data, addr = sock.recvfrom(BUFFER_SIZE)
        if data == b'SERVER_HERE':
            print(f"[+] Found server at {addr[0]}")
            return addr[0]
    except socket.timeout:
        pass
    finally:
        sock.close()

    return None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        print("\nQuick start:")
        print("  1. On MacBook A: python sync_play.py server")
        print("  2. On MacBook B: python sync_play.py client <IP_OF_A>")
        print("  3. Queue the same song on both, paused at beginning")
        print("  4. Press ENTER on server when ready")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == 'server':
        run_server()
    elif mode == 'client':
        if len(sys.argv) < 3:
            # Try auto-discovery
            server_ip = discover_server()
            if not server_ip:
                print("[-] No server IP provided and auto-discovery failed")
                print("Usage: python sync_play.py client <server_ip>")
                sys.exit(1)
        else:
            server_ip = sys.argv[2]
        run_client(server_ip)
    elif mode == 'test':
        # Test media control
        print("[*] Testing play/pause...")
        play()
        time.sleep(2)
        pause()
        print("[+] Test complete")
    else:
        print(f"Unknown mode: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
