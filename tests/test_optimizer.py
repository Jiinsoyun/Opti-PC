"""Tests hors réseau, sans modification du vrai PC."""
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

SOURCE = Path(__file__).resolve().parents[1] / "optimizer.py"

class OptimizerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        spec = importlib.util.spec_from_file_location("optimizer_test", SOURCE)
        self.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.app)

    def test_version(self):
        a = self.app
        self.assertEqual(a.source_version(SOURCE.read_bytes()), a.VERSION)
        self.assertLess(a.version_tuple("2.0.0"), a.version_tuple("v2.1.0"))
        for bad in ("v2.1.0-beta", "2.01.0", "latest"):
            with self.assertRaises(ValueError):
                a.version_tuple(bad)

    def test_repository(self):
        a = self.app
        self.assertEqual(a.valid_repo("https://github.com/Jiinsoyun/Opti-PC"), "Jiinsoyun/Opti-PC")
        for bad in ("https://example.com/a/b", "owner/..", "owner/repo?x"):
            with self.assertRaises(ValueError):
                a.valid_repo(bad)

    def archive(self, code, name="optimizer.py"):
        f = io.BytesIO()
        with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(name, code)
        data = f.getvalue()
        return data, {"size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                      "tag": "v" + self.app.VERSION}

    def test_update_integrity(self):
        a = self.app
        code = SOURCE.read_bytes()
        data, release = self.archive(code)
        self.assertEqual(a.unpack_update(data, release), code)
        with self.assertRaises(ValueError):
            a.unpack_update(data + b"x", release)
        with self.assertRaises(ValueError):
            a.unpack_update(data, dict(release, digest="sha256:" + "0"*64))
        with self.assertRaises(ValueError):
            a.unpack_update(data, dict(release, tag="v0.0.0"))

    def test_update_archive_rejects_wrong_path(self):
        data, release = self.archive(SOURCE.read_bytes(), "../optimizer.py")
        with self.assertRaises(ValueError):
            self.app.unpack_update(data, release)

    def test_update_backup(self):
        a = self.app
        source = self.root / "optimizer.py"
        old = b"VERSION = '1.0.0'\n"
        source.write_bytes(old)
        new = SOURCE.read_bytes()
        with patch.object(a, "SOURCE", source), patch.object(a, "BACKUPS", self.root / "backups"):
            backup = a.replace_source(new)
            self.assertEqual(backup.read_bytes(), old)
            self.assertEqual(source.read_bytes(), new)
            a.replace_source(backup.read_bytes())
            self.assertEqual(source.read_bytes(), old)

    def test_cleanup_protects_recent_personal_and_modified_files(self):
        a = self.app
        root = self.root / "Temp"
        root.mkdir()
        now = time.time()
        paths = {name: root / name for name in ("old.tmp", "modified.temp", "recent.tmp", "photo.jpg")}
        for name, p in paths.items():
            p.write_bytes(b"test")
            if name != "recent.tmp":
                os.utime(p, (now - 10*86400, now - 10*86400))
        outside = self.root / "outside.tmp"
        outside.write_bytes(b"outside")
        os.utime(outside, (now - 10*86400, now - 10*86400))
        plan = a.targeted_temp_scan(root, now)
        self.assertEqual({Path(row[0]).name for row in plan}, {"old.tmp", "modified.temp"})
        paths["modified.temp"].write_bytes(b"changed")
        count, freed, skipped = a.remove_targeted_temp(plan, root, now)
        self.assertEqual((count, freed, len(skipped)), (1, 4, 1))
        self.assertFalse(paths["old.tmp"].exists())
        self.assertTrue(all(paths[n].exists() for n in ("modified.temp", "recent.tmp", "photo.jpg")))
        self.assertTrue(outside.exists())

    def test_cleanup_rejects_symbolic_link(self):
        a = self.app
        root = self.root / "Temp"
        root.mkdir()
        outside = self.root / "outside.tmp"
        outside.write_bytes(b"outside")
        now = time.time()
        os.utime(outside, (now - 10*86400, now - 10*86400))
        try:
            (root / "link.tmp").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("Liens symboliques non autorisés sur ce runner")
        self.assertEqual(a.targeted_temp_scan(root, now), [])
        self.assertTrue(outside.exists())

    def test_no_power_profile_controls(self):
        code = SOURCE.read_text(encoding="utf-8")
        for forbidden in ("powercfg", "/setactive", "HIGH_PERF", "GAME_STATE",
                          "game_boost", "game_restore", "game_profile",
                          "ms-settings:gaming", "ms-settings:powersleep"):
            self.assertNotIn(forbidden.lower(), code.lower())

    def test_preplay_diagnostic_is_read_only(self):
        from types import SimpleNamespace
        a = self.app
        captured = []
        app = SimpleNamespace(start=lambda title, fn: captured.append(fn))
        a.App.preplay_diagnostic(app)
        self.assertEqual(len(captured), 1)
        with patch.object(a, "powershell", return_value="processus de test") as query:
            msg, kind, plan = captured[0]()
        self.assertIsNone(kind)
        self.assertEqual(plan, [])
        self.assertIn("lecture seule", msg)
        query.assert_called_once()
        self.assertTrue(query.call_args.args[0].startswith("Get-Process |"))

    def test_dashboard_and_cleanup_preview(self):
        a = self.app
        try:
            root = a.tk.Tk()
        except a.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        self.addCleanup(root.destroy)
        with patch.object(a, "config_repo", return_value=""):
            app = a.App(root)
            root.geometry("890x610")
            for name in app.groups:
                app.show_group(name)
                root.update()
                self.assertEqual(app.pages.winfo_manager(), "pack")
                self.assertGreater(app.pages.winfo_width(), 400)
            app.show_group("Accueil")
            items = [("example.tmp", 1048576, 0)]
            with patch.object(a, "targeted_temp_scan", return_value=items):
                app.clean_direct()
                event = app.q.get(timeout=3)
                app.q.put(event)
                app.q.put(("update_check", ("example/repo", "MAJ disponible")))
                app.poll()
            root.update()
            self.assertIn("example.tmp", app.output.get("1.0", "end"))
            self.assertEqual(app.plan, items)
            self.assertEqual(app.apply.winfo_manager(), "pack")
            self.assertGreater(app.apply.winfo_width(), 80)
            with patch.object(a.messagebox, "askyesno", side_effect=[True, False]) as ask:
                app.execute()
                self.assertEqual(ask.call_count, 2)
                self.assertFalse(app.busy)
            app.show_group("Accueil")
            self.assertFalse(app.plan)
            self.assertEqual(app.apply["state"], "disabled")

if __name__ == "__main__":
    unittest.main()
