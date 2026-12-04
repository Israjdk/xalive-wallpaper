import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402
import xalive_workshop as workshop  # noqa: E402


def workshop_page(logged_in=True):
    results = {
        "total_count": 1,
        "total_pages": 2,
        "results": [
            {
                "publishedfileid": "12345",
                "title": "Steam wallpaper",
                "preview_url": "https://images.steamusercontent.com/ugc/preview/",
                "short_description": "A test wallpaper",
                "subscriptions": 42,
                "file_size": 1024,
                "favorited": 9,
                "views": 120,
                "tags": [{"tag": "Video"}, {"tag": "Wallpaper"}],
            },
            {
                "publishedfileid": "bad-id",
                "title": "Invalid item",
                "preview_url": "https://images.steamusercontent.com/ugc/invalid/",
            },
            {
                "publishedfileid": "98765",
                "title": "External image",
                "preview_url": "https://example.com/image.jpg",
            },
            {
                "publishedfileid": "54321",
                "title": "Scene wallpaper",
                "preview_url": "https://images.steamusercontent.com/ugc/scene/",
                "tags": [{"tag": "Scene"}],
            },
        ],
    }
    query_data = {
        "queries": [
            {
                "queryKey": ["workshop_browse", {"appid": 431960}],
                "state": {"data": results},
            }
        ]
    }
    payload = {
        "UserConfig": {"logged_in": logged_in},
        "renderContext": {"queryData": json.dumps(query_data)},
    }
    return (
        '<script type="application/json" id="valve-ssr-data">'
        + json.dumps(payload)
        + "</script>"
    )


def workshop_details_response():
    return json.dumps(
        {
            "response": {
                "publishedfiledetails": [
                    {
                        "publishedfileid": "12345",
                        "result": 1,
                        "consumer_app_id": 431960,
                        "preview_url": "https://images.steamusercontent.com/ugc/preview.gif",
                        "subscriptions": 50,
                        "file_size": 2048,
                        "favorited": 12,
                        "views": 300,
                    },
                    {
                        "publishedfileid": "99999",
                        "result": 1,
                        "consumer_app_id": 999,
                        "preview_url": "https://images.steamusercontent.com/ugc/other.gif",
                    },
                ]
            }
        }
    ).encode()


class MockResponse:
    def __init__(self, body, url, headers=None):
        self.body = body
        self.url = url
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self):
        return self.url

    def read(self, _limit=-1):
        return self.body


class MockCookie:
    def __init__(self, domain, name, value):
        self.domain = domain
        self.name = name
        self.value = value

    def get_domain(self):
        return self.domain

    def get_name(self):
        return self.name

    def get_value(self):
        return self.value


class WallpaperEngineWorkshopTests(unittest.TestCase):
    def test_detects_wallpaper_engine_from_steam_app_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            library = Path(temporary)
            steamapps = library / "steamapps"
            steamapps.mkdir()
            with patch.object(workshop, "steam_libraries", return_value=[library]):
                self.assertFalse(workshop.wallpaper_engine_installed())
                (steamapps / "appmanifest_431960.acf").write_text("", encoding="utf-8")
                self.assertTrue(workshop.wallpaper_engine_installed())

    def test_lists_only_valid_video_projects_inside_workshop_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            content = Path(temporary) / "steamapps/workshop/content/431960"
            item = content / "123"
            item.mkdir(parents=True)
            (item / "loop.mp4").write_bytes(b"video")
            (item / "project.json").write_text(
                json.dumps({"type": "video", "file": "loop.mp4", "title": "Loop"}),
                encoding="utf-8",
            )
            invalid = content / "456"
            invalid.mkdir()
            (invalid / "project.json").write_text(
                json.dumps({"type": "video", "file": "../123/loop.mp4"}),
                encoding="utf-8",
            )
            with patch.object(workshop, "steam_libraries", return_value=[Path(temporary)]):
                self.assertEqual(workshop.workshop_videos(), [("Loop", item / "loop.mp4")])

    def test_poll_refreshes_subscribed_list_when_downloads_change(self):
        page = object()
        refreshed = []
        app = type(
            "App",
            (),
            {
                "main_stack": type("Stack", (), {"get_visible_child": lambda _self: page})(),
                "workshop_page": page,
                "refresh_wallpaper_engine_state": lambda _self: True,
                "workshop_files_signature": lambda _self, videos: tuple(videos),
                "workshop_signature": (),
                "reload_workshop": lambda _self, videos: refreshed.append(videos),
            },
        )()
        videos = [("New wallpaper", Path("/steam/workshop/123/video.mp4"))]
        with patch.object(workshop, "workshop_videos", return_value=videos):
            self.assertTrue(xalive.WallpaperApp.poll_workshop_downloads(app))
        self.assertEqual(refreshed, [videos])

    def test_native_gallery_parser_requires_login_and_filters_invalid_items(self):
        with self.assertRaises(workshop.WorkshopAuthenticationError):
            workshop.parse_workshop_browse_response(workshop_page(logged_in=False))

        with self.assertRaises(workshop.WorkshopAuthenticationError):
            workshop.steam_cookie_header({"sessionid": "session"})

        result = workshop.parse_workshop_browse_response(workshop_page())
        self.assertEqual(result["pages"], 2)
        self.assertEqual(
            result["items"],
            [
                {
                    "id": "12345",
                    "title": "Steam wallpaper",
                    "preview": "https://images.steamusercontent.com/ugc/preview/",
                    "description": "A test wallpaper",
                    "subscriptions": 42,
                    "tags": ["Video", "Wallpaper"],
                    "file_size": 1024,
                    "favorited": 9,
                    "views": 120,
                }
            ],
        )

    def test_persistent_session_restores_only_valid_steam_cookies(self):
        cookies = [
            MockCookie(".steamcommunity.com", "steamLoginSecure", "auth"),
            MockCookie("steamcommunity.com", "sessionid", "session"),
            MockCookie(".example.com", "steamLoginSecure", "wrong"),
        ]
        self.assertEqual(
            workshop.steam_cookies_from_website_data(cookies),
            {"steamLoginSecure": "auth", "sessionid": "session"},
        )
        with self.assertRaises(workshop.WorkshopAuthenticationError):
            workshop.steam_cookies_from_website_data(
                [MockCookie("steamcommunity.com", "sessionid", "session")]
            )
        self.assertEqual(
            workshop.steam_cookies_from_website_data(
                [MockCookie("steamcommunity.com", "steamLoginSecure", "auth")]
            ),
            {"steamLoginSecure": "auth"},
        )

    def test_search_uses_steam_session_and_native_gallery_filters(self):
        browse_response = MockResponse(
            workshop_page().encode(),
            "https://steamcommunity.com/workshop/browse/",
            {"Set-Cookie": "sessionid=new-session; Path=/; Secure; HttpOnly"},
        )
        details_response = MockResponse(
            workshop_details_response(),
            "https://api.steampowered.com/ISteamRemoteStorage/"
            "GetPublishedFileDetails/v1/",
        )
        opener = MagicMock()
        opener.open.side_effect = [browse_response, details_response]
        with patch.object(
            workshop.urllib.request, "build_opener", return_value=opener
        ):
            result = workshop.search_workshop(
                "blue sky",
                sort="recent",
                page=2,
                cookies={"steamLoginSecure": "auth"},
            )

        request = opener.open.call_args_list[0].args[0]
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["appid"], [workshop.WALLPAPER_ENGINE_ID])
        self.assertEqual(query["browsesort"], ["mostrecent"])
        self.assertEqual(query["p"], ["2"])
        self.assertEqual(query["searchtext"], ["blue sky"])
        self.assertEqual(query["requiredtags[]"], ["Video"])
        self.assertEqual(request.get_header("Cookie"), "steamLoginSecure=auth")
        self.assertEqual(result["sessionid"], "new-session")
        self.assertEqual(
            result["items"][0]["preview"],
            "https://images.steamusercontent.com/ugc/preview.gif",
        )
        self.assertEqual(result["items"][0]["subscriptions"], 50)

        details_request = opener.open.call_args_list[1].args[0]
        details_form = parse_qs(details_request.data.decode())
        self.assertEqual(details_form["itemcount"], ["1"])
        self.assertEqual(details_form["publishedfileids[0]"], ["12345"])
        self.assertIsNone(details_request.get_header("Cookie"))
        self.assertEqual(
            urlsplit(details_request.full_url).hostname, "api.steampowered.com"
        )

    def test_public_details_reject_invalid_ids_and_unrelated_items(self):
        with self.assertRaises(ValueError):
            workshop.fetch_workshop_item_details(["12345", "not-an-id"])

        response = MockResponse(
            workshop_details_response(),
            "https://api.steampowered.com/ISteamRemoteStorage/"
            "GetPublishedFileDetails/v1/",
        )
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(
            workshop.urllib.request, "build_opener", return_value=opener
        ):
            details = workshop.fetch_workshop_item_details(["12345"])
        self.assertEqual(list(details), ["12345"])
        self.assertEqual(
            details["12345"]["preview"],
            "https://images.steamusercontent.com/ugc/preview.gif",
        )

    def test_subscribe_posts_only_to_steam_with_authenticated_cookies(self):
        response = MockResponse(b'{"success":1}', "https://steamcommunity.com/sharedfiles/subscribe")
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(
            workshop.urllib.request, "build_opener", return_value=opener
        ):
            workshop.subscribe_workshop_item(
                "12345",
                {"steamLoginSecure": "auth", "sessionid": "session"},
            )

        request = opener.open.call_args.args[0]
        form = parse_qs(request.data.decode())
        self.assertEqual(form["id"], ["12345"])
        self.assertEqual(form["appid"], [workshop.WALLPAPER_ENGINE_ID])
        self.assertEqual(form["sessionid"], ["session"])
        self.assertEqual(urlsplit(request.full_url).hostname, "steamcommunity.com")

    def test_empty_subscription_response_is_not_reported_as_success(self):
        response = MockResponse(b"", "https://steamcommunity.com/sharedfiles/subscribe")
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(
            workshop.urllib.request, "build_opener", return_value=opener
        ):
            with self.assertRaises(RuntimeError):
                workshop.subscribe_workshop_item(
                    "12345",
                    {"steamLoginSecure": "auth", "sessionid": "session"},
                )

    def test_launching_wallpaper_engine_uses_the_steam_run_uri(self):
        with patch.object(workshop, "steam_command", return_value=["steam"]):
            with patch.object(workshop.subprocess, "Popen") as popen:
                self.assertTrue(
                    workshop.launch_wallpaper_engine_for_workshop_sync()
                )
        self.assertEqual(
            popen.call_args.args[0],
            ["steam", f"steam://run/{workshop.WALLPAPER_ENGINE_ID}"],
        )

    def test_authenticated_workshop_redirects_cannot_send_cookies_offsite(self):
        handler = workshop.SteamRedirectHandler(
            lambda host: host == "steamcommunity.com"
        )
        request = workshop.urllib.request.Request(
            "https://steamcommunity.com/workshop/browse/",
            headers={"Cookie": "steamLoginSecure=secret"},
        )
        with self.assertRaises(workshop.urllib.error.HTTPError) as raised:
            handler.redirect_request(
                request, None, 302, "Found", {}, "https://example.com/collect"
            )
        raised.exception.close()


if __name__ == "__main__":
    unittest.main()
