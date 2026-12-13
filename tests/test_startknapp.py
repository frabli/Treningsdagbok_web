"""Installasjon og ikonstart uten ekte skrivebord, nettleser eller nettverk."""
import importlib.util
import io
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


installer = load_module("startknapp_test_installer", "Startknapp.py")
dagbok = load_module("startknapp_test_dagbok", "treningsdagbok.py")


def snapshot(directory):
    return {str(p.relative_to(directory)): p.read_bytes()
            for p in directory.rglob("*") if p.is_file()}


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="startknapp-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "Hjem med mellomrom"
        self.home.mkdir()
        self.stdout = redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        self.addCleanup(self.stdout.__exit__, None, None, None)

    def test_installer_reads_exact_canonical_source(self):
        self.assertEqual(installer.programtekst(),
                         (ROOT / "treningsdagbok.py").read_bytes())

    def test_installation_uses_updated_neighbour_source(self):
        source = self.root / "kilde"
        source.mkdir()
        installer_path = source / "Startknapp.py"
        installer_path.write_text("# installer\n", encoding="utf-8")
        canonical = source / "treningsdagbok.py"
        original = (ROOT / "treningsdagbok.py").read_bytes()
        canonical.write_bytes(original)
        target = self.root / "installert"
        with patch.object(installer, "__file__", str(installer_path)):
            installed = installer.programmappe(target)
            self.assertEqual(installed.read_bytes(), original)
            changed = original + b"\n# Updated canonical source.\n"
            canonical.write_bytes(changed)
            installer.programmappe(target)
            self.assertEqual(installed.read_bytes(), changed)

    def test_missing_or_invalid_source_does_not_mutate_target(self):
        source = self.root / "mangler"
        source.mkdir()
        target = self.root / "installert"
        target.mkdir()
        (target / ".startknapp").write_text(installer.PROGRAM_ID)
        (target / "treningsdagbok.py").write_bytes(b"# Existing version\n")
        before = snapshot(target)
        absent_target = self.root / "ikke_opprettet"
        with patch.object(installer, "__file__", str(source / "Startknapp.py")):
            for destination in (target, absent_target):
                with self.assertRaisesRegex(ValueError, "samme mappe"):
                    installer.programmappe(destination)
            self.assertFalse(absent_target.exists())
            self.assertEqual(snapshot(target), before)
            (source / "treningsdagbok.py").write_text("def invalid(\n")
            with self.assertRaises(SyntaxError):
                installer.programmappe(target)
            self.assertEqual(snapshot(target), before)

    def test_foreign_program_directory_and_symlink_are_preserved(self):
        foreign = self.root / "annen_app"
        foreign.mkdir()
        (foreign / "egen.txt").write_text("Behold")
        before = snapshot(foreign)
        with self.assertRaisesRegex(ValueError, "andre filer"):
            installer.programmappe(foreign)
        link = self.root / "lenke"
        link.symlink_to(foreign, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symbolsk lenke"):
            installer.programmappe(link)
        self.assertEqual(snapshot(foreign), before)

    def linux_environment(self):
        data = self.home / "Programdata med mellomrom"
        config = self.home / "Konfigurasjon"
        config.mkdir(exist_ok=True)
        (config / "user-dirs.dirs").write_text(
            'XDG_DESKTOP_DIR="$HOME/Skrivebord"\n', encoding="utf-8")
        return data, {
            "XDG_DATA_HOME": str(data),
            "XDG_CONFIG_HOME": str(config),
            "LANG": "nb_NO.UTF-8",
        }

    def test_linux_install_reinstall_and_desktop_validation(self):
        data, env = self.linux_environment()
        desktop = self.home / "Skrivebord"
        desktop.mkdir()
        diary_data = self.home / "Treningsdagbok"
        diary_data.mkdir()
        (diary_data / "okter.csv").write_bytes(b"Existing user data\n")
        validator = shutil.which("desktop-file-validate")
        with patch.object(Path, "home", return_value=self.home), \
                patch.dict(os.environ, env), \
                patch.object(installer.shutil, "which", side_effect=
                             lambda name: "/usr/bin/gio" if name == "gio" else None), \
                patch.object(installer.subprocess, "run", return_value=
                             subprocess.CompletedProcess(["gio"], 0)) as run:
            installer.linux()
            first = snapshot(self.home)
            installer.linux()
            self.assertEqual(snapshot(self.home), first)
            self.assertEqual(run.call_count, 2)
            self.assertTrue(all(call.args[0][0] == "gio" for call in run.call_args_list))
        installed = data / installer.PROGRAM_ID / "treningsdagbok.py"
        shortcut = desktop / "Treningsdagbok.desktop"
        menu = data / "applications" / (installer.PROGRAM_ID + ".desktop")
        self.assertEqual(installed.read_bytes(), (ROOT / "treningsdagbok.py").read_bytes())
        self.assertEqual(shortcut.read_bytes(), menu.read_bytes())
        self.assertEqual(installed.stat().st_mode & 0o777, 0o700)
        self.assertEqual(shortcut.stat().st_mode & 0o777, 0o755)
        self.assertEqual(menu.stat().st_mode & 0o777, 0o644)
        self.assertEqual((diary_data / "okter.csv").read_bytes(), b"Existing user data\n")
        result = subprocess.run([sys.executable, "-I", str(installed), "--help"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--demo", result.stdout)
        if validator:
            result = subprocess.run([validator, str(menu)], capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_linux_does_not_overwrite_foreign_shortcut(self):
        data, env = self.linux_environment()
        shortcut = self.home / "Skrivebord" / "Treningsdagbok.desktop"
        shortcut.parent.mkdir()
        shortcut.write_text("[Desktop Entry]\nName=Annen app\n")
        before = shortcut.read_bytes()
        with patch.object(Path, "home", return_value=self.home), \
                patch.dict(os.environ, env), \
                patch.object(installer.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "annen snarvei"):
                installer.linux()
        self.assertEqual(shortcut.read_bytes(), before)

    def test_mac_bundle_has_correct_command_icon_and_canonical_source(self):
        with patch.object(Path, "home", return_value=self.home):
            installer.mac()
            first = snapshot(self.home)
            installer.mac()
            self.assertEqual(snapshot(self.home), first)
        contents = self.home / "Desktop" / "Treningsdagbok.app" / "Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], installer.PROGRAM_ID)
        self.assertEqual(info["CFBundleExecutable"], "Treningsdagbok")
        self.assertTrue(info["LSUIElement"])
        launcher = contents / "MacOS" / info["CFBundleExecutable"]
        command = launcher.read_text().splitlines()
        self.assertEqual(command[0], "#!/bin/sh")
        installed = (self.home / "Library" / "Application Support" /
                     installer.PROGRAM_ID / "treningsdagbok.py")
        self.assertEqual(shlex.split(command[1]),
                         ["exec", sys.executable, "-I", str(installed), "--ikon"])
        self.assertEqual(launcher.stat().st_mode & 0o777, 0o755)
        self.assertEqual(installed.read_bytes(), (ROOT / "treningsdagbok.py").read_bytes())
        icon = (contents / "Resources" / info["CFBundleIconFile"]).read_bytes()
        self.assertEqual(icon[:4], b"icns")
        self.assertEqual(int.from_bytes(icon[4:8], "big"), len(icon))

    def test_mac_preserves_foreign_app(self):
        app = self.home / "Desktop" / "Treningsdagbok.app"
        app.mkdir(parents=True)
        (app / "egen.txt").write_text("Behold")
        before = snapshot(self.home)
        with patch.object(Path, "home", return_value=self.home):
            with self.assertRaisesRegex(ValueError, "annen app"):
                installer.mac()
        self.assertEqual(snapshot(self.home), before)


class IconStartTests(unittest.TestCase):
    def test_mac_parent_detaches_worker_and_returns_without_waiting(self):
        with patch.object(dagbok.sys, "platform", "darwin"), \
                patch("subprocess.Popen") as popen, \
                patch.object(dagbok, "vis_dagbok") as show:
            dagbok.start_fra_ikon()
        show.assert_not_called()
        popen.assert_called_once_with(
            [sys.executable, "-I", str((ROOT / "treningsdagbok.py").resolve()), "--ikon-tjener"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True, start_new_session=True)
        popen.return_value.wait.assert_not_called()
        popen.return_value.communicate.assert_not_called()

    def test_mac_worker_and_linux_run_diary_directly(self):
        for platform, worker in (("darwin", True), ("linux", False)):
            with self.subTest(platform=platform), \
                    patch.object(dagbok.sys, "platform", platform), \
                    patch("subprocess.Popen") as popen, \
                    patch.object(dagbok, "vis_dagbok") as show:
                dagbok.start_fra_ikon(tjener=worker)
                show.assert_called_once_with()
                popen.assert_not_called()

    def test_mac_failed_spawn_and_worker_error_show_notification(self):
        for worker in (False, True):
            with self.subTest(worker=worker), \
                    patch.object(dagbok.sys, "platform", "darwin"), \
                    patch("subprocess.Popen", side_effect=OSError("Oppstartsfeil")), \
                    patch.object(dagbok, "vis_dagbok", side_effect=OSError("Oppstartsfeil")), \
                    patch("subprocess.run") as notify, \
                    redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as error:
                    dagbok.start_fra_ikon(tjener=worker)
                self.assertEqual(error.exception.code, 1)
                self.assertIn("Oppstartsfeil", stderr.getvalue())
                args = notify.call_args.args[0]
                self.assertEqual(args[0], "/usr/bin/osascript")
                self.assertIn("Oppstartsfeil", args[-1])

    def test_failed_error_notification_keeps_original_failure(self):
        with patch.object(dagbok.sys, "platform", "linux"), \
                patch.object(dagbok, "vis_dagbok", side_effect=OSError("Originalfeil")), \
                patch("subprocess.run", side_effect=OSError("Ingen varsling")), \
                redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit) as error:
                dagbok.start_fra_ikon()
        self.assertEqual(error.exception.code, 1)
        self.assertIn("Originalfeil", stderr.getvalue())

    def test_icon_reuses_existing_locked_diary(self):
        import fcntl
        with tempfile.TemporaryDirectory(prefix="startknapp-reuse-") as directory:
            root = Path(directory)
            lock_path = root / "aktiv.lock"
            url = "http://127.0.0.1:43210/#" + "a" * 43
            lock_path.write_text(url, encoding="ascii")
            with lock_path.open("r+b") as lock, \
                    patch.object(dagbok, "__file__", str(root / "treningsdagbok.py")), \
                    patch.object(dagbok.sys, "platform", "linux"), \
                    patch.object(dagbok, "aapne_nettleser") as browser, \
                    patch.object(dagbok, "Dagbok") as book, \
                    patch.object(dagbok, "ThreadingHTTPServer") as server:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                dagbok.vis_dagbok()
                browser.assert_called_once_with(url)
                book.assert_not_called()
                server.assert_not_called()
            self.assertEqual(lock_path.read_text(), url)

    def test_started_diary_clears_url_and_shuts_down_after_browser_error(self):
        with tempfile.TemporaryDirectory(prefix="startknapp-cleanup-") as directory:
            root = Path(directory)
            server = MagicMock()
            server.server_port = 43210
            server.__enter__.return_value = server
            thread = MagicMock()
            with patch.object(dagbok, "__file__", str(root / "treningsdagbok.py")), \
                    patch.object(Path, "home", return_value=root), \
                    patch.object(dagbok.sys, "platform", "linux"), \
                    patch.object(dagbok, "Dagbok") as book, \
                    patch.object(dagbok, "ThreadingHTTPServer", return_value=server), \
                    patch.object(dagbok.threading, "Thread", return_value=thread), \
                    patch.object(dagbok, "aapne_nettleser", side_effect=OSError("Ingen nettleser")):
                with self.assertRaisesRegex(OSError, "Ingen nettleser"):
                    dagbok.vis_dagbok()
                book.assert_called_once_with(root / "Treningsdagbok")
                thread.start.assert_called_once_with()
                server.shutdown.assert_called_once_with()
                server.__exit__.assert_called_once()
            lock_path = root / "aktiv.lock"
            self.assertEqual(lock_path.read_bytes(), b"")
            self.assertEqual(lock_path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
