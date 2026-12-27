"""Fail-closed, one-shot process gate for every SEARCH-61 Fastchess launch.

The advisory file lock serializes processes on one runner. The shared GitHub Actions
concurrency group serializes the eight repository workflows across separate runners.
A durable operation-identity claim rejects duplicate invocations on a runner across Run IDs and output paths, and
GITHUB_RUN_ATTEMPT > 1 is rejected so a manual workflow rerun cannot silently replay
a previously interrupted tournament.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import tempfile
import time
from typing import Any, Iterator, Sequence

from tools.search61_durable_claims import DurableClaimError, reserve_durable_claim
from tools.search61_resource_policy import ResourcePolicyError, validate_fastchess_launch


class FastchessGateError(RuntimeError):
    """Fastchess launch was rejected because exclusivity could not be proven."""


def _private_directory(path: Path) -> Path:
    """Create/open a private directory while rejecting symlinks in every path component."""
    raw_path = Path(path).expanduser()
    if ".." in raw_path.parts:
        raise FastchessGateError(f"Parent traversal is not permitted in gate path: {raw_path}")
    absolute = Path(os.path.abspath(raw_path))
    if not absolute.is_absolute():
        raise FastchessGateError(f"Gate directory must resolve to an absolute path: {raw_path}")
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise FastchessGateError("This platform cannot verify every gate directory component")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        directory_fd = os.open(absolute.anchor, flags)
        try:
            for component in absolute.parts[1:]:
                try:
                    next_fd = os.open(component, flags, dir_fd=directory_fd)
                except FileNotFoundError:
                    try:
                        os.mkdir(component, mode=0o700, dir_fd=directory_fd)
                    except FileExistsError:
                        pass
                    next_fd = os.open(component, flags, dir_fd=directory_fd)
                info = os.fstat(next_fd)
                if not stat.S_ISDIR(info.st_mode):
                    os.close(next_fd)
                    raise FastchessGateError(
                        f"Gate path component is not a directory: {component}"
                    )
                os.close(directory_fd)
                directory_fd = next_fd

            final_info = os.fstat(directory_fd)
            if hasattr(os, "getuid") and final_info.st_uid != os.getuid():
                raise FastchessGateError(f"Gate directory is not owned by this user: {absolute}")
            if stat.S_IMODE(final_info.st_mode) & 0o077:
                raise FastchessGateError(f"Gate directory permissions are broader than 0700: {absolute}")
        finally:
            os.close(directory_fd)
    except FastchessGateError:
        raise
    except OSError as exc:
        raise FastchessGateError(
            f"Cannot establish symlink-free gate directory {absolute}: {exc}"
        ) from exc
    return absolute


def _gate_paths() -> tuple[Path, Path]:
    configured = os.environ.get("SEARCH61_FASTCHESS_LOCK_PATH")
    if configured:
        lock_path = Path(configured).expanduser()
        if not lock_path.is_absolute():
            lock_path = Path.cwd() / lock_path
        if lock_path.name in ("", ".", ".."):
            raise FastchessGateError("Custom lock path must name a regular lock file")
        parent = _private_directory(lock_path.parent)
        return parent / lock_path.name, _private_directory(parent / "claims")
    parent = _private_directory(Path(tempfile.gettempdir()) / "pychess-search61-fastchess")
    return parent / "fastchess.lock", _private_directory(parent / "claims")


def _run_identity() -> tuple[str, str]:
    run_id = os.environ.get("GITHUB_RUN_ID")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    if run_id:
        if not run_id.isdecimal() or not attempt.isdecimal():
            raise FastchessGateError("GitHub run identity is malformed; refusing Fastchess")
        if int(attempt) != 1:
            raise FastchessGateError(
                "Fastchess is one-shot per GitHub run; rerun attempts are refused. "
                "Start a separately reviewed new workflow run instead."
            )
        return f"github:{os.environ.get('GITHUB_REPOSITORY', 'unknown')}:{run_id}", attempt
    if attempt != "1":
        raise FastchessGateError("Unexpected non-default GITHUB_RUN_ATTEMPT; refusing Fastchess")
    return f"local:{getattr(os, 'getuid', lambda: -1)()}:{socket.gethostname()}", attempt


def _open_global_lock(lock_path: Path, command: Sequence[str]) -> int:
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW") or not hasattr(fcntl, "flock"):
        raise FastchessGateError("This platform cannot prove the required POSIX one-shot lock")
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(lock_path, flags, 0o600)
        info = os.fstat(fd)
        path_info = lock_path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_ISLNK(path_info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)
        ):
            raise FastchessGateError("Global lock file failed ownership/type/inode verification")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        metadata = {
            "pid": os.getpid(),
            "hostname": socket.gethostname(),
            "github_repository": os.environ.get("GITHUB_REPOSITORY"),
            "github_run_id": os.environ.get("GITHUB_RUN_ID"),
            "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
            "github_workflow": os.environ.get("GITHUB_WORKFLOW"),
            "command_sha256": hashlib.sha256(
                json.dumps(list(command), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
            "acquired_unix_ns": time.time_ns(),
        }
        payload = json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, payload)
        os.fsync(fd)
        path_info_after = lock_path.lstat()
        if (info.st_dev, info.st_ino) != (path_info_after.st_dev, path_info_after.st_ino):
            raise FastchessGateError("Global lock path changed during acquisition")
        return fd
    except BlockingIOError as exc:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise FastchessGateError("Another SEARCH-61 Fastchess process already owns the global lock") from exc
    except Exception:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise


def _claim_once(claim_dir: Path, output_dir: Path, command: Sequence[str], operation_id: str) -> Path:
    run_key, attempt = _run_identity()
    if (
        not isinstance(operation_id, str)
        or not operation_id.strip()
        or len(operation_id) > 512
        or "\0" in operation_id
    ):
        raise FastchessGateError("Stable operation_id must be a non-empty string of at most 512 characters")
    operation_id = operation_id.strip()
    operation_path = str(Path(output_dir).resolve())
    repository_scope = os.environ.get("GITHUB_REPOSITORY") or socket.gethostname()
    claim_key = hashlib.sha256(
        (repository_scope + "\0" + operation_id).encode("utf-8")
    ).hexdigest()
    claim_path = claim_dir / f"{claim_key}.json"
    record = {
        "run_key": run_key,
        "run_attempt": attempt,
        "workflow": os.environ.get("GITHUB_WORKFLOW"),
        "operation_id": operation_id,
        "operation_path": operation_path,
        "command_sha256": hashlib.sha256(
            json.dumps(list(command), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
        "claimed_pid": os.getpid(),
        "claimed_unix_ns": time.time_ns(),
    }
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(claim_path, flags, 0o600)
    except FileExistsError as exc:
        raise FastchessGateError(
            f"This stable SEARCH-61 operation_id was already claimed: {operation_id}"
        ) from exc
    except OSError as exc:
        raise FastchessGateError(f"Cannot create one-shot claim {claim_path}: {exc}") from exc
    try:
        payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8")
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except Exception:
        try:
            claim_path.unlink()
        except OSError:
            pass
        raise
    return claim_path


@contextmanager
def launch_fastchess(
    command: Sequence[str],
    *,
    cwd: Path,
    output_dir: Path,
    stdout: Any,
    stderr: Any,
    text: bool = True,
    env: dict[str, str] | None = None,
    operation_id: str,
    termination_grace_seconds: float = 10.0,
) -> Iterator[subprocess.Popen]:
    """Acquire a repository-wide local lock and one-shot claim before spawning Fastchess.

    The lock descriptor is inherited by Fastchess. If the Python orchestrator crashes,
    the child keeps the lock until it exits; another launcher therefore fails closed.
    The caller retains responsibility for normal wait/timeout logic within the context.
    """
    if not isinstance(command, (list, tuple)) or not command or any(
        not isinstance(item, str) or not item for item in command
    ):
        raise FastchessGateError("Fastchess command must be a non-empty argv sequence")
    try:
        validate_fastchess_launch(command, cwd=cwd)
    except ResourcePolicyError as exc:
        raise FastchessGateError(f"Final Fastchess resource policy rejected launch: {exc}") from exc

    is_fastchess = Path(command[0]).name.lower() == "fastchess"
    durable_claim = None
    if is_fastchess:
        # SEARCH-61 processes may never fall back to a runner-local claim store.
        parts = operation_id.split(":")
        if len(parts) >= 3 and parts[0] in ("search61", "search61-fixed-time", "search61-crash-probe"):
            experiment_id, inferred_batch = parts[1], parts[2]
        else:
            experiment_id = hashlib.sha256(operation_id.encode("utf-8")).hexdigest()
            inferred_batch = Path(output_dir).name
        batch_id = inferred_batch or Path(output_dir).name
        run_key, attempt = _run_identity()
        try:
            durable_claim = reserve_durable_claim(
                experiment_id=experiment_id,
                operation_id=operation_id,
                batch_id=batch_id,
                command=command,
                run_key=run_key,
                run_attempt=attempt,
                resume_of_operation_key=os.environ.get("SEARCH61_RESUME_OF_OPERATION_KEY"),
                checkpoint_sha256=os.environ.get("SEARCH61_RESUME_CHECKPOINT_SHA256"),
            )
        except DurableClaimError as exc:
            raise FastchessGateError(f"Durable SEARCH-61 claim denied: {exc}") from exc

    lock_path, claim_dir = _gate_paths()
    lock_fd = _open_global_lock(lock_path, command)
    claim_path: Path | None = None
    process: subprocess.Popen | None = None
    try:
        if not is_fastchess:
            claim_path = _claim_once(claim_dir, Path(output_dir), command, operation_id)
        try:
            process = subprocess.Popen(
                list(command),
                cwd=cwd,
                stdout=stdout,
                stderr=stderr,
                text=text,
                env=env,
                close_fds=True,
                pass_fds=(lock_fd,),
            )
        except Exception:
            try:
                claim_path.unlink()
            except OSError:
                pass
            claim_path = None
            raise
        yield process
    finally:
        if process is not None and process.poll() is None:
            try:
                process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=termination_grace_seconds)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if process is not None and process.poll() is None:
            # Do not release the lock while a possibly live child may still be running.
            raise FastchessGateError("Fastchess child did not terminate; global lock retained")
        os.close(lock_fd)
