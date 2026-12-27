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


def _freeze_fastchess_config(command: Sequence[str], cwd: Path) -> tuple[list[str], Path | None, str | None]:
    """Validate and copy a config file into a private immutable snapshot for this child."""
    try:
        validate_fastchess_launch(command, cwd=cwd)
    except ResourcePolicyError as exc:
        raise FastchessGateError(f"Final Fastchess resource policy rejected launch: {exc}") from exc

    prepared = list(command)
    positions = [index for index, token in enumerate(prepared) if token == "-config"]
    if not positions:
        return prepared, None, None
    if len(positions) != 1 or positions[0] + 1 >= len(prepared):
        raise FastchessGateError("Fastchess config-file argument is malformed")
    config_arg = prepared[positions[0] + 1]
    if not config_arg.startswith("file=") or not config_arg[5:]:
        raise FastchessGateError("Fastchess config-file argument must use file=<path>")

    source = Path(config_arg[5:])
    if not source.is_absolute():
        source = Path(cwd) / source
    source_fd = None
    try:
        source_fd = os.open(
            source,
            os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
        )
        info = os.fstat(source_fd)
        path_info = source.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_ISLNK(path_info.st_mode)
            or info.st_nlink != 1
            or (info.st_dev, info.st_ino) != (path_info.st_dev, path_info.st_ino)
        ):
            raise FastchessGateError("Fastchess config source is not a stable regular file")
        with os.fdopen(source_fd, "rb") as stream:
            source_fd = None
            payload = stream.read(4 * 1024 * 1024 + 1)
        if len(payload) > 4 * 1024 * 1024:
            raise FastchessGateError("Fastchess config exceeds the 4 MiB safety bound")
        after_info = source.lstat()
        if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
            after_info.st_dev, after_info.st_ino, after_info.st_size, after_info.st_mtime_ns
        ):
            raise FastchessGateError("Fastchess config changed while being snapshotted")
    except FastchessGateError:
        raise
    except OSError as exc:
        raise FastchessGateError(f"Cannot securely read Fastchess config {source}: {exc}") from exc
    finally:
        if source_fd is not None:
            os.close(source_fd)

    snapshot_dir = Path(tempfile.mkdtemp(prefix="pychess-search61-config-"))
    try:
        os.chmod(snapshot_dir, 0o700)
        snapshot = snapshot_dir / "config.json"
        snapshot_fd = os.open(
            snapshot,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
            0o400,
        )
        with os.fdopen(snapshot_fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(snapshot, 0o400)
        prepared[positions[0] + 1] = f"file={snapshot}"
        # Re-validate the exact snapshot bytes the child will open.
        validate_fastchess_launch(prepared, cwd=cwd)
        return prepared, snapshot_dir, hashlib.sha256(payload).hexdigest()
    except Exception:
        import shutil
        shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise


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
    """Validate immutable resources, reserve a durable claim, then spawn the child.

    The local flock serializes processes on this Runner only. Real Fastchess is denied
    unless the shared external atomic claim service is configured and confirms the
    exact experiment, batch, Runner, command and config identity.
    """
    if not isinstance(command, (list, tuple)) or not command or any(
        not isinstance(item, str) or not item for item in command
    ):
        raise FastchessGateError("Fastchess command must be a non-empty argv sequence")

    executable = Path(command[0])
    resolved_executable = Path(os.path.realpath(executable))
    is_fastchess = (
        executable.name.lower() in {"fastchess", "fastchess.exe"}
        or resolved_executable.name.lower() in {"fastchess", "fastchess.exe"}
        # The CLI shape is authoritative when a wrapper/symlink gives the
        # executable a non-standard filename. Every Fastchess launch uses one
        # of these two entry forms and must therefore require the durable Claim.
        or "-engine" in command
        or "-config" in command
    )
    prepared_command = list(command)
    frozen_config_dir: Path | None = None
    config_digest: str | None = None
    if is_fastchess:
        prepared_command, frozen_config_dir, config_digest = _freeze_fastchess_config(command, cwd)
    else:
        try:
            validate_fastchess_launch(command, cwd=cwd)
        except ResourcePolicyError as exc:
            raise FastchessGateError(f"Final Fastchess resource policy rejected launch: {exc}") from exc

    lock_fd: int | None = None
    claim_path: Path | None = None
    process: subprocess.Popen | None = None
    try:
        lock_path, claim_dir = _gate_paths()
        lock_fd = _open_global_lock(lock_path, prepared_command)
        if is_fastchess:
            parts = operation_id.split(":")
            if len(parts) >= 3 and parts[0] in (
                "search61", "search61-fixed-time", "search61-crash-probe",
            ):
                experiment_id, inferred_batch = parts[1], parts[2]
            else:
                experiment_id = hashlib.sha256(operation_id.encode("utf-8")).hexdigest()
                inferred_batch = Path(output_dir).name
            batch_id = inferred_batch or Path(output_dir).name
            run_key, attempt = _run_identity()
            try:
                reserve_durable_claim(
                    experiment_id=experiment_id,
                    operation_id=operation_id,
                    batch_id=batch_id,
                    command=command,
                    config_sha256=config_digest,
                    run_key=run_key,
                    run_attempt=attempt,
                    resume_of_operation_key=os.environ.get("SEARCH61_RESUME_OF_OPERATION_KEY"),
                    checkpoint_sha256=os.environ.get("SEARCH61_RESUME_CHECKPOINT_SHA256"),
                )
            except DurableClaimError as exc:
                raise FastchessGateError(f"Durable SEARCH-61 claim denied: {exc}") from exc
        else:
            claim_path = _claim_once(claim_dir, Path(output_dir), prepared_command, operation_id)

        try:
            process = subprocess.Popen(
                prepared_command,
                cwd=cwd,
                stdout=stdout,
                stderr=stderr,
                text=text,
                env=env,
                close_fds=True,
                pass_fds=(lock_fd,),
            )
        except Exception:
            if claim_path is not None:
                try:
                    claim_path.unlink()
                except OSError:
                    pass
                claim_path = None
            # A durable Fastchess claim is retained on ambiguous spawn failure.
            raise
        yield process
    finally:
        try:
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
                raise FastchessGateError("Fastchess child did not terminate; global lock retained")
        finally:
            if lock_fd is not None:
                os.close(lock_fd)
            if frozen_config_dir is not None:
                import shutil
                shutil.rmtree(frozen_config_dir, ignore_errors=True)
