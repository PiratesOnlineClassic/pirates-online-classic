import hashlib
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import prepare
import prepare_server


class PrepareTests(unittest.TestCase):
    def test_pandamodules_shim_reexports_physics_for_ship_pilot(self):
        import sys
        import types
        stubs = {name: types.ModuleType(name) for name in (
            "panda3d", "panda3d.core", "panda3d.direct", "panda3d.physics", "panda3d.fx",
            "direct", "direct.showbase", "direct.showbase.DConfig")}
        stubs["panda3d.physics"].PhysicsCollisionHandler = object
        stubs["direct.showbase"].DConfig = stubs["direct.showbase.DConfig"]
        namespace = {}
        with mock.patch.dict(sys.modules, stubs):
            exec(prepare.panda_modules_shim(), namespace)
        self.assertIs(namespace["PhysicsCollisionHandler"], object)
        self.assertIs(namespace["getConfigShowbase"](), stubs["direct.showbase.DConfig"])

    def test_development_config_enables_tls_and_correct_renderer(self):
        source = "want-dev #f\nverify-ssl 0\nload-display pandagl\nother setting\n"
        self.assertEqual(
            prepare.developer_config(source),
            "want-dev #t\nverify-ssl 1\nload-display pandagles2\nother setting\n",
        )

    def test_rejects_unpatched_or_insecure_engine(self):
        good_cache = "\n".join(f"HAVE_{name}:BOOL=ON" for name in
                               ("OPENSSL", "JPEG", "PNG", "FREETYPE", "GLES2", "EAGL"))
        good_cache += "\nCMAKE_CXX_FLAGS:STRING=-DPANDA_IOS_STRICT_TLS=1\nCMAKE_OSX_SYSROOT:STRING=iphonesimulator"
        good_renderer = '_supports_bgr = has_extension("GL_EXT_texture_format_BGRA8888");'
        old_renderer = (good_renderer[:-1] +
                        ' || has_extension("GL_APPLE_texture_format_BGRA8888");')
        good_pointer = ("_pointers[id] = data;\npointer.set_pressure(0.0);\n"
                        "pointer.set_phase(PointerPhase::ended);\npointer.set_in_window(false);")
        good_pointer_data = ("public:\n  INLINE bool get_primary() const;\nPUBLISHED:\n"
                             "  INLINE double get_x() const;\n  INLINE double get_y() const;\n"
                             "  INLINE bool get_in_window() const;\n")
        good_touch = ('"poc-touch-begin"\n"poc-touch-cancel"\n'
                      'UIApplicationWillResignActiveNotification\n')
        good_direct = "        len = p.rawUnpackUint16() // 4\n"
        good_selection = "        if base.direct:\n        elif base.direct:\n"
        digest = hashlib.sha256(b"python").hexdigest()

        def verify(cache, renderer, target="simulator", pointer=good_pointer,
                   direct=good_direct, touch=good_touch, pointer_data=good_pointer_data,
                   selection=good_selection):
            def read_text(path, *args, **kwargs):
                if path.name == "CMakeCache.txt":
                    return cache
                if path.name == "pointerData.h":
                    return pointer_data
                if path.name == "glGraphicsStateGuardian_src.cxx":
                    return renderer
                if path.name == "inputDevice.cxx":
                    return pointer
                if path.name == "eaglGraphicsWindow.mm":
                    return touch
                if path.name == "DirectSelection.py":
                    self.assertEqual(path.parent.parent.parent.name, target)
                    return selection
                if path.name == "DistributedObject.py":
                    self.assertEqual(path.parent.parent.parent.name, target)
                    return direct
                return digest
            def read_bytes(path):
                expected_slice = "ios-arm64" if target == "device" else "ios-arm64_x86_64-simulator"
                self.assertEqual(path.parent.parent.name, expected_slice)
                return b"python"
            with mock.patch.object(Path, "read_text", read_text), \
                    mock.patch.object(Path, "read_bytes", read_bytes):
                prepare.check_engine(Path("/engine"), Path("/framework"), target)

        verify(good_cache, good_renderer)
        with self.assertRaisesRegex(ValueError, "BGRA"):
            verify(good_cache, old_renderer)
        with self.assertRaisesRegex(ValueError, "pointer event"):
            verify(good_cache, good_renderer, pointer=good_pointer.replace(
                "_pointers[id] = data;", "// _pointers[id] = data;"))
        with self.assertRaisesRegex(ValueError, "pointer event"):
            verify(good_cache, good_renderer, pointer=good_pointer.replace(
                "pointer.set_phase(PointerPhase::ended);", ""))
        unpublished = good_pointer_data.replace("PUBLISHED:\n", "").replace(
            "public:\n", "PUBLISHED:\npublic:\n")
        for pointer_data, pointer in (
                (unpublished, good_pointer),
                (good_pointer_data.replace("get_in_window", "get_primary"), good_pointer),
                (good_pointer_data, good_pointer.replace("pointer.set_in_window(false);", ""))):
            with self.subTest(pointer_data=pointer_data, pointer=pointer):
                with self.assertRaisesRegex(ValueError, "getInWindow"):
                    verify(good_cache, good_renderer, pointer=pointer, pointer_data=pointer_data)
        for marker in ('"poc-touch-begin"', '"poc-touch-cancel"',
                       "UIApplicationWillResignActiveNotification"):
            with self.subTest(missing_touch_marker=marker):
                with self.assertRaisesRegex(ValueError, "EAGL multitouch"):
                    verify(good_cache, good_renderer, touch=good_touch.replace(marker, ""))
        with self.assertRaisesRegex(ValueError, "auto-interest"):
            verify(good_cache, good_renderer, direct=good_direct.replace("//", "/"))
        with self.assertRaisesRegex(ValueError, "auto-interest"):
            verify(good_cache, good_renderer, direct="        # " + good_direct.lstrip())
        # Panda's iOS pin still reads the unset `direct` builtin, so every
        # in-world mouse1/touch target pick raised NameError and ended the game.
        with self.assertRaisesRegex(ValueError, "DirectSelection"):
            verify(good_cache, good_renderer, selection=good_selection.replace("base.direct", "direct"))
        with self.assertRaisesRegex(ValueError, "DirectSelection"):
            verify(good_cache, good_renderer, selection=good_selection + "        if direct:\n")
        with self.assertRaisesRegex(ValueError, "strict TLS"):
            verify(good_cache.replace("-DPANDA_IOS_STRICT_TLS=1", ""), good_renderer)
        with self.assertRaisesRegex(ValueError, "iphonesimulator"):
            verify(good_cache.replace("iphonesimulator", "iphoneos"), good_renderer)
        verify(good_cache.replace("iphonesimulator", "iphoneos"), good_renderer, "device")
        with self.assertRaisesRegex(ValueError, "iphoneos"):
            verify(good_cache, good_renderer, "device")

    def test_device_project_explicitly_forbids_signing(self):
        project = (r"source $PROJECT_DIR/Python.xcframework/build/utils.sh\n"
                   r"install_python Python.xcframework app app_packages\n" +
                   "PRODUCT_BUNDLE_IDENTIFIER = org.python.iOSTestbed;\n" * 2)
        device = prepare.project_script(project, "device")
        self.assertIn("CODE_SIGNING_ALLOWED", device)
        self.assertIn("utils-unsigned.sh", device)
        self.assertNotIn("codesign --force", device)
        script = json.loads('"' + device.split("PRODUCT_BUNDLE_IDENTIFIER", 1)[0] + '"')
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                                env={**os.environ, "CODE_SIGNING_ALLOWED": "YES"})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("requires CODE_SIGNING_ALLOWED=NO", result.stderr)
        simulator = prepare.project_script(project, "simulator")
        self.assertIn("codesign --force --sign -", simulator)
        self.assertIn("Python.xcframework/build/utils.sh", simulator)

    def test_unsigned_helper_rejects_unknown_signing_command(self):
        original = ('    echo "Signing framework as $EXPANDED_CODE_SIGN_IDENTITY_NAME '
                    '($EXPANDED_CODE_SIGN_IDENTITY)..."\n'
                    '    /usr/bin/codesign --force --sign "$EXPANDED_CODE_SIGN_IDENTITY" '
                    '${OTHER_CODE_SIGN_FLAGS:-} -o runtime --timestamp=none '
                    '--preserve-metadata=identifier,entitlements,flags '
                    '--generate-entitlement-der "$CODESIGNING_FOLDER_PATH/$FRAMEWORK_FOLDER"')
        helper = prepare.unsigned_helper(original)
        self.assertIn('if [ "${CODE_SIGNING_ALLOWED:-}" != "NO" ]', helper)
        self.assertNotIn("/usr/bin/codesign", helper)
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            prepare.unsigned_helper(original.replace("--force", "--other"))
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            prepare.unsigned_helper(original + "\ncodesign another-file\n")

    def test_rejects_requests_stub(self):
        with mock.patch.object(Path, "is_file", return_value=True), \
                mock.patch.object(Path, "exists", return_value=True):
            with self.assertRaisesRegex(ValueError, "requests.py stub"):
                prepare.check_dependencies(Path("/dependencies"))

    def test_server_rejects_other_listeners(self):
        source = (prepare.REPO / "astron/config/astrond.yml").read_text()
        self.assertIn("bind: 127.0.0.1:6667", prepare_server.loopback_config(source))
        with self.assertRaisesRegex(ValueError, "non-loopback"):
            prepare_server.loopback_config(source.replace("127.0.0.1:7199", "0.0.0.0:7199"))

    def test_game_source_symlinks_are_excluded(self):
        def is_symlink(path):
            return path.name == "recursive"
        with mock.patch.object(Path, "is_symlink", is_symlink):
            self.assertEqual(prepare.ignore_game_files("/src", ["recursive", "good.py"]), {"recursive"})

    def test_mp3_plugin_staged_only_for_ffmpeg_engine(self):
        source = Path("/engine/simulator")
        dest = Path("/app/libs")
        prc = mock.Mock()
        prefix = "plugin-path $THIS_PRC_DIR/../../../../Frameworks\n"
        prc.read_text.return_value = prefix + "existing settings\n"
        with mock.patch.object(Path, "read_text", return_value="HAVE_FFMPEG:BOOL=ON\n"), \
                mock.patch.object(prepare.shutil, "copyfile") as copy:
            prepare.stage_audio(source, dest, prc)
        self.assertEqual(copy.call_count, 2)
        copy.assert_any_call(source / "lib/libp3ffmpeg.1.11.dylib", dest / "libp3ffmpeg.1.11.dylib")
        copy.assert_any_call(source / "lib/libp3ffmpeg.dylib", dest / "libp3ffmpeg.dylib")
        prc.write_text.assert_called_once_with(prefix + "load-audio-type mp3 p3ffmpeg\nexisting settings\n")
        prc.reset_mock()
        with mock.patch.object(Path, "read_text", return_value="HAVE_FFMPEG:BOOL=OFF\n"), \
                mock.patch.object(prepare.shutil, "copyfile") as copy:
            prepare.stage_audio(source, dest, prc)
        copy.assert_not_called()
        prc.write_text.assert_not_called()

    def test_server_host_rejects_values_that_are_not_plain_hosts(self):
        self.assertEqual(prepare.server_host("192.168.1.75"), "192.168.1.75")
        self.assertEqual(prepare.server_host("dev-mac.local"), "dev-mac.local")
        for value in ("", "-host", "host:6667", "a;b", "a b", "http://host"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "server host"):
                prepare.server_host(value)
        with self.assertRaisesRegex(ValueError, "server host"):
            prepare.stage(Path("/nonexistent"), *[Path("/nonexistent")] * 5, server="a;b")

    def test_rejects_existing_and_in_tree_workspaces(self):
        args = [Path("/nonexistent")] * 5
        with self.assertRaisesRegex(ValueError, "new path"):
            prepare.stage(Path(__file__), *args)
        with mock.patch.object(Path, "exists", return_value=False), \
                mock.patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaisesRegex(ValueError, "new path"):
                prepare.stage(Path("/dangling-link"), *args)
        with self.assertRaisesRegex(ValueError, "outside"):
            prepare.stage(prepare.REPO / "not-a-workspace", *args)
        with self.assertRaisesRegex(ValueError, "new path"):
            prepare_server.stage(Path(__file__), Path("/nonexistent"))
        with self.assertRaisesRegex(ValueError, "outside"):
            prepare_server.stage(prepare.REPO / "not-a-workspace", Path("/nonexistent"))

    def test_app_icon_fills_template_icon_set(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            icons = Path(tmp) / "Assets.xcassets/AppIcon.appiconset"
            icons.mkdir(parents=True)
            template = {"images": [{"idiom": "universal", "platform": "ios", "size": "1024x1024"}],
                        "info": {"author": "xcode", "version": 1}}
            (icons / "Contents.json").write_text(json.dumps(template))
            prepare.stage_app_icon(Path(tmp))
            images = json.loads((icons / "Contents.json").read_text())["images"]
            self.assertEqual(images[0]["filename"], "AppIcon.png")
            self.assertEqual((icons / "AppIcon.png").read_bytes(),
                             (prepare.HERE / "AppIcon.png").read_bytes())


if __name__ == "__main__":
    unittest.main()
