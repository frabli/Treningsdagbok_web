"""Nettleservalg uten å åpne GUI eller endre standardprogrammene på maskinen."""
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("nettleser_test_dagbok", ROOT / "treningsdagbok.py")
dagbok = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dagbok)
URL = "http://127.0.0.1:43210/#" + "a" * 43


class NettleserTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="nettleser-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.system = self.root / "system"
        self.apps = self.data / "applications"
        self.apps.mkdir(parents=True)
        patches = [
            patch.object(dagbok.sys, "platform", "linux"),
            patch.object(Path, "home", return_value=self.root / "home"),
            patch.dict(os.environ, {"XDG_DATA_HOME": str(self.data), "XDG_DATA_DIRS": str(self.system)}),
        ]
        for context in patches:
            context.start()
            self.addCleanup(context.stop)
        self.run = patch.object(dagbok.subprocess, "run").start()
        self.popen = patch.object(dagbok.subprocess, "Popen").start()
        self.which = patch.object(dagbok.shutil, "which", return_value=None).start()
        self.addCleanup(patch.stopall)

    def standard(self, innhold, navn="standard.desktop", system=False):
        fil = (self.system / "applications" if system else self.apps) / navn
        fil.parent.mkdir(parents=True, exist_ok=True)
        fil.write_text(innhold, encoding="utf-8")
        self.run.side_effect = [
            subprocess.CompletedProcess([], 0, stdout=navn + "\n"),
            subprocess.CompletedProcess([], 0),
        ]

    def feil_standard(self):
        self.standard("[Desktop Entry]\nName=VSCode\nExec=/usr/share/code/code %F\n"
                      "Categories=Development;IDE;\nMimeType=application/x-code-workspace;\n")

    def test_vscode_som_standard_velger_firefox_uten_xdg_open(self):
        self.feil_standard()
        self.which.side_effect = lambda navn: "/usr/bin/firefox" if navn == "firefox" else None
        self.popen.return_value.wait.return_value = 0
        dagbok.aapne_nettleser(URL)
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(self.run.call_args.args[0], ["xdg-settings", "get", "default-web-browser"])
        self.assertEqual(self.run.call_args.kwargs["timeout"], 3)
        self.popen.assert_called_once_with(
            ["/usr/bin/firefox", URL], close_fds=True, start_new_session=True)

    def test_gyldig_standard_respekteres_fra_kategori_eller_http_type(self):
        for metadata in ("Categories=Network;WebBrowser;", "MimeType=x-scheme-handler/http;",
                         "MimeType=x-scheme-handler/https;"):
            with self.subTest(metadata=metadata):
                self.standard("[Desktop Entry]\nExec=browser %U\n" + metadata + "\n")
                self.run.reset_mock()
                dagbok.aapne_nettleser(URL)
                self.assertEqual(self.run.call_args.args[0], ["xdg-open", URL])
                self.assertEqual(self.run.call_args.kwargs["timeout"], 15)
                self.popen.assert_not_called()
                self.which.assert_not_called()

    def test_desktopfil_finnes_i_xdg_systemmappe(self):
        self.standard("[Desktop Entry]\nCategories=WebBrowser;\n", system=True)
        dagbok.aapne_nettleser(URL)
        self.assertEqual(self.run.call_args.args[0], ["xdg-open", URL])
        self.popen.assert_not_called()

    def test_manglende_query_og_timeout_prover_skrivebordsaapneren(self):
        for feil in (FileNotFoundError("xdg-settings"), subprocess.TimeoutExpired("xdg-settings", 3)):
            with self.subTest(feil=type(feil).__name__):
                self.run.side_effect = [feil, subprocess.CompletedProcess([], 0)]
                dagbok.aapne_nettleser(URL)
                self.assertEqual(self.run.call_args.args[0], ["xdg-open", URL])
                self.popen.assert_not_called()

    def test_ukjent_eller_ugyldig_desktopformat_prover_skrivebordsaapneren(self):
        for innhold in ("ugyldig ini-format\n", "[Annen seksjon]\nName=Ukjent\n"):
            with self.subTest(innhold=innhold):
                self.standard(innhold)
                dagbok.aapne_nettleser(URL)
                self.assertEqual(self.run.call_args.args[0], ["xdg-open", URL])
                self.popen.assert_not_called()

    def test_feil_i_xdg_open_prover_tilgjengelig_nettleser(self):
        self.standard("[Desktop Entry]\nCategories=WebBrowser;\n")
        self.run.side_effect = [subprocess.CompletedProcess([], 0, stdout="standard.desktop"),
                                subprocess.CalledProcessError(4, "xdg-open")]
        self.which.side_effect = lambda navn: "/usr/bin/chromium" if navn == "chromium" else None
        self.popen.return_value.wait.return_value = 0
        dagbok.aapne_nettleser(URL)
        self.assertEqual(self.popen.call_args.args[0], ["/usr/bin/chromium", URL])

    def test_manglende_fallback_gir_tydelig_feil_uten_global_endring(self):
        self.feil_standard()
        with self.assertRaisesRegex(RuntimeError, "Kunne ikke åpne en nettleser"):
            dagbok.aapne_nettleser(URL)
        self.popen.assert_not_called()
        self.assertEqual(self.run.call_count, 1)

    def test_tidlig_nettleserfeil_prover_neste_og_alle_feil_rapporteres(self):
        self.feil_standard()
        self.which.side_effect = lambda navn: "/usr/bin/" + navn if navn in ("firefox", "chromium") else None
        firefox, chromium = MagicMock(), MagicMock()
        firefox.wait.return_value, chromium.wait.return_value = 1, 0
        self.popen.side_effect = [firefox, chromium]
        dagbok.aapne_nettleser(URL)
        self.assertEqual([c.args[0][0] for c in self.popen.call_args_list],
                         ["/usr/bin/firefox", "/usr/bin/chromium"])

        self.feil_standard()
        self.popen.side_effect = OSError("Browser kan ikke starte")
        with self.assertRaisesRegex(RuntimeError, "Kunne ikke åpne en nettleser"):
            dagbok.aapne_nettleser(URL)

    def test_nystartet_nettleser_faar_fortsette_aa_kjore(self):
        self.feil_standard()
        self.which.side_effect = lambda navn: "/usr/bin/firefox" if navn == "firefox" else None
        self.popen.return_value.wait.side_effect = subprocess.TimeoutExpired("firefox", 5)
        dagbok.aapne_nettleser(URL)
        self.popen.return_value.kill.assert_not_called()
        self.popen.return_value.terminate.assert_not_called()

    def test_mac_beholder_systemets_open(self):
        with patch.object(dagbok.sys, "platform", "darwin"):
            dagbok.aapne_nettleser(URL)
        self.run.assert_called_once_with(["/usr/bin/open", URL], check=True, timeout=15)
        self.popen.assert_not_called()
        self.which.assert_not_called()

    def test_terminalstart_bruker_samme_hjelpefunksjon(self):
        server = MagicMock()
        server.server_port = 43210
        server.__enter__.return_value = server
        with patch.object(dagbok, "Dagbok"), \
                patch.object(dagbok, "ThreadingHTTPServer", return_value=server), \
                patch.object(dagbok.threading, "Thread") as thread, \
                redirect_stdout(io.StringIO()):
            dagbok.start(self.root, False, False)
        self.assertIs(thread.call_args.kwargs["target"], dagbok.aapne_nettleser)
        thread.return_value.start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
