"""Session-only composition snapshots. No Tk calls from export workers."""
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock

from cropping import pixel_digest
from editing import EditPlan
from fields import PhotoError
from photos import SOURCE_CHANGED, render_photo

PENDING = "Finish or cancel the pending edit in Redact & Clean before saving."
STALE = "Visual edits changed. Review the updated photo and save again."
INCLUDED = "Visual edits included"


@dataclass(frozen=True, eq=False, slots=True)
class Revision:
    # Identity, not equality, distinguishes even an undo/redo round trip.
    digest: bytes | None = None
    plan: EditPlan | None = None
    pending: bool = False

    def check(self, digest):
        if self.digest is not None and self.digest != digest:
            raise PhotoError(SOURCE_CHANGED)
        if self.pending:
            raise PhotoError(PENDING)

    def compose(self, pixels, digest):
        self.check(digest)
        return self.plan.compose(pixels) if self.plan else pixels

    def mask(self):
        return self.plan.redaction_mask() if self.plan else None


ORIGINAL = Revision()


class VisualSession:
    """A path retains its pin across replacement. File IDs also recognize hard links.

    File IDs or names alone never authorize replay. The file SHA and the plan's
    oriented pixel SHA must both agree. Derivatives have their own identities.
    """
    def __init__(self):
        self._lock = RLock()
        self._by_path = {}
        self._by_file = {}
        self.parked = {}  # Tk only, instructions for saved photos removed from the collection

    def current(self, path, identity=None):
        with self._lock:
            direct = self._by_path.get(path, ORIGINAL)
            other = self._by_file.get(identity, ORIGINAL)
            if direct.digest is not None:
                # A changed pathname cannot inherit another photo's history.
                return direct
            return other if other is not ORIGINAL else direct

    def record(self, path, binding, plan, pending):
        if binding is None or binding.digest is None:
            return
        if plan is not None and not plan.operations:
            plan = None
        digest = binding.digest if plan or pending else None
        with self._lock:
            old = self.current(path, binding.identity)
            if (old.plan, old.pending, old.digest) == (plan, pending, digest):
                return
            new = Revision(digest, plan, pending)
            self._by_path[path] = new
            if binding.identity is not None:
                self._by_file[binding.identity] = new

    @contextmanager
    def publication(self, path, binding, revision):
        # Only serialize the final no-overwrite rename with visual state changes.
        # Decoding, verification and source hashing happen outside this lock.
        with self._lock:
            if self.current(path, binding.identity) is not revision:
                raise PhotoError(STALE)
            yield

    def request(self, path, binding, revision):
        if self.current(path, binding.identity) is not revision:
            raise PhotoError(STALE)
        revision.check(binding.digest)
        return self.publication(path, binding, revision)


def confirm_preview(path, binding, revision, image):
    """Rebuild an edited preview independently of the displayed image before encoding."""
    revision.check(binding.digest)
    if revision.plan:
        fresh = revision.compose(render_photo(path, binding=binding), binding.digest)
        if fresh.size != image.size or pixel_digest(fresh) != pixel_digest(image):
            raise PhotoError(STALE)
    else:
        with binding.read(path):
            pass


class VisualPreview:
    """Shared Quick Clean and View & Edit preview lifecycle, on the Tk thread."""
    revision = ORIGINAL
    visual_problem = ""
    visual_rendering = False

    @property
    def visuals(self):
        return self._root().visuals

    def current_visual(self):
        return self.visuals.current(self.path, self.binding.identity)

    def prepare_visual(self, path, binding, inspected):
        # Called on a worker with an already bound inspection.
        image, snapshot = inspected
        rev = self.visuals.current(path, binding.identity)
        if rev.plan and rev.digest == binding.digest:
            image = rev.plan.compose(image)
        problem = ""
        try:
            rev.check(binding.digest)
        except PhotoError as exc:
            problem = str(exc)
        return image, snapshot, rev, problem

    def visual_notice(self):
        if self.visual_problem:
            return self.visual_problem
        if self.revision.plan:
            return INCLUDED + " · Metadata from original"
        return ""

    def sync_visual(self):
        if self.busy or not self.path or self.visual_rendering:
            return
        revision = self.current_visual()
        if revision is self.revision:
            return
        self.invalidate_visual()
        path, binding = self.path, self.binding
        self.visual_rendering = self.busy = True
        self.display_visual(None, "Updating visual edits…")

        def ready(result):
            self.visual_rendering = self.busy = False
            if self.path != path or self.binding is not binding:
                self.sync_visual()
                return
            if self.current_visual() is not revision:
                self.revision = revision
                self.sync_visual()
                return
            image, problem = result
            self.revision = revision
            self.visual_problem = problem
            self.display_visual(image, problem)

        def rebuild():
            revision.check(binding.digest)
            return revision.compose(render_photo(path, binding=binding), binding.digest), ""

        def failed(message):
            ready((None, message))

        self.jobs.run(rebuild, ready, failed)

    def visual_ready(self):
        if self.visual_rendering:
            self.status.set("Updating the preview. Wait for the visual edits before saving.")
            return False
        if self.current_visual() is not self.revision:
            self.sync_visual()
            return False
        if self.visual_problem:
            self.status.set(self.visual_problem)
            if self.revision.pending:
                self.transfer("redact")
            return False
        return True
# SPDX-License-Identifier: MPL-2.0
