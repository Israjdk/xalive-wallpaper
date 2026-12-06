"""MPV IPC wrapper and player management."""

import contextlib
import json
import math
import socket
import subprocess
import tempfile
import typing
from pathlib import Path

from .exceptions import MpvStartError

FADE_SECONDS = 0.7


def die_with_parent():
    """PR_SET_PDEATHSIG: kernel stops mpv if parent dies without cleanup."""
    try:
        import ctypes

        ctypes.CDLL('libc.so.6', use_errno=True).prctl(1, 15)  # SIGTERM
    except OSError:
        pass


class MpvPlayer:
    """Single MPV player instance with IPC socket."""

    def __init__(
        self,
        mpv_path: str,
        video: str,
        window_xid: int,
        fit: str = 'cover',
        audio: bool = True,
        volume: int = 100,
        fps_limit: int = 0,
        start_position: float | None = None,
        socket_path: Path | None = None,
    ):
        self.mpv_path = mpv_path
        self.video = video
        self.window_xid = window_xid
        self.socket_path = socket_path or Path(tempfile.mkdtemp(prefix='mpv-')) / 'socket'
        self.process: subprocess.Popen | None = None

        self._start(fit, audio, volume, fps_limit, start_position)

    def _start(
        self, fit: str, audio: bool, volume: int, fps_limit: int, start_position: float | None
    ):
        command = [
            self.mpv_path,
            '--no-terminal',
            '--force-window=yes',
            '--no-osc',
            '--hwdec=auto-safe',
            '--profile=fast',
            '--demuxer-max-bytes=16MiB',
            '--demuxer-max-back-bytes=0',
            '--load-scripts=no',
            '--ytdl=no',
            '--sub-auto=no',
            '--loop-file=inf',
            '--no-input-default-bindings',
            '--no-input-cursor',
            f'--input-ipc-server={self.socket_path}',
            f'--wid={self.window_xid}',
        ]
        if not audio:
            command.append('--no-audio')
        else:
            command.append(f'--volume={volume}')
        if fps_limit:
            command.append(f'--vf=fps={fps_limit}')
        if start_position is not None and math.isfinite(start_position) and start_position >= 0:
            command.append(f'--start={start_position:.3f}')
        if fit == 'cover':
            command.append('--panscan=1.0')
        command.append(self.video)

        try:
            self.process = subprocess.Popen(command, preexec_fn=die_with_parent)
        except OSError as e:
            raise MpvStartError(f'Failed to start mpv: {e}') from e

    def get_time_pos(self) -> float | None:
        """Get current playback position via IPC."""
        result = self._ipc_command(['get_property', 'time-pos'])
        return float(result) if result is not None else None

    def set_property(self, name: str, value) -> bool:
        """Set an mpv property via IPC."""
        result = self._ipc_command(['set_property', name, value])
        return result is not None

    def pause(self) -> bool:
        return self.set_property('pause', True)

    def resume(self) -> bool:
        return self.set_property('pause', False)

    def _ipc_command(self, command: list) -> typing.Any:
        try:
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(0.5)
            client.connect(str(self.socket_path))
            client.sendall((json.dumps({'command': command}) + '\n').encode())
            response = bytearray()
            while b'\n' not in response:
                chunk = client.recv(4096)
                if not chunk:
                    break
                response.extend(chunk)
            reply = json.loads(response.split(b'\n', 1)[0].decode())
            return reply.get('data')
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        finally:
            with contextlib.suppress(OSError):
                client.close()

    def wait_ready(self, timeout: float = 5.0) -> bool:
        """Wait until player is ready (reports time-pos)."""
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.get_time_pos() is not None:
                return True
            time.sleep(0.05)
        return False

    def terminate(self, wait_timeout: float = 3.0) -> bool:
        """Terminate player gracefully."""
        if self.process is None or self.process.poll() is not None:
            return True
        self.process.terminate()
        try:
            self.process.wait(timeout=wait_timeout)
            return True
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
            return False

    def cleanup(self):
        """Clean up socket directory."""
        import shutil

        if self.socket_path.parent.exists():
            shutil.rmtree(self.socket_path.parent, ignore_errors=True)


class MpvManager:
    """Manages multiple MPV players for multi-monitor setups."""

    def __init__(self, mpv_path: str, socket_dir: Path | None = None):
        self.mpv_path = mpv_path
        self.socket_dir = socket_dir or Path(tempfile.mkdtemp(prefix='xalive-'))
        self.players: list[MpvPlayer] = []
        self._socket_paths: list[Path] = []

    def start_players(
        self,
        areas: list,
        video: str,
        fit: str,
        audio: bool,
        volume: int,
        fps_limit: int,
        start_positions: list[float] | None = None,
    ):
        """Start one player per monitor area."""
        self.stop_all()

        for index, area in enumerate(areas):
            socket_path = self.socket_dir / f'mpv-{index}.sock'
            position = None
            if start_positions and index < len(start_positions):
                pos = start_positions[index]
                if pos is not None and math.isfinite(pos) and pos >= 0:
                    position = pos

            player = MpvPlayer(
                mpv_path=self.mpv_path,
                video=video,
                window_xid=area['window_xid'],
                fit=fit,
                audio=(audio and index == 0),
                volume=volume,
                fps_limit=fps_limit,
                start_position=position,
                socket_path=socket_path,
            )
            self.players.append(player)
            self._socket_paths.append(socket_path)

    def capture_positions(self) -> list[float | None]:
        """Get current time-pos from all players."""
        return [p.get_time_pos() for p in self.players]

    def send_property(self, name: str, value) -> list[bool]:
        """Send property to all players."""
        return [p.set_property(name, value) for p in self.players]

    def pause_all(self) -> list[bool]:
        return self.send_property('pause', True)

    def resume_all(self) -> list[bool]:
        return self.send_property('pause', False)

    def stop_all(self):
        for player in self.players:
            player.terminate()
        for player in self.players:
            player.cleanup()
        self.players.clear()
        self._socket_paths.clear()
        if self.socket_dir.exists():
            import shutil

            shutil.rmtree(self.socket_dir, ignore_errors=True)
        self.socket_dir = Path(tempfile.mkdtemp(prefix='xalive-'))

    def check_health(self) -> bool:
        """Check if all players are still running."""
        return all(
            player.process is not None and player.process.poll() is None
            for player in self.players
        )
