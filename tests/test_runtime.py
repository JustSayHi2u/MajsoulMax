import json
import base64
import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import liqi_new
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from plugin import mod, update
from proto import basic_pb2, liqi_pb2
from protobuf_compat import message_to_dict
from ruamel.yaml import YAML
from scripts.cert_spki import certificate_spki_hash


ROOT = Path(__file__).resolve().parents[1]


class FlowMessage:
    def __init__(self, content: bytes, from_client: bool):
        self.content = content
        self.from_client = from_client


def rpc_frame(kind: liqi_new.MsgType, message_id: int, method: str, payload) -> bytes:
    envelope = basic_pb2.BaseMessage(
        method_name=method,
        data=payload.SerializeToString(),
    )
    return bytes([kind.value]) + message_id.to_bytes(2, "little") + envelope.SerializeToString()


class RuntimeTests(unittest.TestCase):
    def test_windows_launcher_uses_scoped_pac_and_spki_without_root_import(self):
        launcher = (ROOT / "scripts" / "run_windows_web.ps1").read_text(encoding="utf-8")
        mac_launcher = (ROOT / "scripts" / "run_macos_web.sh").read_text(encoding="utf-8")
        powershell_scripts = list((ROOT / "scripts").glob("*windows*.ps1"))
        windows_scripts = "\n".join(
            path.read_text(encoding="utf-8")
            for path in powershell_scripts
        )
        self.assertTrue(powershell_scripts)
        for path in powershell_scripts:
            with self.subTest(path=path.name):
                self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertIn("--proxy-pac-url=", launcher)
        self.assertIn("--ignore-certificate-errors-spki-list=", launcher)
        self.assertIn("MAJSOULMAX_STARTUP_TIMEOUT", launcher)
        self.assertIn("2100", launcher)
        self.assertIn("MAJSOULMAX_STARTUP_TIMEOUT", mac_launcher)
        self.assertIn("2100", mac_launcher)
        self.assertNotIn('"--ignore-certificate-errors",', launcher)
        self.assertNotIn("Import-Certificate", windows_scripts)
        self.assertNotIn("ProxySettingsPerUser", windows_scripts)

    def test_certificate_spki_hash_accepts_pem_and_der(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test.local")])
        now = datetime.now(timezone.utc)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        expected = base64.b64encode(
            hashlib.sha256(
                key.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            ).digest()
        ).decode("ascii")
        self.assertEqual(
            certificate_spki_hash(certificate.public_bytes(serialization.Encoding.PEM)),
            expected,
        )
        self.assertEqual(
            certificate_spki_hash(certificate.public_bytes(serialization.Encoding.DER)),
            expected,
        )

    def test_pac_keeps_static_assets_direct_unless_replace_is_enabled(self):
        pac = (ROOT / "config" / "majsoul-proxy.pac").read_text(encoding="utf-8")
        self.assertIn('"route-*.maj-soul.com"', pac)
        self.assertIn('var proxyAssets = "__PROXY_ASSETS__" === "true";', pac)
        self.assertIn("if (proxyAssets)", pac)
        self.assertIn('return "DIRECT";', pac)

    def test_current_descriptor_exposes_mod_message_types(self):
        for name in ("ResLogin", "ResFetchInfo", "ResAuthGame", "ActionNewRound"):
            with self.subTest(name=name):
                self.assertTrue(hasattr(liqi_pb2, name))

    def test_request_response_pair_round_trip(self):
        parser = liqi_new.LiqiProto()
        request = liqi_pb2.ReqLoginBeat(contract="test-contract")
        parsed_request = parser.parse(
            FlowMessage(
                rpc_frame(
                    liqi_new.MsgType.Req,
                    42,
                    ".lq.Lobby.loginBeat",
                    request,
                ),
                from_client=True,
            )
        )
        self.assertEqual(parsed_request["data"]["contract"], "test-contract")

        response = liqi_pb2.ResCommon()
        parsed_response = parser.parse(
            FlowMessage(
                rpc_frame(liqi_new.MsgType.Res, 42, "", response),
                from_client=False,
            )
        )
        self.assertEqual(parsed_response["method"], ".lq.Lobby.loginBeat")
        self.assertNotIn(42, parser.res_type)

    def test_json_compat_prints_scalar_defaults(self):
        self.assertEqual(message_to_dict(liqi_pb2.ReqLoginBeat()), {"contract": ""})

    def test_rpc_json_matches_descriptor(self):
        descriptor_map = update._rpc_map_from_descriptor(
            (ROOT / "proto" / "liqi.desc").read_bytes()
        )
        installed_map = json.loads((ROOT / "proto" / "liqi.json").read_text(encoding="utf-8"))
        self.assertEqual(installed_map, descriptor_map)
        self.assertGreaterEqual(len(installed_map), 400)

    def test_live_freshness_comparison_fails_closed_on_new_bundle(self):
        installed = {"product_version": "4.0.45", "bundle_hash": "known"}
        update._assert_matching_client(
            installed,
            {"product_version": "4.0.45", "bundle_hash": "known"},
        )
        with self.assertRaises(update.StaleDataError):
            update._assert_matching_client(
                installed,
                {"product_version": "4.0.46", "bundle_hash": "new"},
            )

    def test_stale_bundle_waits_for_matching_release_before_installing(self):
        stale_release = mock.Mock()
        stale_release.json.return_value = {"tag_name": "stale", "assets": []}
        fresh_release = mock.Mock()
        fresh_release.json.return_value = {"tag_name": "fresh", "assets": []}
        stale_metadata = {
            "product_version": "4.0.46",
            "bundle_hash": "old",
        }
        fresh_metadata = {
            "product_version": "4.0.46",
            "bundle_hash": "new",
        }
        live = {"product_version": "4.0.46", "bundle_hash": "new"}

        with (
            mock.patch.object(update, "_trigger_data_update", return_value=True) as trigger,
            mock.patch.object(
                update,
                "_latest_release",
                side_effect=[stale_release, fresh_release],
            ),
            mock.patch.object(
                update,
                "_release_metadata",
                side_effect=[stale_metadata, fresh_metadata],
            ),
            mock.patch.object(update, "_live_client_metadata", return_value=live),
            mock.patch.object(update, "_download_assets", return_value={}) as download,
            mock.patch.object(update, "_install_assets") as install,
            mock.patch.object(update.time, "monotonic", side_effect=[0, 1]),
            mock.patch.object(update.time, "sleep") as sleep,
        ):
            version = update.wait_for_fresh_release(
                "stale",
                wait_seconds=60,
                poll_seconds=5,
            )

        self.assertEqual(version, "fresh")
        trigger.assert_called_once_with("JustSayHi2u/MajsoulData", "")
        sleep.assert_called_once_with(5.0)
        download.assert_called_once_with(fresh_release.json.return_value, "")
        install.assert_called_once_with({})

    def test_stale_bundle_wait_times_out_without_bypassing_freshness(self):
        release = mock.Mock()
        release.json.return_value = {"tag_name": "stale", "assets": []}
        stale_metadata = {
            "product_version": "4.0.46",
            "bundle_hash": "old",
        }
        live = {"product_version": "4.0.46", "bundle_hash": "new"}

        with (
            mock.patch.object(update, "_trigger_data_update", return_value=False),
            mock.patch.object(update, "_latest_release", return_value=release),
            mock.patch.object(update, "_release_metadata", return_value=stale_metadata),
            mock.patch.object(update, "_live_client_metadata", return_value=live),
            mock.patch.object(update.time, "monotonic", side_effect=[0, 61]),
            mock.patch.object(update.time, "sleep") as sleep,
        ):
            with self.assertRaisesRegex(update.StaleDataError, "等待 MajsoulData"):
                update.wait_for_fresh_release(
                    "stale",
                    wait_seconds=60,
                    poll_seconds=5,
                )

        sleep.assert_not_called()

    def test_release_metadata_accepts_bundle_addressed_and_legacy_tags(self):
        metadata = {
            "client_url": "https://game.maj-soul.com/1/",
            "issuer": "chs_t",
            "product_version": "4.0.46",
            "bundle_profile": "ASTC",
            "bundle_hash": "a" * 40,
        }
        with mock.patch.object(update, "_get_json", return_value=metadata):
            self.assertEqual(
                update._release_metadata("0.16.267-4.0.46", ""),
                metadata,
            )
            self.assertEqual(
                update._release_metadata(f"0.16.267-4.0.46-{'a' * 40}", ""),
                metadata,
            )
            with self.assertRaises(ValueError):
                update._release_metadata(f"0.16.267-4.0.46-{'b' * 40}", "")

    def test_data_repository_can_switch_to_a_maintained_fork(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(update._data_repository(), "JustSayHi2u/MajsoulData")
        with mock.patch.dict(
            "os.environ",
            {"MAJSOULMAX_DATA_REPOSITORY": "raybourne/MajsoulData"},
        ):
            self.assertEqual(update._data_repository(), "raybourne/MajsoulData")
        with mock.patch.dict(
            "os.environ",
            {"MAJSOULMAX_DATA_REPOSITORY": "https://invalid.example/repo"},
        ):
            with self.assertRaises(ValueError):
                update._data_repository()

    def test_title_catalog_keeps_only_icons_available_in_current_locale(self):
        titles = [
            {"id": 600001, "icon": "deco/title/shared/pic/shared.png"},
            {"id": 600002, "icon": "deco/title/jp_only/pic/jp_only.png"},
        ]
        localized_images = {
            "items": [
                {
                    "filepath": "deco\\title\\shared\\pic\\shared.png",
                    "fileType": 1,
                }
            ]
        }
        self.assertEqual(
            update._title_ids_with_local_assets(titles, localized_images),
            [600001],
        )

    def test_item_catalog_keeps_only_decorations_with_current_locale_icons(self):
        items = [
            {"id": 305007, "category": 5, "icon": "deco/effect/ron.jpg"},
            {"id": 305214, "category": 5, "icon": None},
            {"id": 30580025, "category": 5, "icon": "deco/kr/table.jpg"},
            {"id": 999999, "category": 8, "icon": "deco/loading.jpg"},
        ]
        localized_images = {
            "items": [
                {"filepath": "deco\\effect\\ron.jpg", "fileType": 1},
                {"filepath": "deco/loading.jpg", "fileType": 1},
            ]
        }
        self.assertEqual(
            update._item_ids_with_local_assets(items, localized_images),
            [305007],
        )

    def test_item_catalog_excludes_explicit_and_time_expired_records(self):
        items = [
            {
                "id": 305011,
                "category": 5,
                "type": 3,
                "icon": "deco/hand/cat.jpg",
                "item_expire": None,
                "name": {"chs": "橘猫爪"},
            },
            {
                "id": 30990016,
                "category": 5,
                "type": 3,
                "icon": "deco/hand/legacy.jpg",
                "item_expire": None,
                "name": {"chs": "手-赤麟(已过期)"},
            },
            {
                "id": 305712,
                "category": 5,
                "type": 7,
                "icon": "deco/mjpai/rml.jpg",
                "item_expire": "2023-06-01 00:00:00",
                "name": {"chs": "牌背-RML联赛"},
            },
        ]
        localized_images = {
            "items": [
                {"filepath": "deco/hand/cat.jpg"},
                {"filepath": "deco/hand/legacy.jpg"},
                {"filepath": "deco/mjpai/rml.jpg"},
            ]
        }
        now = datetime(2026, 8, 21, tzinfo=timezone(timedelta(hours=8)))

        usable, excluded = update._usable_decoration_records(
            items,
            localized_images,
            now=now,
        )

        self.assertEqual([item["id"] for item in usable], [305011])
        self.assertEqual(excluded["expired_placeholder"], [30990016])
        self.assertEqual(excluded["expired_time"], [305712])

    def test_item_catalog_cache_expires_without_a_game_version_change(self):
        cached = {
            "schema": update.RESOURCE_CATALOG_SCHEMA,
            "version": "same-version",
            "item": [305007],
            "next_expiry": "2026-08-20T00:00:00+08:00",
        }
        generated = {
            "schema": update.RESOURCE_CATALOG_SCHEMA,
            "version": "same-version",
            "issuer": "chs_t",
            "item": [305008],
            "item_type": {"305008": 1},
            "excluded": {},
            "generated_at": "2026-08-21T00:00:00+08:00",
            "next_expiry": None,
            "source_count": 1,
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            catalog_file = root / "item_catalog.json"
            max_data_file = root / "max_data.yaml"
            catalog_file.write_text(json.dumps(cached), encoding="utf-8")
            max_data_file.write_text("item:\n- 305008\n", encoding="utf-8")
            with (
                mock.patch.object(update, "ITEM_CATALOG_FILE", catalog_file),
                mock.patch.dict(
                    update.LIQI_FILES,
                    {"max_data.yaml": max_data_file},
                ),
                mock.patch.object(
                    update,
                    "_download_item_catalog",
                    return_value=generated,
                ),
            ):
                catalog = update.ensure_item_catalog("same-version")

        self.assertEqual(catalog["item"], [305008])

    def test_item_catalog_deduplicates_only_portrait_frame_visuals(self):
        items = [
            {
                "id": 305510,
                "category": 5,
                "type": 5,
                "icon": "deco/head/frame.jpg",
                "item_expire": "2021-07-01 05:00:00",
            },
            {
                "id": 30550046,
                "category": 5,
                "type": 5,
                "icon": "deco/head/frame.jpg",
                "item_expire": "2028-01-01 05:00:00",
            },
            {
                "id": 305500,
                "category": 5,
                "type": 5,
                "icon": "deco/head/sprout.jpg",
                "item_expire": None,
            },
            {
                "id": 305555,
                "category": 5,
                "type": 5,
                "icon": "deco/head/sprout.jpg",
                "item_expire": "2020-05-24 05:00:00",
            },
            {
                "id": 305025,
                "category": 5,
                "type": 4,
                "icon": "deco/music/shared.jpg",
                "item_expire": None,
            },
            {
                "id": 305026,
                "category": 5,
                "type": 4,
                "icon": "deco/music/shared.jpg",
                "item_expire": None,
            },
        ]
        self.assertEqual(
            [item["id"] for item in update._deduplicate_head_frames(items)],
            [30550046, 305500, 305025, 305026],
        )

    def test_runtime_item_catalog_excludes_expired_and_cross_locale_items(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")

        self.assertIn(305007, plugin.max_data["item"])
        self.assertIn(305010, plugin.max_data["item"])
        self.assertNotIn(305214, plugin.max_data["item"])
        self.assertNotIn(305314, plugin.max_data["item"])
        self.assertNotIn(309991, plugin.max_data["item"])
        self.assertNotIn(30580025, plugin.max_data["item"])
        self.assertNotIn(305712, plugin.max_data["item"])
        self.assertNotIn(305813, plugin.max_data["item"])

        plugin.settings["config"]["views"] = {
            0: [
                {"slot": 1, "item_id": 305007, "type": 0, "item_id_list": []},
                {"slot": 2, "item_id": 305214, "type": 0, "item_id_list": []},
                {
                    "slot": 3,
                    "item_id": 0,
                    "type": 1,
                    "item_id_list": [305010, 305314],
                },
            ]
        }
        plugin._sanitize_local_views(set(plugin.max_data["item"]))
        self.assertEqual(
            plugin.settings["config"]["views"][0],
            [
                {"slot": 1, "item_id": 305007, "type": 0, "item_id_list": []},
                {"slot": 3, "item_id": 0, "type": 1, "item_id_list": [305010]},
            ],
        )

    def test_runtime_title_catalog_excludes_known_cross_locale_titles(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")

        self.assertNotIn(600136, plugin.max_data["title"])
        self.assertNotIn(600138, plugin.max_data["title"])
        self.assertIn(600137, plugin.max_data["title"])
        self.assertIn(600139, plugin.max_data["title"])

        parser = liqi_new.LiqiProto()
        plugin.settings["config"]["title"] = 600137
        request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                64,
                ".lq.Lobby.useTitle",
                liqi_pb2.ReqUseTitle(title=600136),
            ),
            from_client=True,
        )
        _, drop, _, inject, _ = plugin.main(request, parser)
        self.assertTrue(drop)
        self.assertTrue(inject)
        self.assertEqual(plugin.settings["config"]["title"], 600137)

    def test_preview_mode_forces_low_risk_settings(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")

        config = plugin.settings["config"]
        self.assertTrue(config["preview_only"])
        self.assertFalse(config["emoji"])
        self.assertEqual(config["nickname"], "")
        self.assertEqual(config["verified"], 0)
        self.assertFalse(config["bianjietishi"])
        self.assertFalse(config["show_server"])
        self.assertFalse(config["anti_replace_nickname"])
        self.assertFalse(config["safe_mode"])
        self.assertEqual(config["random_character"], {"enabled": False, "pool": []})
        allowed_local_display = {
            "nickname": "本地测试名",
            "rank_4p": {"id": 10403, "score": 2333},
            "rank_3p": {"id": 20402, "score": 1666},
        }
        config["local_display"] = allowed_local_display
        config["preview_only"] = False
        plugin.ApplyPreviewSafety()
        self.assertTrue(config["preview_only"])
        self.assertEqual(config["local_display"], allowed_local_display)

    def test_preview_actions_are_answered_locally_without_server_forward(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        parser = liqi_new.LiqiProto()
        methods = sorted(plugin.LOCAL_ONLY_REQUESTS)

        for message_id, method in enumerate(methods, start=100):
            request_type = parser.rpc_map[method]["req"]
            request = liqi_pb2.message_class(request_type)()
            frame = FlowMessage(
                rpc_frame(liqi_new.MsgType.Req, message_id, method, request),
                from_client=True,
            )
            modify, drop, _, inject, injected = plugin.main(frame, parser)

            with self.subTest(method=method):
                self.assertFalse(modify)
                self.assertTrue(drop)
                self.assertTrue(inject)
                self.assertEqual(
                    plugin.protected_request_identity(frame),
                    (message_id, method),
                )
                self.assertIsInstance(injected, list)
                self.assertGreaterEqual(len(injected), 1)
                self.assertEqual(injected[0][0], liqi_new.MsgType.Res.value)
                self.assertEqual(
                    int.from_bytes(injected[0][1:3], "little"), message_id
                )
                response_envelope = basic_pb2.BaseMessage()
                response_envelope.ParseFromString(injected[0][3:])
                self.assertEqual(response_envelope.method_name, "")

        self.assertIn(".lq.Lobby.useCommonView", methods)
        self.assertIn(".lq.Lobby.changeAvatar", methods)
        self.assertIn(".lq.Lobby.setHiddenCharacter", methods)
        self.assertIn(".lq.Lobby.receiveEndingReward", methods)
        self.assertIn(".lq.Lobby.useBagItem", methods)
        self.assertIn(".lq.Lobby.mmoActivitySetCharacter", methods)
        self.assertIn(".lq.Lobby.majClubActivitySaveRoomData", methods)
        self.assertIn(".lq.Lobby.majClubActivityStartDay", methods)
        self.assertIn(".lq.Lobby.majClubActivityUpgradeCharacterPower", methods)
        self.assertIn(".lq.Lobby.majClubActivityUpgradeCharacterTag", methods)
        self.assertIn(".lq.Lobby.storyActivityUnlockEnding", methods)

    def test_current_protocol_has_no_unguarded_asset_writes(self):
        parser = liqi_new.LiqiProto()
        mod.mod.AssertOutboundGuards(parser.rpc_map)

        changed = dict(parser.rpc_map)
        changed[".lq.Lobby.futureUnsafeAppearanceWrite"] = {
            "req": ".lq.ReqChangeAvatar",
            "resp": ".lq.ResCommon",
        }
        with self.assertRaises(RuntimeError):
            mod.mod.AssertOutboundGuards(changed)

    def test_preview_blocks_only_extra_game_emoji(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.settings["config"]["local_display"] = {
            "nickname": "只在本机显示",
            "rank_4p": {"id": 10403, "score": 2333},
            "rank_3p": {"id": 20402, "score": 1666},
        }
        parser = liqi_new.LiqiProto()
        method = ".lq.FastTest.broadcastInGame"

        for message_id, emoji_id, should_drop in ((200, 9, False), (201, 10, True)):
            request = liqi_pb2.ReqBroadcastInGame(
                content=json.dumps({"emo": emoji_id}),
                except_self=False,
            )
            frame = FlowMessage(
                rpc_frame(liqi_new.MsgType.Req, message_id, method, request),
                from_client=True,
            )
            modify, drop, _, inject, _ = plugin.main(frame, parser)

            with self.subTest(emoji_id=emoji_id):
                self.assertFalse(modify)
                self.assertEqual(drop, should_drop)
                self.assertEqual(inject, should_drop)
                self.assertEqual(
                    plugin.protected_request_identity(frame) is not None,
                    should_drop,
                )

    def test_preview_leaves_normal_outbound_gameplay_packets_unchanged(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        parser = liqi_new.LiqiProto()
        methods = (
            ".lq.Lobby.loginBeat",
            ".lq.FastTest.authGame",
            ".lq.FastTest.inputOperation",
        )

        for message_id, method in enumerate(methods, start=300):
            request_type = parser.rpc_map[method]["req"]
            request = liqi_pb2.message_class(request_type)()
            frame_bytes = rpc_frame(
                liqi_new.MsgType.Req,
                message_id,
                method,
                request,
            )
            frame = FlowMessage(frame_bytes, from_client=True)
            modify, drop, modified, inject, _ = plugin.main(frame, parser)

            with self.subTest(method=method):
                self.assertFalse(modify)
                self.assertFalse(drop)
                self.assertFalse(inject)
                self.assertEqual(modified, b"")
                self.assertEqual(frame.content, frame_bytes)
                self.assertIsNone(plugin.protected_request_identity(frame))

    def test_login_keeps_real_rank_for_matchmaking_eligibility(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.settings["config"]["local_display"] = {
            "nickname": "本地大厅名",
            "rank_4p": {"id": 10502, "score": 3456},
            "rank_3p": {"id": 20303, "score": 987},
        }

        parser = liqi_new.LiqiProto()
        method = ".lq.Lobby.oauth2Login"
        request_type = parser.rpc_map[method]["req"]
        request_bytes = rpc_frame(
            liqi_new.MsgType.Req,
            77,
            method,
            liqi_pb2.message_class(request_type)(),
        )
        request = FlowMessage(request_bytes, from_client=True)
        modify, drop, _, inject, _ = plugin.main(request, parser)
        self.assertFalse(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        self.assertEqual(request.content, request_bytes)
        parser.parse(request)

        login = liqi_pb2.ResLogin(account_id=12345)
        login.account.account_id = 12345
        login.account.nickname = "服务器真实名"
        login.account.level.id = 10101
        login.account.level.score = 10
        login.account.level3.id = 20101
        login.account.level3.score = 10
        response = FlowMessage(
            rpc_frame(liqi_new.MsgType.Res, 77, "", login),
            from_client=False,
        )
        modify, _, modified_frame, _, _ = plugin.main(response, parser)
        self.assertTrue(modify)

        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified_frame[3:])
        account = liqi_pb2.ResLogin.FromString(envelope.data).account
        self.assertEqual(account.nickname, "本地大厅名")
        self.assertEqual((account.level.id, account.level.score), (10101, 10))
        self.assertEqual((account.level3.id, account.level3.score), (20101, 10))

    def test_preview_preserves_real_settlement_but_masks_character_affinity(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.safe["account_id"] = 12345
        plugin.safe["main_character_id"] = 200001
        real_character = liqi_pb2.Character(charid=200001, level=2, exp=120)
        plugin.safe["characters"] = [real_character]
        plugin.settings["config"]["character"] = 200099
        plugin.settings["config"]["characters"] = {200099: 409902}
        plugin.settings["config"]["title"] = 600166
        plugin.settings["config"]["views_index"] = 0
        plugin.settings["config"]["views"] = {
            0: [
                {
                    "slot": 5,
                    "item_id": 30550042,
                    "type": 0,
                    "item_id_list": [],
                }
            ]
        }
        plugin.settings["config"]["loading_image"] = [260203]
        plugin.settings["config"]["local_display"] = {
            "nickname": "本地测试名",
            "rank_4p": {"id": 10601, "score": 10000},
            "rank_3p": {"id": 20601, "score": 10000},
        }
        plugin.restore_lobby_account_info = True

        parser = liqi_new.LiqiProto()
        method = ".lq.Lobby.fetchAccountInfo"
        request_type = parser.rpc_map[method]["req"]
        request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                78,
                method,
                liqi_pb2.message_class(request_type)(),
            ),
            from_client=True,
        )
        request_result = plugin.main(request, parser)
        self.assertFalse(request_result[0])
        self.assertFalse(request_result[1])
        self.assertFalse(request_result[3])
        parser.parse(request)

        account_info = liqi_pb2.ResAccountInfo()
        account_info.account.account_id = 12345
        account_info.account.nickname = "服务器真实名"
        account_info.account.title = 600001
        account_info.account.level.id = 10402
        account_info.account.level.score = 2345
        account_info.account.level3.id = 20303
        account_info.account.level3.score = 987
        response_bytes = rpc_frame(
            liqi_new.MsgType.Res,
            78,
            "",
            account_info,
        )
        response = FlowMessage(response_bytes, from_client=False)
        modify, drop, modified, inject, _ = plugin.main(response, parser)
        self.assertTrue(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified[3:])
        displayed_account = liqi_pb2.ResAccountInfo.FromString(envelope.data).account
        self.assertEqual(displayed_account.avatar_id, 409902)
        self.assertEqual(displayed_account.avatar_frame, 30550042)
        self.assertEqual(displayed_account.nickname, "本地测试名")
        self.assertEqual(displayed_account.title, 600166)
        self.assertEqual(list(displayed_account.loading_image), [260203])
        self.assertEqual(
            (displayed_account.level.id, displayed_account.level.score),
            (10402, 2345),
        )
        self.assertEqual(
            (displayed_account.level3.id, displayed_account.level3.score),
            (20303, 987),
        )
        self.assertFalse(plugin.restore_lobby_account_info)

        profile_parser = liqi_new.LiqiProto()
        profile_request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                79,
                method,
                liqi_pb2.message_class(profile_parser.rpc_map[method]["req"])(),
            ),
            from_client=True,
        )
        plugin.main(profile_request, profile_parser)
        profile_parser.parse(profile_request)
        manual_profile_bytes = rpc_frame(
            liqi_new.MsgType.Res, 79, "", account_info
        )
        manual_profile = FlowMessage(manual_profile_bytes, from_client=False)
        profile_result = plugin.main(manual_profile, profile_parser)
        self.assertFalse(profile_result[0])
        self.assertFalse(profile_result[1])
        self.assertFalse(profile_result[3])
        self.assertEqual(manual_profile.content, manual_profile_bytes)

        finish_reward = liqi_pb2.NotifyGameFinishRewardV2(mode_id=12)
        finish_reward.level_change.origin.id = 10402
        finish_reward.level_change.origin.score = 2345
        finish_reward.level_change.final.id = 10402
        finish_reward.level_change.final.score = 2377
        finish_reward.level_change.type = 1
        finish_reward.match_chest.chest_id = 101
        finish_reward.match_chest.origin = 40
        finish_reward.match_chest.final = 55
        finish_reward.main_character.level = 3
        finish_reward.main_character.exp = 456
        finish_reward.main_character.add = 32
        finish_reward.character_gift.origin = 7
        finish_reward.character_gift.final = 8
        finish_reward.character_gift.add = 1
        badge = finish_reward.badges.add()
        badge.id = 9001
        badge.counter = 3
        preserved_fields = {
            field: getattr(finish_reward, field).SerializeToString()
            for field in ("level_change", "match_chest", "character_gift")
        }
        preserved_badges = [item.SerializeToString() for item in finish_reward.badges]
        finish_bytes = b"\x01" + basic_pb2.BaseMessage(
            method_name=".lq.NotifyGameFinishRewardV2",
            data=finish_reward.SerializeToString(),
        ).SerializeToString()
        finish = FlowMessage(finish_bytes, from_client=False)
        modify, drop, modified, inject, _ = plugin.main(finish, parser)
        self.assertTrue(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified[1:])
        displayed = liqi_pb2.NotifyGameFinishRewardV2.FromString(envelope.data)
        self.assertEqual(displayed.mode_id, 12)
        self.assertEqual(
            (
                displayed.main_character.level,
                displayed.main_character.exp,
                displayed.main_character.add,
            ),
            (5, 0, 0),
        )
        for field, serialized in preserved_fields.items():
            with self.subTest(field=field):
                self.assertEqual(getattr(displayed, field).SerializeToString(), serialized)
        self.assertEqual(
            [item.SerializeToString() for item in displayed.badges], preserved_badges
        )
        self.assertEqual((real_character.level, real_character.exp), (3, 456))
        self.assertNotIn(
            ".lq.NotifyGameFinishRewardV2", plugin.PREVIEW_SKIP_NOTIFICATIONS
        )
        self.assertNotIn(method, plugin.PREVIEW_SKIP_RESPONSES)

        empty_finish_bytes = b"\x01" + basic_pb2.BaseMessage(
            method_name=".lq.NotifyGameFinishRewardV2",
            data=liqi_pb2.NotifyGameFinishRewardV2().SerializeToString(),
        ).SerializeToString()
        empty_finish = FlowMessage(empty_finish_bytes, from_client=False)
        modify, drop, modified, inject, _ = plugin.main(empty_finish, parser)
        self.assertFalse(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        self.assertEqual(modified, b"")

    def test_post_game_account_update_preserves_rewards_and_local_character(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.settings["config"]["character"] = 200099
        plugin.settings["config"]["characters"] = {
            200001: 400102,
            200099: 409902,
        }
        server_character = liqi_pb2.Character(
            charid=200001,
            skin=400101,
            level=2,
            exp=120,
        )
        plugin.safe["characters"] = [server_character]

        notification = liqi_pb2.NotifyAccountUpdate()
        numerical = notification.update.numerical.add()
        numerical.id = 100001
        numerical.final = 5678
        changed_character = notification.update.character.characters.add()
        changed_character.charid = 200001
        changed_character.skin = 400101
        changed_character.level = 3
        changed_character.exp = 456
        notification.update.main_character.character_id = 200001
        notification.update.main_character.skin_id = 400101
        original_numerical = numerical.SerializeToString()

        frame = b"\x01" + basic_pb2.BaseMessage(
            method_name=".lq.NotifyAccountUpdate",
            data=notification.SerializeToString(),
        ).SerializeToString()
        modify, drop, modified, inject, _ = plugin.main(
            FlowMessage(frame, from_client=False),
            liqi_new.LiqiProto(),
        )

        self.assertTrue(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified[1:])
        displayed = liqi_pb2.NotifyAccountUpdate.FromString(envelope.data)
        self.assertEqual(
            displayed.update.numerical[0].SerializeToString(),
            original_numerical,
        )
        self.assertEqual(
            (
                displayed.update.main_character.character_id,
                displayed.update.main_character.skin_id,
            ),
            (200099, 409902),
        )
        displayed_character = displayed.update.character.characters[0]
        self.assertEqual(
            (
                displayed_character.charid,
                displayed_character.skin,
                displayed_character.level,
                displayed_character.exp,
            ),
            (200001, 400102, 5, 0),
        )
        self.assertTrue(displayed_character.is_upgraded)
        self.assertEqual(list(displayed_character.rewarded_level), [1, 2, 3, 4, 5])
        self.assertEqual(
            (server_character.skin, server_character.level, server_character.exp),
            (400101, 3, 456),
        )

    def test_preview_auth_game_changes_only_local_players_appearance(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.safe["account_id"] = 12345
        plugin.settings["config"]["character"] = 200001
        plugin.settings["config"]["characters"] = {200001: 400102}
        plugin.settings["config"]["title"] = 600166
        plugin.settings["config"]["views_index"] = 0
        plugin.settings["config"]["views"] = {
            0: [
                {
                    "slot": 6,
                    "item_id": 308998,
                    "type": 0,
                    "item_id_list": [],
                }
            ]
        }
        plugin.settings["config"]["local_display"] = {
            "nickname": "本地测试名",
            "rank_4p": {"id": 10403, "score": 2333},
            "rank_3p": {"id": 20402, "score": 1666},
        }

        parser = liqi_new.LiqiProto()
        method = ".lq.FastTest.authGame"
        request_type = parser.rpc_map[method]["req"]
        request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                88,
                method,
                liqi_pb2.message_class(request_type)(),
            ),
            from_client=True,
        )
        request_result = plugin.main(request, parser)
        self.assertFalse(request_result[0])
        self.assertFalse(request_result[1])
        self.assertFalse(request_result[3])
        parser.parse(request)

        auth_game = liqi_pb2.ResAuthGame()
        local_player = auth_game.players.add(account_id=12345, avatar_id=400101)
        local_player.nickname = "真实昵称"
        local_player.level.id = 10101
        local_player.level.score = 10
        local_player.level3.id = 20101
        local_player.level3.score = 10
        local_player.character.charid = 200001
        local_player.character.skin = 400101
        local_player.character.level = 1
        other_player = auth_game.players.add(account_id=54321, avatar_id=400201)
        other_player.nickname = "其他玩家"
        other_player.level.id = 10503
        other_player.level.score = 8888
        other_player.level3.id = 20503
        other_player.level3.score = 7777
        other_player.character.charid = 200002
        other_player.character.skin = 400201
        other_player.character.level = 2

        response = FlowMessage(
            rpc_frame(liqi_new.MsgType.Res, 88, "", auth_game),
            from_client=False,
        )
        modify, _, modified_frame, _, _ = plugin.main(response, parser)
        self.assertTrue(modify)

        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified_frame[3:])
        modified = liqi_pb2.ResAuthGame.FromString(envelope.data)
        local_player, other_player = modified.players

        self.assertEqual(local_player.character.charid, 200001)
        self.assertEqual(local_player.character.skin, 400102)
        self.assertEqual(local_player.avatar_id, 400102)
        self.assertEqual(local_player.title, 600166)
        self.assertEqual(local_player.nickname, "本地测试名")
        self.assertEqual((local_player.level.id, local_player.level.score), (10403, 2333))
        self.assertEqual((local_player.level3.id, local_player.level3.score), (20402, 1666))
        self.assertEqual(local_player.character.level, 5)
        self.assertEqual(local_player.views[0].slot, 6)
        self.assertEqual(local_player.views[0].item_id, 308998)

        self.assertEqual(other_player.character.charid, 200002)
        self.assertEqual(other_player.character.skin, 400201)
        self.assertEqual(other_player.avatar_id, 400201)
        self.assertEqual(other_player.nickname, "其他玩家")
        self.assertEqual((other_player.level.id, other_player.level.score), (10503, 8888))
        self.assertEqual((other_player.level3.id, other_player.level3.score), (20503, 7777))
        self.assertEqual(other_player.character.level, 2)
        self.assertFalse(other_player.character.is_upgraded)
        self.assertNotIn(method, plugin.PREVIEW_SKIP_RESPONSES)
        self.assertNotIn(".lq.Lobby.fetchAccountInfo", plugin.PREVIEW_SKIP_RESPONSES)
        self.assertIn(".lq.Lobby.fetchGameRecord", plugin.PREVIEW_SKIP_RESPONSES)

    def test_profile_statistics_add_local_rank_aliases_only_for_self(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.safe["account_id"] = 12345
        plugin.settings["config"]["local_display"] = {
            "nickname": "本地资料名",
            "rank_4p": {"id": 10601, "score": 10000},
            "rank_3p": {"id": 20601, "score": 10000},
        }
        parser = liqi_new.LiqiProto()
        method = ".lq.Lobby.fetchAccountStatisticInfo"

        def round_trip(message_id, account_id):
            request = FlowMessage(
                rpc_frame(
                    liqi_new.MsgType.Req,
                    message_id,
                    method,
                    liqi_pb2.ReqAccountStatisticInfo(account_id=account_id),
                ),
                from_client=True,
            )
            request_result = plugin.main(request, parser)
            self.assertFalse(request_result[0])
            self.assertFalse(request_result[1])
            self.assertFalse(request_result[3])
            parser.parse(request)

            response_data = liqi_pb2.ResAccountStatisticInfo()
            total = response_data.detail_data.rank_statistic.total_statistic
            total.all_level_statistic.game_mode.add(mode=1, game_count_sum=30)
            total_4p = total.level_data_list.add(rank_level=10403)
            total_4p.statistic.game_mode.add(mode=1, game_count_sum=12)
            total_3p = total.level_data_list.add(rank_level=20403)
            total_3p.statistic.game_mode.add(mode=2, game_count_sum=8)
            month = response_data.detail_data.rank_statistic.month_statistic
            month.all_level_statistic.game_mode.add(mode=1, game_count_sum=5)
            response_bytes = rpc_frame(
                liqi_new.MsgType.Res, message_id, "", response_data
            )
            response = FlowMessage(response_bytes, from_client=False)
            result = plugin.main(response, parser)
            return response_data, response_bytes, result

        original, _, (modify, drop, modified, inject, _) = round_trip(89, 12345)
        self.assertTrue(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified[3:])
        displayed = liqi_pb2.ResAccountStatisticInfo.FromString(envelope.data)
        rank_statistic = displayed.detail_data.rank_statistic
        total_by_id = {
            item.rank_level: item for item in rank_statistic.total_statistic.level_data_list
        }
        month_ids = {
            item.rank_level for item in rank_statistic.month_statistic.level_data_list
        }
        self.assertEqual(set(total_by_id), {10403, 20403, 10601, 20601})
        self.assertEqual(month_ids, {10601, 20601})
        self.assertEqual(total_by_id[10403], original.detail_data.rank_statistic.total_statistic.level_data_list[0])
        self.assertEqual(total_by_id[20403], original.detail_data.rank_statistic.total_statistic.level_data_list[1])
        self.assertEqual(total_by_id[10601].statistic.game_mode[0].game_count_sum, 12)
        self.assertEqual(total_by_id[20601].statistic.game_mode[0].game_count_sum, 8)

        _, other_bytes, (modify, drop, modified, inject, _) = round_trip(90, 54321)
        self.assertFalse(modify)
        self.assertFalse(drop)
        self.assertFalse(inject)
        self.assertEqual(modified, b"")

    def test_fetch_info_unlocks_current_character_and_skin_catalog(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")

        plugin.settings["config"]["character"] = 200001
        plugin.settings["config"]["characters"] = {}
        plugin.settings["config"]["star_chars"] = []
        plugin.settings["config"]["loading_image"] = []
        plugin.settings["config"]["views_index"] = 0
        plugin.settings["config"]["views"] = {index: [] for index in range(10)}
        plugin.settings["config"]["random_character"] = {
            "enabled": False,
            "pool": [],
        }

        parser = liqi_new.LiqiProto()
        request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                73,
                ".lq.Lobby.fetchInfo",
                liqi_pb2.ReqCommon(),
            ),
            from_client=True,
        )
        modify, *_ = plugin.main(request, parser)
        self.assertFalse(modify)
        parser.parse(request)

        response = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Res,
                73,
                "",
                liqi_pb2.ResFetchInfo(),
            ),
            from_client=False,
        )
        modify, _, modified_frame, _, _ = plugin.main(response, parser)
        self.assertTrue(modify)

        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified_frame[3:])
        modified = liqi_pb2.ResFetchInfo.FromString(envelope.data)
        catalog = YAML(typ="safe").load(
            (ROOT / "config" / "max_data.yaml").read_text(encoding="utf-8")
        )
        title_catalog = json.loads(
            (ROOT / "config" / "title_catalog.json").read_text(encoding="utf-8")
        )

        self.assertEqual(
            len(modified.character_info.characters), len(catalog["character"])
        )
        self.assertEqual(list(modified.character_info.skins), catalog["skin"])
        self.assertEqual(
            list(modified.title_list.title_list),
            [
                title_id
                for title_id in catalog["title"]
                if title_id in set(title_catalog["title"])
            ],
        )
        self.assertTrue(
            all(character.level == 5 for character in modified.character_info.characters)
        )
        self.assertEqual(modified.character_info.main_character_id, 200001)

    def test_auth_game_handles_random_avatar_frame_and_empty_random_pool(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.safe["account_id"] = 12345
        plugin.settings["config"]["character"] = 200001
        plugin.settings["config"]["characters"] = {200001: 400102}
        plugin.settings["config"]["views_index"] = 0
        plugin.settings["config"]["views"] = {
            0: [
                {
                    "slot": 5,
                    "item_id": 0,
                    "type": 1,
                    "item_id_list": [30550042],
                },
                {
                    "slot": 2,
                    "item_id": 0,
                    "type": 1,
                    "item_id_list": [],
                },
            ]
        }

        parser = liqi_new.LiqiProto()
        method = ".lq.FastTest.authGame"
        request = FlowMessage(
            rpc_frame(
                liqi_new.MsgType.Req,
                91,
                method,
                liqi_pb2.message_class(parser.rpc_map[method]["req"])(),
            ),
            from_client=True,
        )
        plugin.main(request, parser)
        parser.parse(request)

        auth_game = liqi_pb2.ResAuthGame()
        local_player = auth_game.players.add(account_id=12345, avatar_id=400101)
        local_player.character.charid = 200001
        local_player.character.skin = 400101
        response = FlowMessage(
            rpc_frame(liqi_new.MsgType.Res, 91, "", auth_game),
            from_client=False,
        )
        modify, _, modified_frame, _, _ = plugin.main(response, parser)
        self.assertTrue(modify)

        envelope = basic_pb2.BaseMessage()
        envelope.ParseFromString(modified_frame[3:])
        modified = liqi_pb2.ResAuthGame.FromString(envelope.data)
        player = modified.players[0]
        self.assertEqual(player.avatar_frame, 30550042)
        self.assertEqual([(v.slot, v.item_id) for v in player.views], [(5, 30550042)])

    def test_default_skin_prefers_max_data_init_skin_mapping_and_avoids_keyerror(self):
        save_settings = mock.patch.object(mod.mod, "SaveSettings")
        save_settings.start()
        self.addCleanup(save_settings.stop)
        plugin = mod.mod("test")
        plugin.max_data["character_init_skin"] = {209999: 499991}
        plugin.settings["config"]["character"] = 209999
        plugin.settings["config"]["characters"] = {}

        self.assertEqual(plugin._character_skin(209999), 499991)
        self.assertEqual(plugin._character_skin(200016), 401601)

    def test_pac_host_allowlist_accepts_lan_and_wireguard_but_rejects_public(self):
        with mock.patch.dict("os.environ", {"MAJSOULMAX_OFFLINE": "1"}):
            import addons

        allowed = addons.MajsoulMaxAddon._is_allowed_pac_host
        self.assertTrue(allowed("127.0.0.1"))
        self.assertTrue(allowed("localhost"))
        self.assertTrue(allowed("macmini-uu.local"))
        self.assertTrue(allowed("192.168.112.121"))
        self.assertTrue(allowed("10.8.0.2"))
        self.assertTrue(allowed("home.pararealm.cn"))
        self.assertFalse(allowed("example.com"))
        self.assertFalse(allowed("8.8.8.8"))


if __name__ == "__main__":
    unittest.main()
