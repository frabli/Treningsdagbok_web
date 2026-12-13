import csv
import hashlib
import importlib.util
import io
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock


PROGRAM = Path(__file__).resolve().parents[1] / "treningsdagbok.py"
SPEC = importlib.util.spec_from_file_location("dagbok_under_test", PROGRAM)
dagbok = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dagbok)


def okt(**endringer):
    return {
        "dato": "2026-12-13", "okt": 1, "aktivitet": "Terrengløp", "lett": 45,
        "sted": "Marka; nord", "notat": "Norsk æøå\n6 × 4 minutter", **endringer,
    }


def lagret_rad(**endringer):
    return dict(dagbok.kontroller(okt(**endringer)), id=str(uuid.uuid4()))


def gammel_csv(rader, skilletegn=";", sitering=csv.QUOTE_MINIMAL):
    fil = io.StringIO(newline="")
    skriver = csv.writer(fil, delimiter=skilletegn, quoting=sitering)
    skriver.writerow([
        "date", "duration_min", "session_no", "activity", "surface", "intensity",
        "form", "comment",
    ])
    skriver.writerows(rader)
    return fil.getvalue()


GAMMEL_RAD = ["2026-12-13", "45", "1", "run", "trail", "easy", "good", "Æøå; tur"]


class CsvTest(unittest.TestCase):
    def test_vanlig_og_fullt_sitert_csv_gjenkjennes(self):
        rad = lagret_rad(sted="=1+1", notat="'Hei\nNorsk æøå; tur")
        vanlig = dagbok.skriv_csv([rad]).decode("utf-8-sig")
        fil = io.StringIO(newline="")
        skriver = csv.writer(fil, delimiter=";", quoting=csv.QUOTE_ALL)
        skriver.writerows(csv.reader(io.StringIO(vanlig, newline=""), delimiter=";"))
        for tekst in (vanlig, fil.getvalue()):
            for bom in ("", "\ufeff"):
                with self.subTest(sitert=tekst.startswith('"'), bom=bool(bom)):
                    resultat = dagbok.forhandsvis(bom + tekst, [])
                    self.assertFalse(resultat["gammel"])
                    self.assertEqual(resultat["rader"], [rad])
                    self.assertEqual(resultat["avvist"], [])

    def test_gammelt_format_med_begge_skilletegn_og_siteringer(self):
        for skilletegn in (";", ","):
            for sitering in (csv.QUOTE_MINIMAL, csv.QUOTE_ALL):
                with self.subTest(skilletegn=skilletegn, sitering=sitering):
                    resultat = dagbok.forhandsvis(
                        "\ufeff" + gammel_csv([GAMMEL_RAD], skilletegn, sitering), [],
                    )
                    self.assertTrue(resultat["gammel"])
                    self.assertEqual(resultat["avvist"], [])
                    self.assertEqual(len(resultat["rader"]), 1)
                    rad = resultat["rader"][0]
                    self.assertEqual(rad["aktivitet"], "Terrengløp")
                    self.assertEqual(rad["lett"], 45)
                    self.assertEqual(rad["form"], 4)
                    self.assertIn("Æøå; tur", rad["notat"])

    def test_eksisterende_okt_blir_utelatt(self):
        rad = lagret_rad()
        resultat = dagbok.forhandsvis(dagbok.skriv_csv([rad]).decode("utf-8-sig"), [rad])
        self.assertEqual(resultat["rader"], [])
        self.assertEqual(len(resultat["avvist"]), 1)
        self.assertIn("finnes allerede", resultat["avvist"][0])

    def test_duplikat_i_gammel_csv_blir_utelatt(self):
        resultat = dagbok.forhandsvis(gammel_csv([GAMMEL_RAD, GAMMEL_RAD]), [])
        self.assertEqual(len(resultat["rader"]), 1)
        self.assertEqual(len(resultat["avvist"]), 1)
        self.assertIn("finnes allerede", resultat["avvist"][0])

    def test_ukjent_format_avvises(self):
        with self.assertRaisesRegex(ValueError, "Ukjent CSV-format"):
            dagbok.forhandsvis('"ukjent";"format"\r\n1;2\r\n', [])

    def test_tom_native_csv_er_gyldig(self):
        resultat = dagbok.forhandsvis(dagbok.skriv_csv([]).decode("utf-8-sig"), [])
        self.assertEqual(resultat, {"rader": [], "avvist": [], "gammel": False})


class DagbokTest(unittest.TestCase):
    def setUp(self):
        self.mappe = tempfile.TemporaryDirectory()
        self.addCleanup(self.mappe.cleanup)
        self.bok = dagbok.Dagbok(Path(self.mappe.name))

    def endre(self, metode, **data):
        return self.bok.endre(metode, {"versjon": self.bok.hent()[2], **data})

    def test_opprett_rediger_slett_og_forrige_kopi(self):
        tom = self.bok.sti.read_bytes()
        rader, versjon = self.endre("lagre", rad=okt())
        ident = rader[0]["id"]
        opprettet = self.bok.sti.read_bytes()
        self.assertEqual(self.bok.kopi.read_bytes(), tom)
        self.assertEqual(versjon, hashlib.sha256(opprettet).hexdigest())

        rader, _ = self.endre("lagre", id=ident, rad=okt(lett=60))
        self.assertEqual(len(rader), 1)
        self.assertEqual(rader[0]["id"], ident)
        self.assertEqual(rader[0]["tid"], 60)
        self.assertEqual(self.bok.kopi.read_bytes(), opprettet)
        redigert = self.bok.sti.read_bytes()

        rader, _ = self.endre("slett", id=ident)
        self.assertEqual(rader, [])
        self.assertEqual(self.bok.hent()[1], [])
        self.assertEqual(self.bok.kopi.read_bytes(), redigert)

    def test_foreldet_versjon_overskriver_ikke_data(self):
        gammel_versjon = self.bok.hent()[2]
        self.endre("lagre", rad=okt())
        lagret, kopi = self.bok.sti.read_bytes(), self.bok.kopi.read_bytes()
        with self.assertRaises(dagbok.Konflikt):
            self.bok.endre("lagre", {"versjon": gammel_versjon, "rad": okt(okt=2)})
        self.assertEqual(self.bok.sti.read_bytes(), lagret)
        self.assertEqual(self.bok.kopi.read_bytes(), kopi)

    def test_duplikat_og_for_lang_dag_avvises_uten_delvis_import(self):
        self.endre("lagre", rad=okt(lett=1000))
        lagret, kopi = self.bok.sti.read_bytes(), self.bok.kopi.read_bytes()
        for ny_rad in (okt(), okt(okt=2, lett=500)):
            with self.subTest(rad=ny_rad):
                with self.assertRaises(ValueError):
                    self.endre("import", rader=[okt(dato="2026-12-14"), ny_rad])
                self.assertEqual(self.bok.sti.read_bytes(), lagret)
                self.assertEqual(self.bok.kopi.read_bytes(), kopi)

    def test_ekstern_endring_under_backup_bevares(self):
        self.endre("lagre", rad=okt())
        gammel = self.bok.sti.read_bytes()
        ekstern = dagbok.skriv_csv([lagret_rad(dato="2026-12-12", lett=35)])
        erstatt = dagbok.erstatt

        def endre_etter_backup(sti, data):
            erstatt(sti, data)
            if sti == self.bok.kopi:
                self.bok.sti.write_bytes(ekstern)

        with mock.patch.object(dagbok, "erstatt", side_effect=endre_etter_backup):
            with self.assertRaisesRegex(dagbok.Konflikt, "endret under lagring"):
                self.endre("lagre", rad=okt(okt=2))
        self.assertEqual(self.bok.sti.read_bytes(), ekstern)
        self.assertEqual(self.bok.kopi.read_bytes(), gammel)

    def test_ekstern_endring_under_tempfilskriving_bevares_uten_tempfillekkasje(self):
        self.endre("lagre", rad=okt())
        gammel = self.bok.sti.read_bytes()
        ekstern = dagbok.skriv_csv([lagret_rad(dato="2026-12-12", lett=35)])
        filer_for = set(self.bok.sti.parent.iterdir())
        fsync, antall = dagbok.os.fsync, 0

        def endre_under_hovedfilens_fsync(filnummer):
            nonlocal antall
            antall += 1
            fsync(filnummer)
            if antall == 2:  # Backupen er ferdig; hovedfilens tempfil er nå skrevet.
                self.bok.sti.write_bytes(ekstern)

        with mock.patch.object(dagbok.os, "fsync", side_effect=endre_under_hovedfilens_fsync):
            with self.assertRaisesRegex(dagbok.Konflikt, "endret under lagring"):
                self.endre("lagre", rad=okt(okt=2))
        self.assertEqual(antall, 2)
        self.assertEqual(self.bok.sti.read_bytes(), ekstern)
        self.assertEqual(self.bok.kopi.read_bytes(), gammel)
        self.assertEqual(set(self.bok.sti.parent.iterdir()), filer_for)


if __name__ == "__main__":
    unittest.main()
