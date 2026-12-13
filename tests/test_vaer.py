"""Vær, temperatur og kompatibilitet med dagbøker skrevet før de nye feltene."""
import csv
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("vaer_test_dagbok", ROOT / "treningsdagbok.py")
dagbok = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dagbok)

# Ekte tidligere 19-kolonners format, uavhengig av produksjonskodens konstanter.
GAMMEL_CSV = (
    "Dato;Sted;Økt;Bevegelsesform;Aktivitetstid (min);Snittpuls;Makspuls;Intensitet;"
    "Lett (min);Moderat (min);Hardt (min);Max/distanse (min);Distanse (km);"
    "Kroppsvekt (kg);Dagsform (1–5);Sekk/pulk (kg);Høydemeter;Notat;ID\r\n"
    "2026-12-13;Marka;1;Terrengløp;45;130;160;Lett;45;0;0;0;8,5;80,25;4;12,5;300;"
    "Gammelt notat med æøå;058b67e5-71b1-48f3-af46-cc43139284f4\r\n"
).encode("utf-8-sig")
GAMMEL_RAD = {
    "dato": "2026-12-13", "sted": "Marka", "okt": 1, "aktivitet": "Terrengløp",
    "tid": 45, "snitt": 130, "topp": 160, "intensitet": "Lett", "lett": 45,
    "moderat": 0, "hardt": 0, "maks": 0, "km": 8.5, "vekt": 80.25, "form": 4,
    "last": 12.5, "hoyde": 300, "notat": "Gammelt notat med æøå",
    "id": "058b67e5-71b1-48f3-af46-cc43139284f4", "vaer": "", "temperatur": None,
}


def okt(**endringer):
    return {"dato": "2026-12-14", "okt": 1, "aktivitet": "Svømming", "lett": 30,
            **endringer}


class VaerValideringTest(unittest.TestCase):
    def test_svømming_er_lagt_til_uten_aa_flytte_eksisterende_aktiviteter(self):
        gamle = ("Styrke vekter", "Styrke kroppsvekt", "Terrengløp", "Gateløp", "Romaskin",
                 "Padlemaskin", "Stakeergometer", "Kombiøkt", "Padling vann", "Sykkel",
                 "Ergometersykkel", "Langrenn", "Tur-ski", "Gange med sekk", "Ekspedisjon")
        self.assertEqual(dagbok.AKTIVITETER, gamle + ("Svømming",))
        self.assertEqual(dagbok.kontroller(okt())["aktivitet"], "Svømming")

    def test_temperatur_tillater_minus_null_komma_og_grenseverdier(self):
        for inn, forventet in (("-100", -100), ("-4,5", -4.5), ("0", 0), (0, 0),
                               ("12.3", 12.3), ("100", 100), (None, None), ("", None)):
            with self.subTest(inn=inn):
                self.assertEqual(dagbok.kontroller(okt(temperatur=inn))["temperatur"], forventet)

    def test_temperatur_avviser_ugyldige_tall_og_flere_desimaler(self):
        for verdi in ("-100,1", "100.1", "1,23", "NaN", "Infinity", "varmt", float("nan")):
            with self.subTest(verdi=verdi):
                with self.assertRaisesRegex(ValueError, "Temperatur"):
                    dagbok.kontroller(okt(temperatur=verdi))

    def test_vaer_er_valgfri_fritekst_med_lengdegrense(self):
        self.assertEqual(dagbok.kontroller(okt())["vaer"], "")
        self.assertEqual(dagbok.kontroller(okt(vaer="  Sol og vind  "))["vaer"], "Sol og vind")
        self.assertEqual(dagbok.kontroller(okt(vaer="æ" * 120))["vaer"], "æ" * 120)
        for verdi in ("x" * 121, "Sol\x00"):
            with self.subTest(verdi=repr(verdi)):
                with self.assertRaises(ValueError):
                    dagbok.kontroller(okt(vaer=verdi))


class VaerCsvTest(unittest.TestCase):
    def test_gammel_hardkodet_csv_leses_uten_tap_av_felt(self):
        self.assertEqual(dagbok.les_csv(GAMMEL_CSV), [GAMMEL_RAD])
        tekst = GAMMEL_CSV.decode("utf-8-sig")
        sitert = io.StringIO(newline="")
        csv.writer(sitert, delimiter=";", quoting=csv.QUOTE_ALL).writerows(
            csv.reader(io.StringIO(tekst, newline=""), delimiter=";"))
        for data in (tekst, "\ufeff" + sitert.getvalue()):
            with self.subTest(sitert=data.startswith('\ufeff"')):
                resultat = dagbok.forhandsvis(data, [])
                self.assertFalse(resultat["gammel"])
                self.assertEqual(resultat["rader"], [GAMMEL_RAD])

    def test_bare_eksakt_gammel_eller_ny_header_godtas(self):
        tekst = GAMMEL_CSV.decode("utf-8-sig")
        for feil in (tekst.replace("Dato;Sted;", "Sted;Dato;", 1),
                     tekst.replace(";Notat;ID", ";Vær;Notat;ID", 1)):
            with self.subTest(overskrift=feil.splitlines()[0]):
                with self.assertRaisesRegex(ValueError, "Kolonnene"):
                    dagbok.les_csv(feil.encode("utf-8"))

    def test_nye_felt_roundtrip_og_formelbeskyttelse(self):
        for temperatur in (-4.5, 0, 23.1, None):
            for vaer in ("Sol; litt vind\nRegn senere", "=1+1", "+vind", "-snø", "@sky", "'Sol"):
                with self.subTest(temperatur=temperatur, vaer=vaer):
                    rad = {**dagbok.kontroller(okt(vaer=vaer, temperatur=temperatur)),
                           "id": GAMMEL_RAD["id"]}
                    data = dagbok.skriv_csv([rad])
                    felt = next(csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
                    if vaer.startswith(("=", "+", "-", "@", "'")):
                        self.assertEqual(felt["Vær"], "'" + vaer)
                    if temperatur == -4.5:
                        self.assertEqual(felt["Temperatur (°C)"], "-4,5")
                    self.assertEqual(dagbok.les_csv(data), [rad])

    def test_skriv_csv_taeler_tidligere_validerte_rader_uten_nye_felt(self):
        gammel = {k: v for k, v in GAMMEL_RAD.items() if k not in ("vaer", "temperatur")}
        self.assertEqual(dagbok.les_csv(dagbok.skriv_csv([gammel])), [GAMMEL_RAD])

    def test_legacy_import_bevarer_vaer_temperatur_og_svømming_aliaser(self):
        for aktivitet in ("swim", "swimming", "svømming"):
            for vaerfelt, tempfelt in (("weather", "temperature_c"), ("vaer", "temperatur")):
                with self.subTest(aktivitet=aktivitet, vaerfelt=vaerfelt):
                    fil = io.StringIO(newline="")
                    skriver = csv.writer(fil, delimiter=",")
                    skriver.writerow(["date", "duration_min", "session_no", "activity", "intensity",
                                      vaerfelt, tempfelt])
                    skriver.writerow(["2026-12-14", 30, 1, aktivitet, "easy", "Sol; vind", "-4,5"])
                    resultat = dagbok.forhandsvis(fil.getvalue(), [])
                    self.assertEqual(resultat["avvist"], [])
                    self.assertEqual(resultat["rader"][0]["aktivitet"], "Svømming")
                    self.assertEqual(resultat["rader"][0]["vaer"], "Sol; vind")
                    self.assertEqual(resultat["rader"][0]["temperatur"], -4.5)

    def test_legacy_import_uten_ekstrafelt_og_med_numerisk_null(self):
        gammel = {"date": "2026-12-14", "duration_min": "30", "session_no": "1",
                  "activity": "swim", "intensity": "easy"}
        self.assertEqual(dagbok.gammel_rad(gammel)["vaer"], "")
        self.assertIsNone(dagbok.gammel_rad(gammel)["temperatur"])
        self.assertEqual(dagbok.gammel_rad({**gammel, "temperature_c": 0})["temperatur"], 0)


class VaerLagringTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="vaer-data-test-")
        self.addCleanup(temp.cleanup)
        self.mappe = Path(temp.name)
        (self.mappe / "okter.csv").write_bytes(GAMMEL_CSV)
        (self.mappe / "okter_forrige.csv").write_bytes(GAMMEL_CSV)

    def test_oppstart_lesing_og_importpreview_skriver_ikke_om_gamle_filer(self):
        bok = dagbok.Dagbok(self.mappe)
        self.assertEqual(bok.hent()[1], [GAMMEL_RAD])
        dagbok.forhandsvis(GAMMEL_CSV.decode("utf-8-sig"), [])
        self.assertEqual(bok.sti.read_bytes(), GAMMEL_CSV)
        self.assertEqual(bok.kopi.read_bytes(), GAMMEL_CSV)

    def test_forste_lagring_oppgraderer_og_crud_bevarer_gamle_og_nye_felt(self):
        bok = dagbok.Dagbok(self.mappe)
        rader, versjon = bok.endre("lagre", {"versjon": bok.hent()[2],
                                             "rad": okt(vaer="Sol", temperatur=0)})
        self.assertEqual(bok.kopi.read_bytes(), GAMMEL_CSV)
        self.assertEqual(len(next(csv.reader(io.StringIO(bok.sti.read_text(encoding="utf-8-sig")),
                                            delimiter=";"))), 21)
        self.assertEqual(next(r for r in rader if r["id"] == GAMMEL_RAD["id"]), GAMMEL_RAD)
        ny = next(r for r in rader if r["dato"] == "2026-12-14")
        self.assertEqual(ny["temperatur"], 0)

        rader, versjon = bok.endre("lagre", {"versjon": versjon, "id": ny["id"],
                                             "rad": {**ny, "vaer": "Snø", "temperatur": "-4,5"}})
        oppdatert = next(r for r in rader if r["id"] == ny["id"])
        self.assertEqual(oppdatert["vaer"], "Snø")
        self.assertEqual(oppdatert["temperatur"], -4.5)
        preview = dagbok.forhandsvis(bok.sti.read_text(encoding="utf-8-sig"), [])
        self.assertEqual(preview["rader"], bok.hent()[1])

        maal = dagbok.Dagbok(self.mappe / "importert")
        importerte, _ = maal.endre("import", {"versjon": maal.hent()[2], "rader": preview["rader"]})
        self.assertEqual([{k: v for k, v in r.items() if k != "id"} for r in importerte],
                         [{k: v for k, v in r.items() if k != "id"} for r in preview["rader"]])

        rader, _ = bok.endre("slett", {"versjon": versjon, "id": GAMMEL_RAD["id"]})
        self.assertEqual(rader, [oppdatert])
        self.assertEqual(bok.hent()[1], [oppdatert])


if __name__ == "__main__":
    unittest.main()
