"""Find repeats in a project without relying on file names, order or camera clocks."""
import cv2
import numpy as np
from PIL import Image
from starlette.exceptions import HTTPException

from . import project_edits, project_media, shoot_proof


def signature(image):
    # Compare the original compositions even when the album copy is cropped or rotated.
    rgb = np.asarray(shoot_proof.flatten(image).convert("RGB").resize((48, 48)), dtype=np.uint8)
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return grey, rgb, rgb.mean(axis=(0, 1)), image.width / image.height


class AlbumIndex:
    def __init__(self, job, project, items):
        self.project = project
        self.photos = []
        images = [item for item in items if item["kind"] == "image"]
        for i, item in enumerate(images):
            job.progress("Checking existing photos", i, len(images))
            path = project_media.original_path(project, item)
            try:
                with project_edits.load_image(project_media.photo_preview_source(path)) as image:
                    sample = signature(image)
                    if sample[0].std() >= 6:
                        self.photos.append((item, sample))
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                raise HTTPException(409, "Could not compare an existing photo. Check project files and resume.") from None

    def match(self, frame):
        """Return (definite repeat, closest plausible reference) for a new frame."""
        if not self.photos:
            return False, None
        with Image.open(frame.picture("before")) as preview:
            gray, rgb, color, aspect = signature(preview)
        # Don't infer a match from flat fields or a shared palette. Allow small
        # camera shifts in a burst, and check local changes as well as correlation.
        center = gray[3:-3, 3:-3]
        if center.std() < 6:
            return False, None
        best, reference = .65, None
        for item, (old, original, mean, ratio) in self.photos:
            if abs(aspect / ratio - 1) > .1 or np.max(np.abs(color - mean)) > 45:
                continue
            scores = cv2.matchTemplate(old, center, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score >= .96 and np.max(np.abs(color - mean)) <= 16:
                # Measure the full overlap, including changes at the edges.
                dx, dy = x - 3, y - 3
                left, top = max(0, -dx), max(0, -dy)
                w, h = len(gray) - abs(dx), len(gray) - abs(dy)
                aligned = original[top+dy:top+dy+h, left+dx:left+dx+w]
                delta = aligned.astype(np.float32) - rgb[top:top+h, left:left+w]
                # Preserve ambiguous cases (e.g. a new gesture against a static
                # background) for side-by-side visual judgment.
                changes = cv2.blur(np.abs(delta - delta.mean(axis=(0, 1))), (7, 7))
                if changes.max() <= 20:
                    return True, None
            if score > best:
                best, reference = score, item
        return False, reference

    def reference(self, item, cache):
        # Only an edited, metadata-free preview may leave the project. Never
        # reveal pixels outside the saved crop or cover up a saved overlay.
        target = cache / f"existing-{item['id']}.jpg"
        if not target.exists():
            path = project_media.original_path(self.project, item)
            with project_edits.render(path, item["adjustments"], preview=True, overlay=item.get("overlay")) as image:
                image.thumbnail((640, 640))
                shoot_proof.flatten(image).convert("RGB").save(target, quality=93)
        return target
