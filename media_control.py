#!/usr/bin/env python3
"""
Media control for macOS - triggers play/pause using system commands.
"""

import subprocess
import sys


def play_pause():
    """Trigger play/pause using osascript (AppleScript)."""
    # Method 1: Direct media key simulation via AppleScript
    script = '''
    tell application "System Events"
        key code 49 using {command down, shift down}
    end tell
    '''

    # Method 2: More reliable - use Spotify/Music app directly
    # Try Spotify first, fall back to Music app
    spotify_script = '''
    tell application "System Events"
        if (name of processes) contains "Spotify" then
            tell application "Spotify" to playpause
            return "Spotify"
        else if (name of processes) contains "Music" then
            tell application "Music" to playpause
            return "Music"
        else
            -- Fallback: simulate media key
            key code 16 using {command down, shift down}
            return "MediaKey"
        end if
    end tell
    '''

    try:
        result = subprocess.run(
            ['osascript', '-e', spotify_script],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0:
            app = result.stdout.strip()
            print(f"[+] Play/Pause triggered via {app}")
            return True
        else:
            print(f"[-] Error: {result.stderr}")
            return False
    except Exception as e:
        print(f"[-] Exception: {e}")
        return False


def play():
    """Force play (not toggle)."""
    script = '''
    tell application "System Events"
        if (name of processes) contains "Spotify" then
            tell application "Spotify" to play
            return "Spotify"
        else if (name of processes) contains "Music" then
            tell application "Music" to play
            return "Music"
        end if
    end tell
    '''
    try:
        result = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=5)
        print(f"[+] Play triggered")
        return result.returncode == 0
    except Exception as e:
        print(f"[-] Exception: {e}")
        return False


def pause():
    """Force pause."""
    script = '''
    tell application "System Events"
        if (name of processes) contains "Spotify" then
            tell application "Spotify" to pause
            return "Spotify"
        else if (name of processes) contains "Music" then
            tell application "Music" to pause
            return "Music"
        end if
    end tell
    '''
    try:
        result = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=5)
        print(f"[+] Pause triggered")
        return result.returncode == 0
    except Exception as e:
        print(f"[-] Exception: {e}")
        return False


def get_position():
    """Get current playback position in seconds."""
    script = '''
    tell application "System Events"
        if (name of processes) contains "Spotify" then
            tell application "Spotify" to return player position
        else if (name of processes) contains "Music" then
            tell application "Music" to return player position
        end if
    end tell
    '''
    try:
        result = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            return float(result.stdout.strip())
    except:
        pass
    return None


def set_position(seconds):
    """Set playback position."""
    script = f'''
    tell application "System Events"
        if (name of processes) contains "Spotify" then
            tell application "Spotify" to set player position to {seconds}
        else if (name of processes) contains "Music" then
            tell application "Music" to set player position to {seconds}
        end if
    end tell
    '''
    try:
        subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=5)
        print(f"[+] Position set to {seconds}s")
        return True
    except Exception as e:
        print(f"[-] Exception: {e}")
        return False


if __name__ == "__main__":
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower()
        if cmd == "play":
            play()
        elif cmd == "pause":
            pause()
        elif cmd == "pos":
            pos = get_position()
            print(f"Position: {pos}s")
        elif cmd == "setpos" and len(sys.argv) > 2:
            set_position(float(sys.argv[2]))
        else:
            play_pause()
    else:
        play_pause()
