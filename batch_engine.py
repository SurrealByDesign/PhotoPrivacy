"""Discover local inputs and run bounded, independently verified exports."""
import errno
import os
import re
import stat
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from fields import PhotoError
import heic_photo
from photos import SourceBinding, render_photo, save_copy, source_note
from visuals import ORIGINAL, STALE
from receipts import artifact_status
from synthetic_profiles import ExportOptions


EXTENSIONS = {".png", ".jpg", ".jpeg", *heic_photo.EXTENSIONS}
MARKER = ".photoprivacy-batch-output"
MARKER_CONTENT = b"PhotoPrivacy batch output directory\n"
LARGE_IMAGE = 12_000_000
BATCH_NAME = re.compile(r"photo-([0-9]{6,})\.(?:png|jpe?g)", re.IGNORECASE)


def is_link(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) &
                                            stat.FILE_ATTRIBUTE_REPARSE_POINT)


def has_marker(folder):
    try:
        marker = folder / MARKER
        st = marker.lstat()
        return (stat.S_ISREG(st.st_mode) and not is_link(st) and st.st_size == len(MARKER_CONTENT)
                and marker.read_bytes() == MARKER_CONTENT)
    except OSError:
        return False


def identity(path, st):
    if not st.st_ino:
        # Windows scandir can omit the file index; a separate stat identifies hard links.
        try:
            st = path.stat(follow_symlinks=False)
        except OSError:
            pass
    return (st.st_dev, st.st_ino) if st.st_ino else os.path.normcase(str(path))


def signature(path):
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


class Outcome(Enum):
    READY = auto()
    VERIFIED = auto()
    FAILED = auto()
    SKIPPED = auto()
    CANCELLED = auto()


@dataclass(frozen=True)
class BatchReceipt:
    destination: Path
    sha256: str
    operation: str
    metrics: dict
    folder: Path
    options: ExportOptions
    preserve: bool
    source: Path
    source_sha256: str
    source_signature: tuple
    revision: object = ORIGINAL

    def matches(self, item, folder, options, preserve):
        target = folder / item.relative if preserve and folder else folder
        return (self.source == item.path and self.folder == folder and self.destination.parent == target
                and self.options == options and self.preserve == preserve)


@dataclass
class Item:
    path: Path
    relative: Path
    size: int
    identity: object
    outcome: Outcome = Outcome.READY
    failure: str = ""
    receipt: BatchReceipt | None = None
    artifact: str = ""
    note: str = ""

    @property
    def output(self):
        return self.receipt.destination if self.receipt else None

    @property
    def failed(self):
        return self.outcome is Outcome.FAILED

    @property
    def status(self):
        if self.failed:
            return "Failed · " + self.failure
        if self.outcome is Outcome.CANCELLED:
            return "Cancelled"
        if self.artifact in ("missing", "changed", "inaccessible"):
            return "Earlier file " + self.artifact
        if self.outcome is Outcome.SKIPPED:
            return "Skipped · earlier save" if self.receipt else "Skipped"
        if self.outcome is Outcome.VERIFIED:
            return "Verified at save"
        return "Ready"


@dataclass
class Discovery:
    items: list = field(default_factory=list)
    roots: set = field(default_factory=set)
    unsupported: int = 0
    duplicates: int = 0
    inaccessible: int = 0
    excluded: int = 0


def discover(inputs, recursive=False, destinations=(), removed=(), stopped=lambda: False):
    result = Discovery()
    seen_dirs, seen_files = set(), set()
    banned = {Path(folder).resolve() for folder in destinations if folder}
    removed = set(removed)
    for selected in inputs:
        if stopped():
            break
        original = Path(selected).absolute()
        try:
            selected_stat = original.lstat()
            if is_link(selected_stat):
                result.excluded += 1
                continue
            source = original.resolve()
            is_folder = stat.S_ISDIR(selected_stat.st_mode)
            result.roots.add(source if is_folder else source.parent)
        except OSError:
            result.inaccessible += 1
            continue
        # Preserve a root name when combining multiple trees, including files with the same basename.
        root_name = source.name or "Photos"
        stack = [(source, Path(root_name) if is_folder else Path(), selected_stat)]
        while stack and not stopped():
            path, rel, st = stack.pop()
            if path in banned or any(folder in path.parents for folder in banned):
                result.excluded += 1
                continue
            if stat.S_ISDIR(st.st_mode):
                key = identity(path, st)
                if key in seen_dirs:
                    result.duplicates += 1
                    continue
                # An explicitly selected, formerly used folder may be intentionally reused.
                if path != source and has_marker(path):
                    result.excluded += 1
                    continue
                seen_dirs.add(key)
                children = []
                try:
                    with os.scandir(path) as directory:
                        for entry in directory:
                            if stopped():
                                return result
                            try:
                                child = entry.stat(follow_symlinks=False)
                            except OSError:
                                result.inaccessible += 1
                                continue
                            if is_link(child):
                                result.excluded += 1
                            elif stat.S_ISDIR(child.st_mode):
                                if recursive:
                                    children.append((Path(entry.path), rel / entry.name, child))
                            elif stat.S_ISREG(child.st_mode) and entry.name != MARKER:
                                children.append((Path(entry.path), rel, child))
                except OSError:
                    result.inaccessible += 1
                    continue
                children.sort(key=lambda entry: entry[0].name.casefold(), reverse=True)
                stack.extend(children)
            elif stat.S_ISREG(st.st_mode):
                key = identity(path, st)
                if key in removed:
                    continue
                if key in seen_files:
                    result.duplicates += 1
                    continue
                seen_files.add(key)
                if path.suffix.casefold() in EXTENSIONS:
                    result.items.append(Item(path, rel, st.st_size, key))
                else:
                    result.unsupported += 1
    return result


def validate_destination(folder, inputs, *, scanned_roots=False):
    if not folder:
        raise PhotoError("Choose a separate output folder.")
    target = Path(folder).resolve()
    if not target.is_dir():
        raise PhotoError("The output folder no longer exists. Choose another folder.")
    for path in inputs:
        if not scanned_roots:
            path = Path(path).resolve()
            if not path.is_dir():
                path = path.parent
        if path == target or target in path.parents:
            raise PhotoError("Choose an output folder separate from your input folders.")
    return target


def prepare_destination(target):
    marker = target / MARKER
    try:
        stream = marker.open("xb")
    except FileExistsError:
        if not has_marker(target):
            raise PhotoError("A file with the batch directory marker name already exists. Choose another folder.")
        return
    try:
        with stream:
            stream.write(MARKER_CONTENT)
    except OSError:
        marker.unlink(missing_ok=True)
        raise


def output_folder(root, relative):
    # Refuse redirection through a pre-existing junction/symlink in a preserved tree.
    if relative.is_absolute() or ".." in relative.parts:
        raise PhotoError("The relative folder is outside the destination.")
    folder = root
    for name in relative.parts:
        folder = folder / name
        folder.mkdir(exist_ok=True)
        st = folder.lstat()
        if is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise PhotoError("A destination subfolder is a link or is unavailable.")
    return folder


def error_text(exc):
    if isinstance(exc, PhotoError):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "Access denied. Check file and folder permissions."
    if isinstance(exc, FileNotFoundError):
        return "The input or output folder is no longer available."
    if isinstance(exc, UnidentifiedImageError):
        return "Unreadable image. Check that this is a complete JPEG, PNG or HEIC."
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in {39, 112}:
            return "The output drive is full. Free space and retry."
        if exc.errno == errno.EROFS:
            return "The destination is read-only. Choose another folder."
        return "File access failed. Check the file and destination, then retry."
    return "Could not process this photo. Other files can continue."


@dataclass
class BatchReport:
    discovered: int
    unsupported: int
    input_bytes: int
    output_format: str
    randomized: bool
    synthetic: bool
    elapsed: float = 0
    verified: int = 0
    failed: int = 0
    skipped: int = 0
    output_bytes: int = 0
    cancelled: bool = False
    duplicates: int = 0
    inaccessible: int = 0
    excluded: int = 0
    unfinished: int = 0
    retry: bool = False

    @property
    def processed(self):
        return self.verified + self.failed

    @property
    def skipped_only(self):
        # RC3 included cancellations in skipped. Preserve that engine API but
        # present mutually exclusive outcome counts in the UI and saved report.
        return self.skipped - self.unfinished

    @property
    def headline(self):
        if self.cancelled:
            return "Batch cancelled"
        if not self.discovered:
            return "No supported photos"
        if not self.verified:
            return "No new copies saved"
        title = f"{self.verified:,} saved"
        if self.failed:
            title += f" · {self.failed:,} failed"
        return ("Retry · " if self.retry else "") + title

    @property
    def result(self):
        if not self.verified:
            if self.unfinished:
                return "No new copies saved."
            if self.failed:
                return "Check failed files before retrying."
            if self.skipped_only:
                return "All eligible photos were skipped."
            return "No eligible photos."
        kind = "only synthetic metadata" if self.synthetic else "no source metadata"
        noun = "copy" if self.verified == 1 else "copies"
        return f"{self.verified:,} {noun} verified at save with {kind}."

    def summary(self):
        return {
            "Total files discovered": self.discovered + self.unsupported,
            "Photographs discovered": self.discovered, "Successfully processed": self.verified,
            "Eligible photographs": self.discovered, "Processed photographs": self.processed,
            "Clean copies verified": 0 if self.synthetic else self.verified,
            "Synthetic copies verified": self.verified if self.synthetic else 0,
            "Verified exports": self.verified, "Unsupported files": self.unsupported,
            "Failed files": self.failed, "Skipped photographs": self.skipped_only,
            "Cancelled photographs": self.unfinished, "Retry failed files": self.retry,
            "Duplicate inputs ignored": self.duplicates, "Inaccessible scan entries": self.inaccessible,
            "Excluded links or output directories": self.excluded,
            "Elapsed seconds": round(self.elapsed, 2),
            "Verified photos per second": round(self.verified / self.elapsed, 2) if self.elapsed else 0,
            "Input bytes": self.input_bytes, "Output bytes": self.output_bytes,
            "Output format": self.output_format, "Random filenames": self.randomized,
            "Synthetic metadata": self.synthetic, "Cancelled": self.cancelled,
        }


class Cancelled(Exception):
    pass


class BatchRun:
    """Two small-photo workers share a queue. At most one large image decodes at once."""

    def __init__(self, discovery, folder, options, *, preserve=False, skip_done=True, only_failed=False,
                 visuals=None):
        self.items = list(discovery.items)
        self.visuals = visuals
        self.versions = {item.path: visuals.current(item.path, item.identity) if visuals else ORIGINAL
                         for item in self.items}
        self.folder = Path(folder).resolve()
        self.options, self.preserve = options, preserve
        self.skip_done, self.only_failed = skip_done, only_failed
        self.report = BatchReport(len(self.items), discovery.unsupported, sum(i.size for i in self.items),
                                  options.output_format, options.random_names, options.synthetic,
                                  duplicates=discovery.duplicates, inaccessible=discovery.inaccessible,
                                  excluded=discovery.excluded, retry=only_failed)
        self.condition = threading.Condition()
        self.large_lock = threading.Lock()
        self.number_lock = threading.Lock()
        self.number_bases = {}
        self.paused = self.cancelled = False
        self.paused_at = None
        self.pause_seconds = 0
        self.started = None
        self.done = 0
        self.active = {}
        self.changes = deque()
        self.destination_error = ""

    def pause(self, value=True):
        with self.condition:
            if value and self.paused_at is None:
                self.paused_at = time.monotonic()
            elif not value and self.paused_at is not None:
                self.pause_seconds += time.monotonic() - self.paused_at
                self.paused_at = None
            self.paused = value
            self.condition.notify_all()

    def cancel(self):
        with self.condition:
            self.cancelled = True
            self.condition.notify_all()

    def gate(self):
        with self.condition:
            self.condition.wait_for(lambda: not self.paused or self.cancelled)
            if self.cancelled:
                raise Cancelled()

    def snapshot(self):
        with self.condition:
            changes = list(self.changes)
            self.changes.clear()
            return self.done, dict(self.active), changes

    def active_seconds(self):
        with self.condition:
            now = self.paused_at or time.monotonic()
            return max(0, now - (self.started or now) - self.pause_seconds)

    def stage(self, index, label):
        self.gate()
        with self.condition:
            self.active[index] = label

    def up_to_date(self, item):
        receipt = item.receipt
        if not self.skip_done or not receipt or not receipt.matches(item, self.folder, self.options, self.preserve):
            return False
        if receipt.revision is not self.versions[item.path]:
            return False
        if self.visuals and self.visuals.current(item.path, item.identity) is not receipt.revision:
            return False
        try:
            if signature(item.path) != receipt.source_signature:
                return False
        except OSError:
            return False
        return (artifact_status(item.path, receipt.source_sha256) == "verified"
                and artifact_status(receipt.destination, receipt.sha256) == "verified")

    def sequence(self, folder, index):
        if self.options.random_names:
            return index + 1
        with self.number_lock:
            if folder not in self.number_bases:
                # Find a free range once per destination, before any of our own workers
                # publish there. Final publication still handles another process racing us.
                with os.scandir(folder) as entries:
                    occupied = sorted(int(match[1]) for entry in entries
                                      if (match := BATCH_NAME.fullmatch(entry.name)))
                base = 0
                for number in occupied:
                    if number > base + len(self.items):
                        break
                    base = max(base, number)
                self.number_bases[folder] = base
            return self.number_bases[folder] + index + 1

    def process(self, index, item):
        sig = signature(item.path)
        self.stage(index, "Reading")
        binding = SourceBinding()
        binding.pin(item.path)
        source_digest = binding.digest.hex()
        revision = self.versions[item.path]
        revision.check(binding.digest)
        if self.visuals and self.visuals.current(item.path, binding.identity) is not revision:
            raise PhotoError(STALE)
        try:
            with Image.open(item.path, formats=["PNG", "JPEG", "HEIF"]) as header:
                large = header.width * header.height >= LARGE_IMAGE
        except (OSError, ValueError, SyntaxError):
            # The existing renderer can discard unreadable ancillary chunks and still recover pixels.
            large = True
        item.note = source_note(item.path, binding=binding)
        with self.large_lock if large else nullcontext():
            self.stage(index, "Decoding")
            with render_photo(item.path, binding=binding) as original:
                pixels = revision.compose(original, binding.digest)
                if signature(item.path) != sig:
                    raise PhotoError("The source changed during reading. Retry this photo.")
                # A previously damaged input may have been replaced between attempts.
                item.size = sig[2]
                target = output_folder(self.folder, item.relative) if self.preserve else self.folder
                fields = self.options.fields_for(index=index)
                metrics = {}
                output = save_copy(pixels, fields, target, source_path=item.path,
                                   source_binding=binding, redaction_mask=revision.mask(),
                                   publication=self.visuals.request(item.path, binding, revision) if self.visuals else None,
                                   native_exif=True, sequence=self.sequence(target,index), **self.options.file_kwargs(),
                                   verify_report=metrics.update,
                                   progress=lambda phase: self.stage(index, phase))
        operation = "Batch synthetic" if fields else "Batch clean"
        if revision.plan:
            operation += " · Visual edits included"
        item.receipt = BatchReceipt(output, metrics["sha256"], operation, metrics, self.folder,
                                    self.options, self.preserve, item.path, source_digest, sig, revision)
        item.artifact = artifact_status(output, item.receipt.sha256)
        if item.artifact != "verified":
            raise PhotoError(f"The published file is {item.artifact}. Check the destination and retry.")
        return output.stat().st_size

    def worker(self, pending):
        while True:
            try:
                self.gate()
            except Cancelled:
                return
            with self.condition:
                if not pending:
                    return
                index, item = pending.popleft()
            state, size, error = Outcome.VERIFIED, 0, ""
            try:
                if self.only_failed and not item.failed:
                    state = Outcome.SKIPPED
                elif not self.only_failed and self.up_to_date(item):
                    state = Outcome.SKIPPED
                    item.artifact = "verified"
                elif self.destination_error:
                    state = Outcome.FAILED
                    error = self.destination_error
                else:
                    size = self.process(index, item)
            except Cancelled:
                state = Outcome.CANCELLED
            except Exception as exc:
                state = Outcome.FAILED
                error = error_text(exc)
                if self.active.get(index) == "Verifying" and not error.lower().startswith("verification failed"):
                    error = "Verification failed. " + error
            with self.condition:
                self.active.pop(index, None)
                item.outcome = state
                item.failure = error
                if state is Outcome.VERIFIED:
                    self.report.verified += 1
                    self.report.output_bytes += size
                elif state is Outcome.FAILED:
                    self.report.failed += 1
                else:
                    self.report.skipped += 1
                    if state is Outcome.CANCELLED:
                        self.report.unfinished += 1
                self.changes.append((index, item.status))
                self.done += 1

    def run(self):
        self.started = time.monotonic()
        if not self.items:
            return self.report
        try:
            if not self.cancelled:
                prepare_destination(self.folder)
        except (OSError, PhotoError) as exc:
            # Keep retry scope, cancellation and receipt checks on the regular worker path.
            self.destination_error = error_text(exc)
        pending = deque(enumerate(self.items))
        count = min(2, os.cpu_count() or 1, len(self.items))
        if count:
            with ThreadPoolExecutor(max_workers=count, thread_name_prefix="BatchPhoto") as pool:
                futures = [pool.submit(self.worker, pending) for _ in range(count)]
                for future in futures:
                    future.result()
        with self.condition:
            for index, item in pending:
                item.outcome = Outcome.CANCELLED
                self.changes.append((index, item.status))
            self.report.unfinished += len(pending)
            self.report.skipped += len(pending)
            self.report.input_bytes = sum(item.size for item in self.items)
            self.report.cancelled = self.report.unfinished > 0
            self.report.elapsed = time.monotonic() - self.started
        return self.report

# SPDX-License-Identifier: MPL-2.0
