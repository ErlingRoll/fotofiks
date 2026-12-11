import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from starlette.exceptions import HTTPException

from backend import project_edits


class ProjectEditorTests(unittest.TestCase):
    def test_legacy_image_adjustments_remain_accepted(self):
        adjustments = {"brightness": 0, "contrast": 0, "saturation": 0, "rotation": 0,
                       "flip": False, "crop": "original"}
        updated = project_edits.read_adjustments({"adjustments": adjustments})
        self.assertEqual(updated, adjustments | {"warmth": 0, "preset": "custom"})

    def test_invalid_warmth_and_presets_are_rejected(self):
        for changes in ({"warmth": True}, {"warmth": 101}, {"preset": "unknown"}, {"preset": []}):
            with self.subTest(changes=changes), self.assertRaises(HTTPException) as error:
                project_edits.read_adjustments({"adjustments": project_edits.DEFAULT_ADJUSTMENTS | changes})
            self.assertEqual(error.exception.status_code, 400)

    def test_warmth_changes_rgb_and_preserves_alpha(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "rose.png"
            Image.new("RGBA", (14, 8), (90, 110, 100, 170)).save(source)
            settings = project_edits.DEFAULT_ADJUSTMENTS | {"warmth": 100, "rotation": 90, "crop": "square"}
            with project_edits.render(source, settings) as edited:
                self.assertEqual(edited.size, (8, 8))
                self.assertEqual(edited.getpixel((4, 4)), (124, 110, 56, 170))


if __name__ == "__main__":
    unittest.main()
