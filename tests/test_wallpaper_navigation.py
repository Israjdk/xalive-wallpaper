import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from xalive import WallpaperApp  # noqa: E402


class SearchEntry:
    def __init__(self, text):
        self.text = text

    def get_text(self):
        return self.text


class VideoCard:
    def __init__(self, path):
        self.video_path = Path(path)


class FlowChild:
    def __init__(self, card, index):
        self.card = card
        self.index = index
        self.visible = True

    def get_child(self):
        return self.card

    def get_index(self):
        return self.index

    def get_child_visible(self):
        return self.visible


class Flow:
    def __init__(self, paths):
        self.children = [
            FlowChild(VideoCard(path), index) for index, path in enumerate(paths)
        ]
        self.selected = []

    def get_children(self):
        return self.children

    def get_selected_children(self):
        return self.selected

    def select_child(self, child):
        self.selected = [child]


class WallpaperNavigationTests(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(["/wallpapers/one.mp4", "/wallpapers/two.mp4"])
        self.app = type(
            "App",
            (),
            {
                "active_flow": self.flow,
                "video": self.flow.children[0].get_child().video_path,
                "update_selected_video": lambda _self: None,
                "apply_wallpaper": lambda _self: setattr(
                    _self, "apply_count", _self.apply_count + 1
                ),
                "apply_count": 0,
            },
        )()
        self.flow.select_child(self.flow.children[0])

    def test_next_and_previous_wrap_the_active_collection(self):
        WallpaperApp.navigate_wallpapers(self.app, None, 1)
        self.assertEqual(self.app.video.name, "two.mp4")
        WallpaperApp.navigate_wallpapers(self.app, None, 1)
        self.assertEqual(self.app.video.name, "one.mp4")
        WallpaperApp.navigate_wallpapers(self.app, None, -1)
        self.assertEqual(self.app.video.name, "two.mp4")
        self.assertEqual(self.app.apply_count, 3)

    def test_library_search_matches_filename_case_insensitively(self):
        app = type(
            "App",
            (),
            {"library_search": SearchEntry("TRAIN")},
        )()
        child = FlowChild(VideoCard("/wallpapers/night-train.mp4"), 0)
        other = FlowChild(VideoCard("/wallpapers/forest.mp4"), 1)
        self.assertTrue(WallpaperApp.filter_library_child(app, child))
        self.assertFalse(WallpaperApp.filter_library_child(app, other))

    def test_navigation_skips_filtered_items(self):
        self.flow.children[1].visible = False
        WallpaperApp.navigate_wallpapers(self.app, None, 1)
        self.assertEqual(self.app.video.name, "one.mp4")
        self.assertEqual(self.app.apply_count, 1)


if __name__ == "__main__":
    unittest.main()
