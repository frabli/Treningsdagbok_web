"""Mobilpakker, eksplisitte konflikter og returkopi uten ekte brukerdata eller nettverk."""
import importlib.util
import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("mobil_test_dagbok", ROOT / "treningsdagbok.py")
dagbok = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dagbok)
ID1 = "058b67e5-71b1-48f3-af46-cc43139284f4"
ID2 = "374d1328-6a74-49b7-a1d4-e4f4f64202f2"
ID3 = "43336797-1ab2-45ef-8202-df297e5b7c63"


def rad(ident=ID1, **endringer):
    verdi = {"dato": "2026-12-14", "okt": 1, "aktivitet": "Svømming", "lett": 30,
             "vaer": "Snø; vind", "temperatur": -4.5, "notat": "Æøå\nMobiløkt", **endringer}
    return dict(dagbok.kontroller(verdi), id=ident)


def pakke(*rader):
    return {"format": "treningsdagbok.iphone", "versjon": 1, "rader": list(rader)}


class MobilFormatTest(unittest.TestCase):
    def test_utf8_roundtrip_bevarer_uuid_vaer_null_og_bare_snapshotfelter(self):
        original = rad(temperatur=0)
        data = dagbok.skriv_mobil([{**original, "privat": "skal ikke eksporteres"}])
        self.assertIn("Æøå".encode("utf-8"), data)
        self.assertEqual(dagbok.les_mobil(data), pakke(original))
        self.assertEqual(dagbok.les_mobil(b"\xef\xbb\xbf" + data), pakke(original))
        self.assertNotIn("privat", data.decode("utf-8"))
        self.assertEqual(dagbok.les_mobil(pakke({**original, "id": ID1.upper()})), pakke(original))

    def test_tom_pakke_er_gyldig_uten_slettebetydning(self):
        self.assertEqual(dagbok.les_mobil(pakke()), pakke())
        self.assertEqual(dagbok.forhandsvis(json.dumps(pakke()), [rad()])["uendret"], 0)

    def test_ugyldige_pakker_uuid_og_rader_avvises(self):
        feilpakker = [None, [], {}, {**pakke(), "versjon": True}, {**pakke(), "versjon": 2},
                      {**pakke(), "format": "annen.app"}, {**pakke(), "rader": {}},
                      {**pakke(), "ekstra": 1}, pakke(None), pakke({}),
                      pakke({**rad(), "id": None}), pakke({**rad(), "id": "ikke-uuid"}),
                      pakke({**rad(), "ukjent": "felt"}), pakke({**rad(), "temperatur": 1000}),
                      pakke({**rad(), "notat": ["ikke tekst"]}), pakke({**rad(), "tid": 99}),
                      pakke({**rad(), "intensitet": "Hardt"}),
                      pakke(rad(), {**rad(), "id": ID1.upper()})]
        for data in feilpakker:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    dagbok.les_mobil(data)
        with self.assertRaises(ValueError):
            dagbok.les_mobil('{"format":"annen","format":"treningsdagbok.iphone","versjon":1,"rader":[]}')

    def test_preview_skiller_nye_identiske_idkonflikter_og_datokonflikter(self):
        eksisterende = rad()
        ny = rad(ID2, dato="2026-12-15")
        kollisjon = rad(ID3)
        resultat = dagbok.forhandsvis(json.dumps(pakke(eksisterende, ny, kollisjon)), [eksisterende])
        self.assertTrue(resultat["mobil"])
        self.assertEqual(resultat["rader"], [ny])
        self.assertEqual(resultat["uendret"], 1)
        self.assertEqual(resultat["konflikter"], [])
        self.assertEqual(len(resultat["avvist"]), 1)
        endret = rad(lett=60, temperatur=0)
        resultat = dagbok.forhandsvis(pakke(endret), [eksisterende])
        self.assertEqual(resultat["pakke"], pakke(endret))
        self.assertEqual(resultat["konflikter"], [{"id": ID1, "gammel": eksisterende, "ny": endret}])


class MobilImportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="mobil-import-test-")
        self.addCleanup(temp.cleanup)
        self.mappe = Path(temp.name)
        self.bok = dagbok.Dagbok(self.mappe)

    def importer(self, data, **valg):
        return self.bok.endre("import", {"versjon": self.bok.hent()[2], "mobil": data, **valg})

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.mappe.iterdir() if p.is_file()}

    def test_nye_og_valgte_oppdateringer_bevarer_id_og_forrige_backup(self):
        original = rad()
        tom = self.bok.sti.read_bytes()
        self.assertEqual(self.importer(pakke(original))[0], [original])
        self.assertEqual(self.bok.kopi.read_bytes(), tom)
        forrige = self.bok.sti.read_bytes()
        endret, ny = rad(lett=45, temperatur=0), rad(ID2, dato="2026-12-15")
        resultat, _ = self.importer(pakke(endret, ny), erstatt=[ID1])
        self.assertEqual({r["id"] for r in resultat}, {ID1, ID2})
        self.assertEqual(self.bok.hent()[1], [endret, ny])
        self.assertEqual(self.bok.kopi.read_bytes(), forrige)

    def test_uvalgt_endring_og_gjentatt_eksport_er_noop_uten_nye_backups(self):
        self.importer(pakke(rad()))
        original, versjon = self.bok.hent()[1:]
        for data in (pakke(rad(lett=60)), pakke(rad()), pakke()):
            with self.subTest(data=data):
                forrige = self.snapshot()
                self.assertEqual(self.importer(data), (original, versjon))
                self.assertEqual(self.snapshot(), forrige)

    def test_ny_økt_importeres_mens_uvalgt_idkonflikt_beholdes(self):
        self.importer(pakke(rad()))
        ny = rad(ID2, dato="2026-12-15")
        self.importer(pakke(rad(lett=60), ny))
        self.assertEqual(self.bok.hent()[1], [rad(), ny])

    def test_annen_id_i_samme_dato_og_oktnummer_blir_ikke_overskrevet(self):
        self.importer(pakke(rad()))
        forrige = self.snapshot()
        self.importer(pakke(rad(ID2)))
        self.assertEqual(self.snapshot(), forrige)
        self.assertEqual(self.bok.hent()[1], [rad()])

    def test_valg_maa_vaere_unike_uuid_fra_naavaerende_konflikter(self):
        self.importer(pakke(rad()))
        for valg in (ID1, [ID2], [ID1, ID1], ["feil"], [None]):
            with self.subTest(valg=valg):
                forrige = self.snapshot()
                with self.assertRaises(ValueError):
                    self.importer(pakke(rad(lett=60)), erstatt=valg)
                self.assertEqual(self.snapshot(), forrige)

    def test_batchfeil_eller_ugyldig_pakke_skriver_ingen_delvise_endringer(self):
        self.importer(pakke(rad(lett=1000)))
        for data in (pakke(rad(ID2, dato="2026-12-15"), rad(ID3, okt=2, lett=500)),
                     pakke(rad(ID2, dato="2026-12-15"), {**rad(ID3), "temperatur": 1000})):
            with self.subTest(data=data):
                forrige = self.snapshot()
                with self.assertRaises(ValueError):
                    self.importer(data)
                self.assertEqual(self.snapshot(), forrige)

    def test_foreldet_versjon_og_fersk_omvurdering_av_preview(self):
        foreslaatt = pakke(rad())
        dagbok.forhandsvis(foreslaatt, [])
        gammel_versjon = self.bok.hent()[2]
        self.importer(pakke(rad(ID2)))
        forrige = self.snapshot()
        with self.assertRaises(dagbok.Konflikt):
            self.bok.endre("import", {"versjon": gammel_versjon, "mobil": foreslaatt})
        self.importer(foreslaatt)  # Ny hash gjør ikke den gamle forhåndsvisningen gyldig.
        self.assertEqual(self.snapshot(), forrige)
        self.assertEqual(self.bok.hent()[1], [rad(ID2)])

    def test_vanlig_csvimport_fortsetter_aa_opprette_nye_ider(self):
        rader, _ = self.bok.endre("import", {"versjon": self.bok.hent()[2], "rader": [rad()]})
        self.assertEqual(len(rader), 1)
        self.assertNotEqual(rader[0]["id"], ID1)

    def test_mobil_get_har_samme_auth_og_tilbyr_bare_portabel_pakke(self):
        self.importer(pakke(rad()))
        for godkjent in (False, True):
            with self.subTest(godkjent=godkjent):
                handler = object.__new__(dagbok.LokalApp)
                handler.server = SimpleNamespace(vert="127.0.0.1:43210", tilgangskode="hemmelig", bok=self.bok)
                handler.path, handler.command, handler.request_version = "/mobil", "GET", "HTTP/1.1"
                handler.requestline = "GET /mobil HTTP/1.1"
                handler.headers = Message()
                handler.headers["Host"] = handler.server.vert
                if godkjent:
                    handler.headers["X-Dagbok"] = "hemmelig"
                handler.wfile = io.BytesIO()
                handler.do_GET()
                header, body = handler.wfile.getvalue().split(b"\r\n\r\n", 1)
                if godkjent:
                    self.assertIn(b"200 OK", header)
                    self.assertIn(b'attachment; filename="treningsdagbok-iphone.json"', header)
                    self.assertEqual(dagbok.les_mobil(body), pakke(rad()))
                    self.assertNotIn(str(self.mappe).encode(), body)
                else:
                    self.assertIn(b"403 Forbidden", header)


if __name__ == "__main__":
    unittest.main()
