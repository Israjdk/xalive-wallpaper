import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class PreviewCacheTests(unittest.TestCase):
    def test_preview_data_is_cached_and_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache_dir = Path(temporary) / "previews"
            calls = []

            def load():
                calls.append(True)
                return b"preview"

            self.assertEqual(
                xalive.cached_preview_data(
                    "https://example.test/preview.jpg", load, cache_dir=cache_dir
                ),
                b"preview",
            )
            self.assertEqual(
                xalive.cached_preview_data(
                    "https://example.test/preview.jpg", load, cache_dir=cache_dir
                ),
                b"preview",
            )

            self.assertEqual(len(calls), 1)
            self.assertEqual(xalive.preview_cache_size(cache_dir), len(b"preview"))

    def test_disabled_cache_neither_reads_nor_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache_dir = Path(temporary) / "previews"
            calls = []

            def load():
                calls.append(True)
                return b"fresh"

            for _ in range(2):
                self.assertEqual(
                    xalive.cached_preview_data(
                        "https://example.test/preview.jpg",
                        load,
                        enabled=False,
                        cache_dir=cache_dir,
                    ),
                    b"fresh",
                )

            self.assertEqual(len(calls), 2)
            self.assertFalse(cache_dir.exists())

    def test_oversized_preview_is_rejected_without_caching(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache_dir = Path(temporary) / "previews"
            with self.assertRaises(ValueError):
                xalive.cached_preview_data(
                    "https://example.test/large.jpg",
                    lambda: b"x" * (xalive.PREVIEW_DATA_LIMIT + 1),
                    cache_dir=cache_dir,
                )
            self.assertFalse(cache_dir.exists())

    def test_clear_preview_cache_removes_only_the_preview_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache_dir = Path(temporary) / "previews"
            thumbnail_dir = Path(temporary) / "thumbs"
            unrelated = Path(temporary) / "keep.txt"
            cache_dir.mkdir()
            thumbnail_dir.mkdir()
            (cache_dir / "preview.bin").write_bytes(b"preview")
            (thumbnail_dir / "generated.jpg").write_bytes(b"thumb")
            unrelated.write_text("keep", encoding="utf-8")

            xalive.clear_preview_cache(cache_dir, extra_dirs=(thumbnail_dir,))

            self.assertFalse(cache_dir.exists())
            self.assertFalse(thumbnail_dir.exists())
            self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")

    def test_preview_cache_preference_persists(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict("os.environ", {"XDG_CONFIG_HOME": temporary}):
                preferences = xalive.WallpaperPreferences()
                self.assertTrue(preferences.data["preview_cache"])
                preferences.data["preview_cache"] = False
                preferences.save()

                reloaded = xalive.WallpaperPreferences()

            self.assertFalse(reloaded.data["preview_cache"])

    def test_cache_limit_evicts_old_preview_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache_dir = Path(temporary) / "previews"
            with patch.object(xalive, "PREVIEW_CACHE_LIMIT", 5):
                xalive.cached_preview_data(
                    "https://example.test/first.jpg",
                    lambda: b"first",
                    cache_dir=cache_dir,
                )
                xalive.cached_preview_data(
                    "https://example.test/second.jpg",
                    lambda: b"other",
                    cache_dir=cache_dir,
                )

            self.assertLessEqual(xalive.preview_cache_size(cache_dir), 5)


if __name__ == "__main__":
    unittest.main()
