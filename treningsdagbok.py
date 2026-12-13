#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Treningsdagbok • Python 3.9 eller nyere, uten tilleggspakker.

Start     python3 treningsdagbok.py
Prøv      python3 treningsdagbok.py --demo

Data ligger i ~/Treningsdagbok/okter.csv. Bruk --mappe for en annen mappe.
Lukk med Ctrl+C i terminalen. Du kan også avslutte fra menyen «CSV-fil».
"""
import argparse
import configparser
import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AKTIVITETER = (
    "Styrke vekter", "Styrke kroppsvekt", "Terrengløp", "Gateløp",
    "Romaskin", "Padlemaskin", "Stakeergometer", "Kombiøkt",
    "Padling vann", "Sykkel", "Ergometersykkel", "Langrenn", "Tur-ski",
    "Gange med sekk", "Ekspedisjon", "Svømming",
)
SONER = ("Lett", "Moderat", "Hardt", "Max/distanse")
MINUTTER = ("lett", "moderat", "hardt", "maks")
# Interne feltnavn og tilsvarende overskrifter i regnearket.
KOLONNER = {
    "dato": "Dato", "sted": "Sted", "okt": "Økt", "aktivitet": "Bevegelsesform",
    "tid": "Aktivitetstid (min)", "snitt": "Snittpuls", "topp": "Makspuls",
    "intensitet": "Intensitet", "lett": "Lett (min)", "moderat": "Moderat (min)",
    "hardt": "Hardt (min)", "maks": "Max/distanse (min)", "km": "Distanse (km)",
    "vekt": "Kroppsvekt (kg)", "form": "Dagsform (1–5)", "last": "Sekk/pulk (kg)",
    "hoyde": "Høydemeter", "vaer": "Vær", "temperatur": "Temperatur (°C)",
    "notat": "Notat", "id": "ID",
}
# Les tidligere CSV-filer uten å skrive dem om før brukeren lagrer en endring.
GAMLE_KOLONNER = (
    "Dato", "Sted", "Økt", "Bevegelsesform", "Aktivitetstid (min)", "Snittpuls", "Makspuls",
    "Intensitet", "Lett (min)", "Moderat (min)", "Hardt (min)", "Max/distanse (min)",
    "Distanse (km)", "Kroppsvekt (kg)", "Dagsform (1–5)", "Sekk/pulk (kg)", "Høydemeter",
    "Notat", "ID",
)
MAKS_FIL = 12 * 1024 * 1024


class Konflikt(ValueError):
    """Noen har redigert data etter at siden ble åpnet."""


def tall(verdi, navn, maks, desimaler=0, minst=0):
    if verdi is None or str(verdi).strip() == "":
        if minst > 0:
            raise ValueError(f"Fyll ut {navn.lower()}.")
        return None
    try:
        x = Decimal(str(verdi).strip().replace(",", "."))
        if not x.is_finite() or x < minst or x > maks or x != round(x, desimaler):
            raise ValueError
    except (InvalidOperation, ValueError, OverflowError):
        krav = f"inntil {desimaler} desimaler" if desimaler else "heltall"
        raise ValueError(f"{navn} må være mellom {minst} og {maks} ({krav}).") from None
    return float(x) if desimaler else int(x)


def tekst(verdi, grense):
    s = str(verdi or "").strip()
    if len(s) > grense or "\x00" in s:
        raise ValueError(f"Ugyldig tekst. Maksimum er {grense} tegn.")
    return s


def kontroller(rad):
    """Beregn alltid totaler på nytt fra de fire minuttsøylene."""
    if not isinstance(rad, dict):
        raise ValueError("Mangler øktdata.")
    try:
        dag = date.fromisoformat(str(rad.get("dato", "")))
        if not 1900 <= dag.year <= 9998:
            raise ValueError
    except ValueError:
        raise ValueError("Kontroller datoen (år 1900–9998).") from None
    aktivitet = rad.get("aktivitet")
    if aktivitet not in AKTIVITETER:
        raise ValueError("Velg en bevegelsesform.")
    ny = dict(dato=dag.isoformat(), aktivitet=aktivitet, sted=tekst(rad.get("sted"), 120),
              okt=tall(rad.get("okt"), "Økt", 3, minst=1), notat=tekst(rad.get("notat"), 2000),
              vaer=tekst(rad.get("vaer"), 120),
              temperatur=tall(rad.get("temperatur"), KOLONNER["temperatur"], 100, 1, minst=-100))
    for felt in MINUTTER:
        ny[felt] = tall(rad.get(felt), KOLONNER[felt], 1440) or 0
    ny["tid"] = sum(ny[f] for f in MINUTTER)
    if not 1 <= ny["tid"] <= 1440:
        raise ValueError("Aktivitetstiden må være mellom 1 og 1 440 minutter.")
    brukt = [navn for felt, navn in zip(MINUTTER, SONER) if ny[felt]]
    ny["intensitet"] = brukt[0] if len(brukt) == 1 else "Fordelt"
    for felt, maks, presisjon in (("snitt", 300, 0), ("topp", 300, 0), ("km", 9999, 3),
                                   ("vekt", 700, 2), ("form", 5, 0), ("last", 1000, 2),
                                   ("hoyde", 99999, 0)):
        ny[felt] = tall(rad.get(felt), KOLONNER[felt], maks, presisjon)
        if felt in ("snitt", "topp", "vekt", "form") and ny[felt] == 0:
            raise ValueError(f"{KOLONNER[felt]} må være større enn null eller stå tomt.")
    if ny["snitt"] and ny["topp"] and ny["snitt"] > ny["topp"]:
        raise ValueError("Snittpulsen kan ikke være høyere enn makspulsen.")
    return ny


def sjekk_dager(rader):
    opptatt, summer = set(), {}
    for rad in rader:
        dag, nr = rad["dato"], rad["okt"]
        if (dag, nr) in opptatt:
            raise ValueError(f"Økt {nr} er allerede registrert {dag}. Velg et annet øktnummer.")
        opptatt.add((dag, nr))
        summer[dag] = summer.get(dag, 0) + rad["tid"]
        if summer[dag] > 1440:
            raise ValueError(f"Øktene {dag} er til sammen lengre enn ett døgn.")


def celle(x):
    if x is None:
        return ""
    if isinstance(x, float):
        return format(x, ".3f").rstrip("0").rstrip(".").replace(".", ",")
    # Unngå regnearkformler i fritekst. En innledende apostrof dobles.
    if isinstance(x, str) and x.startswith(("=", "+", "-", "@", "'")):
        return "'" + x
    return str(x)


def skriv_csv(rader):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(KOLONNER.values())
    for rad in sorted(rader, key=lambda r: (r["dato"], r["okt"])):
        felter = {"vaer": "", "temperatur": None, **rad}
        writer.writerow([celle(felter[f]) for f in KOLONNER])
    return buf.getvalue().encode("utf-8-sig")


def les_csv(data):
    fil = io.StringIO(data.decode("utf-8-sig"), newline="")
    leser = csv.DictReader(fil, delimiter=";", strict=True)
    if tuple(leser.fieldnames or ()) not in (tuple(KOLONNER.values()), GAMLE_KOLONNER):
        raise ValueError("Kolonnene i okter.csv er endret. Sjekk overskriftene og skilletegnet (semikolon).")
    rader, kjente = [], set()
    for r in leser:
        try:
            if None in r or None in r.values():
                raise ValueError("Feil antall kolonner.")
            felter = {f: r.get(navn, "") for f, navn in KOLONNER.items()}
            for felt in ("sted", "notat", "vaer"):
                if felter[felt].startswith(("'=", "'+", "'-", "'@", "''")):
                    felter[felt] = felter[felt][1:]
            ny = kontroller(felter)
            if ny["tid"] != tall(felter["tid"], "Aktivitetstid", 1440, minst=1):
                raise ValueError("Aktivitetstid stemmer ikke med intensitetsminuttene.")
            if ny["intensitet"] != felter["intensitet"]:
                raise ValueError("Intensitet stemmer ikke med intensitetsminuttene.")
            ident = str(uuid.UUID(felter["id"]))
            if ident in kjente:
                raise ValueError("To rader har samme ID.")
            kjente.add(ident)
            rader.append(dict(ny, id=ident))
        except ValueError as feil:
            raise ValueError(f"Linje {leser.line_num} i CSV-filen – {feil}") from feil
    sjekk_dager(rader)
    return rader


def mobil_id(verdi):
    if not isinstance(verdi, str):
        raise ValueError("Mobiløkten mangler en gyldig UUID.")
    try:
        return str(uuid.UUID(verdi))
    except ValueError:
        raise ValueError("Mobiløkten mangler en gyldig UUID.") from None


def les_mobil(innhold):
    """Valider en mobilpakke og normaliser feltene uten å endre øktenes ID-er."""
    def unike_felter(par):
        resultat = {}
        for navn, verdi in par:
            if navn in resultat:
                raise ValueError("Mobilfilen inneholder et gjentatt JSON-felt.")
            resultat[navn] = verdi
        return resultat

    if isinstance(innhold, bytes):
        innhold = innhold.decode("utf-8-sig")
    if isinstance(innhold, str):
        innhold = json.loads(innhold.lstrip("\ufeff"), object_pairs_hook=unike_felter)
    if (not isinstance(innhold, dict) or set(innhold) != {"format", "versjon", "rader"}
            or innhold.get("format") != "treningsdagbok.iphone"
            or type(innhold.get("versjon")) is not int or innhold["versjon"] != 1
            or not isinstance(innhold.get("rader"), list)):
        raise ValueError("Ukjent mobilfil. Forventet treningsdagbok.iphone, versjon 1.")
    rader, kjente = [], set()
    for nr, rad in enumerate(innhold["rader"], 1):
        try:
            if not isinstance(rad, dict) or set(rad) - set(KOLONNER):
                raise ValueError("Økten inneholder ukjente felter.")
            ident = mobil_id(rad.get("id"))
            if ident in kjente:
                raise ValueError("To mobiløkter har samme ID.")
            for felt in ("dato", "aktivitet", "sted", "vaer", "notat", "intensitet"):
                if rad.get(felt) is not None and not isinstance(rad[felt], str):
                    raise ValueError(f"{KOLONNER[felt]} må være tekst.")
            ny = kontroller(rad)
            if "tid" in rad and ny["tid"] != tall(rad["tid"], "Aktivitetstid", 1440, minst=1):
                raise ValueError("Aktivitetstid stemmer ikke med intensitetsminuttene.")
            if "intensitet" in rad and ny["intensitet"] != rad["intensitet"]:
                raise ValueError("Intensitet stemmer ikke med intensitetsminuttene.")
            kjente.add(ident)
            rader.append(dict(ny, id=ident))
        except ValueError as feil:
            raise ValueError(f"Mobiløkt {nr} – {feil}") from feil
    return dict(format="treningsdagbok.iphone", versjon=1, rader=rader)


def skriv_mobil(rader):
    pakke = dict(format="treningsdagbok.iphone", versjon=1,
                 rader=[dict(kontroller(r), id=r["id"]) for r in rader])
    return json.dumps(les_mobil(pakke), ensure_ascii=False).encode("utf-8")


def forhandsvis_mobil(innhold, registrert):
    pakke = les_mobil(innhold)
    kjente = {r["id"]: dict(kontroller(r), id=r["id"]) for r in registrert}
    opptatt = {(r["dato"], r["okt"]): r["id"] for r in registrert}
    nye, konflikter, avvist, uendret = [], [], [], 0
    for rad in pakke["rader"]:
        ident, nokkel = rad["id"], (rad["dato"], rad["okt"])
        if kjente.get(ident) == rad:
            uendret += 1
        elif nokkel in opptatt and opptatt[nokkel] != ident:
            avvist.append(f'{rad["dato"]}, økt {rad["okt"]} tilhører en annen ID. Ingen overskriving.')
        elif ident in kjente:
            konflikter.append(dict(id=ident, gammel=kjente[ident], ny=rad))
        else:
            nye.append(rad)
            opptatt[nokkel] = ident
    return dict(mobil=True, pakke=pakke, rader=nye, konflikter=konflikter,
                uendret=uendret, avvist=avvist, gammel=False)


def erstatt(sti, data, forventet=None):
    """Skriv til midlertidig fil i samme mappe. Bytt først når alt er lagret."""
    with tempfile.NamedTemporaryFile(dir=str(sti.parent), delete=False) as fil:
        ny = Path(fil.name)
        try:
            fil.write(data)
            fil.flush()
            os.fsync(fil.fileno())
        except BaseException:
            fil.close()
            ny.unlink(missing_ok=True)
            raise
    try:
        if forventet is not None and sti.read_bytes() != forventet:
            raise Konflikt("CSV-filen ble endret under lagring. Last inn siden på nytt.")
        os.replace(ny, sti)
    finally:
        ny.unlink(missing_ok=True)


class Dagbok:
    def __init__(self, mappe):
        mappe.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.sti = mappe / "okter.csv"
        self.kopi = mappe / "okter_forrige.csv"
        self.mutex = threading.Lock()
        with self.laas():
            if not self.sti.exists():
                if self.kopi.exists():
                    raise ValueError("okter.csv mangler. Sjekk okter_forrige.csv før du starter.")
                erstatt(self.sti, skriv_csv([]))

    @contextmanager
    def laas(self):
        with self.mutex, self.sti.with_suffix(".lock").open("a+b") as fil:
            if os.name == "nt":
                import msvcrt
                fil.seek(0)
                msvcrt.locking(fil.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fil, fcntl.LOCK_EX)
            yield  # operativsystemet frigjør låsen når filen lukkes

    def hent(self):
        raw = self.sti.read_bytes()
        return raw, les_csv(raw), hashlib.sha256(raw).hexdigest()

    def endre(self, metode, data):
        with self.laas():
            gammel, rader, versjon = self.hent()
            if data.get("versjon") != versjon:
                raise Konflikt("Filen er endret i et annet vindu. Last siden på nytt før du fortsetter.")
            ident = data.get("id")
            if ident:
                if ident not in {r["id"] for r in rader} or metode == "import":
                    raise ValueError("Ukjent økt.")
                rader = [r for r in rader if r["id"] != ident]
            if metode == "lagre":
                rader.append(dict(kontroller(data.get("rad")), id=ident or str(uuid.uuid4())))
            elif metode == "import":
                if "mobil" in data:
                    if not isinstance(data["mobil"], dict):
                        raise ValueError("Mangler mobilpakken.")
                    forslag = forhandsvis_mobil(data["mobil"], rader)
                    valg = data.get("erstatt", [])
                    if not isinstance(valg, list):
                        raise ValueError("Velg hvilke mobiløkter som skal erstatte PC-versjonen.")
                    valgte = {mobil_id(v) for v in valg}
                    mulige = {k["id"] for k in forslag["konflikter"]}
                    if len(valgte) != len(valg) or not valgte.issubset(mulige):
                        raise ValueError("Ugyldig valg av økter som skal erstattes. Forhåndsvis filen på nytt.")
                    nye = forslag["rader"] + [k["ny"] for k in forslag["konflikter"] if k["id"] in valgte]
                    if not nye:
                        return rader, versjon
                    rader = [r for r in rader if r["id"] not in valgte] + nye
                else:
                    if not isinstance(data.get("rader"), list) or not data["rader"]:
                        raise ValueError("Det er ingen nye økter å importere.")
                    for rad in data["rader"]:
                        rader.append(dict(kontroller(rad), id=str(uuid.uuid4())))
            elif metode != "slett" or not ident:
                raise ValueError("Ukjent endring.")
            sjekk_dager(rader)
            ny = skriv_csv(rader)
            if self.sti.read_bytes() != gammel:
                raise Konflikt("CSV-filen ble endret under lagring. Last inn siden på nytt.")
            erstatt(self.kopi, gammel)
            # Regneark følger ikke fillåsen. Oppdag også endringer under kopieringen.
            # Helt samtidige lagringer fra eksterne programmer må fortsatt unngås.
            if self.sti.read_bytes() != gammel:
                raise Konflikt("CSV-filen ble endret under lagring. Last inn siden på nytt.")
            erstatt(self.sti, ny, forventet=gammel)
            return rader, hashlib.sha256(ny).hexdigest()


def gammel_rad(r):
    """Foreslå bare bevegelsesform når det gamle navnet eller underlaget er tydelig."""
    def lest(*felter):
        for felt in felter:
            verdi = r.get(felt)
            if verdi is not None and str(verdi).strip():
                return str(verdi).strip()
        return ""

    aktivitet = lest("activity", "activity_code")
    underlag = lest("surface", "surface_code")
    if not aktivitet:
        raise ValueError("Mangler aktivitet.")
    gruppe = " · ".join(filter(None, [aktivitet, underlag]))
    a, u = aktivitet.casefold(), underlag.casefold()
    forslag = next((n for n in AKTIVITETER if n.casefold() == a), "")
    if a in ("løp", "run", "løping"):
        if u in ("terreng", "trail"):
            forslag = "Terrengløp"
        if u in ("vei", "veg", "road", "asfalt", "gate"):
            forslag = "Gateløp"
    if a in ("padling", "paddle"):
        forslag = {"vann": "Padling vann", "water": "Padling vann",
                   "padlemaskin": "Padlemaskin"}.get(u, "")
    if a in ("roing", "row") and u in ("c2", "romaskin", "concept2"):
        forslag = "Romaskin"
    if a in ("sykkel", "bike"):
        forslag = "Ergometersykkel" if u in ("ergometersykkel", "inne") else "Sykkel"
    if a in ("swim", "swimming", "svømming"):
        forslag = "Svømming"
    intens = lest("intensity", "intensity_code").casefold()
    koder = [("easy", "rolig", "lett"), ("moderate", "moderat"), ("hard", "hardt"),
             ("race", "konkurranse", "max/distanse", "maks")]
    felt = next((k for valg in (intens, lest("intensity_code").casefold())
                 for k, navn in zip(MINUTTER, koder) if valg in navn), None)
    if not felt:
        raise ValueError("Ukjent intensitet: " + intens)
    form = lest("form", "form_code").casefold()
    verdi = {"bad": 1, "dårlig": 1, "ok": 3, "good": 4, "god": 4}.get(form)
    ekstra = ["Fra trainlog: " + gruppe]
    if form and not verdi:
        ekstra.append("Dagsform: " + form)
    if lest("quality", "quality_code"):
        ekstra.append("Kvalitet: " + lest("quality", "quality_code"))
    rad = dict(dato=lest("date"), sted=lest("place"), okt=lest("session_no"),
               aktivitet=forslag or AKTIVITETER[0], km=lest("distance_km"), form=verdi,
               vaer=lest("weather", "vaer"), temperatur=lest("temperature_c", "temperatur"),
               notat="\n".join(filter(None, [lest("comment"), " · ".join(ekstra)])))
    rad[felt] = lest("duration_min")
    return dict(kontroller(rad), aktivitet=forslag, gruppe=gruppe)


def forhandsvis(innhold, registrert):
    if isinstance(innhold, dict):
        return forhandsvis_mobil(innhold, registrert)
    if not isinstance(innhold, str):
        raise ValueError("Velg en CSV-fil eller mobilfil.")
    innhold = innhold.lstrip("\ufeff")
    if not innhold.strip():
        raise ValueError("Filen er tom.")
    if innhold.lstrip().startswith(("{", "[")):
        return forhandsvis_mobil(innhold, registrert)
    kilde, gamle = None, True
    for sep in (";", ","):
        kandidat = csv.DictReader(io.StringIO(innhold, newline=""), delimiter=sep, strict=True)
        try:
            overskrifter = kandidat.fieldnames or []
        except csv.Error:
            continue  # Feil skilletegn kan gjøre en sitert overskrift ugyldig.
        if sep == ";" and tuple(overskrifter) in (tuple(KOLONNER.values()), GAMLE_KOLONNER):
            kilde, gamle = les_csv(innhold.encode("utf-8")), False
            break
        if {"date", "duration_min", "session_no"}.issubset(overskrifter):
            kilde = kandidat
            break
    if kilde is None:
        raise ValueError("Ukjent CSV-format. Velg training_log.csv fra trainlog eller okter.csv fra denne appen.")
    opptatt = {(r["dato"], r["okt"]) for r in registrert}
    nye, avvist = [], []
    for nr, r in enumerate(kilde, 2):
        try:
            if gamle and (None in r or None in r.values()):
                raise ValueError("Feil antall kolonner.")
            rad = gammel_rad(r) if gamle else r
            nokkel = rad["dato"], rad["okt"]
            if nokkel in opptatt:
                raise ValueError(f'{rad["dato"]}, økt {rad["okt"]} finnes allerede.')
            opptatt.add(nokkel)
            nye.append(rad)
        except ValueError as feil:
            avvist.append(f"Rad {nr} – {feil}")
    return dict(rader=nye, avvist=avvist, gammel=gamle)


class LokalApp(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def svar(self, innhold, status=200, type_="application/json; charset=utf-8", filnavn=None):
        if not isinstance(innhold, bytes):
            innhold = json.dumps(innhold, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(innhold)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; img-src data:; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if filnavn:
            self.send_header("Content-Disposition", f'attachment; filename="{filnavn}"')
        elif type_.startswith("text/csv"):
            self.send_header("Content-Disposition", 'attachment; filename="okter.csv"')
        self.end_headers()
        self.wfile.write(innhold)

    def tilgang(self):
        vert = self.headers.get("Host")
        return (vert == self.server.vert and self.headers.get("Origin", "http://" + vert)
                == "http://" + vert and self.headers.get("X-Dagbok") == self.server.tilgangskode)

    def do_GET(self):
        if self.headers.get("Host") != self.server.vert:
            return self.svar({}, 403)
        if self.path == "/":
            return self.svar(HTML.encode("utf-8"), type_="text/html; charset=utf-8")
        if not self.tilgang():
            return self.svar({}, 403)
        try:
            raw, rader, versjon = self.server.bok.hent()
            if self.path == "/csv":
                return self.svar(raw, type_="text/csv; charset=utf-8")
            if self.path == "/mobil":
                return self.svar(skriv_mobil(rader), filnavn="treningsdagbok-iphone.json")
            if self.path == "/data":
                return self.svar(dict(rader=rader, versjon=versjon, aktiviteter=AKTIVITETER,
                                      soner=SONER, sti=str(self.server.bok.sti), demo=self.server.demo))
            self.svar({}, 404)
        except (OSError, ValueError, csv.Error) as feil:
            self.svar(dict(feil=f"Kunne ikke lese dagboka. {feil}"), 400)

    def do_POST(self):
        if not self.tilgang() or self.headers.get_content_type() != "application/json":
            return self.svar({}, 403)
        try:
            lengde = int(self.headers.get("Content-Length", 0))
            if not 0 < lengde <= MAKS_FIL:
                raise ValueError("Meldingen er tom eller større enn 12 MB.")
            data = json.loads(self.rfile.read(lengde).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Ugyldig melding.")
            if self.path == "/stopp":
                self.svar({})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path == "/les":
                return self.svar(forhandsvis(data.get("fil"), self.server.bok.hent()[1]))
            if self.path not in ("/lagre", "/slett", "/import"):
                return self.svar({}, 404)
            rader, versjon = self.server.bok.endre(self.path[1:], data)
            self.svar(dict(rader=rader, versjon=versjon))
        except Konflikt as feil:
            self.svar(dict(feil=str(feil)), 409)
        except (ValueError, TypeError, csv.Error, RecursionError) as feil:
            self.svar(dict(feil=str(feil)), 400)
        except OSError as feil:
            self.svar(dict(feil=f"Lagring mislyktes. Sjekk filtilgang og ledig plass. {feil}"), 500)


def eksempel(bok):
    mandag = date.today() - timedelta(days=date.today().weekday())
    rader = []
    def legg(d, a, sted, tid, km, puls, form, **flere):
        rader.append(dict(dato=(mandag+timedelta(days=d)).isoformat(), okt=1,
                          aktivitet=AKTIVITETER[a], sted=sted, km=km, snitt=puls, form=form,
                          **dict(zip(MINUTTER, tid)), **flere))
    legg(0, 4, "Hjemme", [30, 15, 0, 0], 10, 131, 4)
    legg(1, 2, "Fredrikstadmarka", [25, 16, 24, 0], 11.4, 145, 5, notat="6 × 4 min i motbakke")
    legg(3, 0, "Treningssenteret", [0, 50, 0, 0], None, None, 4)
    legg(4, 6, "Hjemme", [20, 12, 0, 8], 8.2, 141, 3)
    legg(5, 13, "Gressvikmarka", [98, 22, 0, 0], 9.6, 120, 4, last=12, hoyde=265)
    legg(6, 4, "Hjemme", [30, 15, 0, 0], 9.8, 133, 4)
    for i, tid in enumerate([290, 185, 240, 160, 205, 260, 220, 170, 150, 205, 160], 1):
        legg(-7*i, 2, "Marka", [40, 15, 15, 0], 11, 143, 4)
        legg(-7*i+3, 4, "Hjemme", [20, 20, 0, 0], 8, 138, 3)
        legg(-7*i+5, 13, "Marka", [tid-140, 30, 0, 0], 12, 120, 4, last=10)
    bok.endre("import", dict(rader=rader, versjon=bok.hent()[2]))


def aapne_nettleser(adresse):
    """Åpne en nettleser også når HTTP ved en feil er knyttet til et annet program."""
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", adresse], check=True, timeout=15)
        return
    if not sys.platform.startswith("linux"):
        if not webbrowser.open(adresse, new=2):
            raise RuntimeError("Kunne ikke åpne en nettleser.")
        return

    ugyldig_standard = False
    try:
        resultat = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"], check=True,
            capture_output=True, text=True, timeout=3,
        )
        navn = resultat.stdout.strip()
        if navn.endswith(".desktop") and Path(navn).name == navn:
            hjem = Path.home() / ".local" / "share"
            datahjem = Path(os.environ.get("XDG_DATA_HOME") or hjem)
            mapper = [datahjem if datahjem.is_absolute() else hjem]
            datamapper = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
            mapper += [Path(p) for p in datamapper.split(":") if Path(p).is_absolute()]
            for mappe in mapper:
                fil = mappe / "applications" / navn
                if not fil.is_file():
                    continue
                konfig = configparser.ConfigParser(interpolation=None, strict=False)
                with fil.open(encoding="utf-8") as inn:
                    konfig.read_file(inn)
                oppforing = konfig["Desktop Entry"]
                kategorier = {x.strip() for x in oppforing.get("Categories", "").split(";")}
                typer = {x.strip() for x in oppforing.get("MimeType", "").split(";")}
                ugyldig_standard = not (
                    "WebBrowser" in kategorier or
                    typer.intersection({"x-scheme-handler/http", "x-scheme-handler/https"})
                )
                break
    except (OSError, subprocess.SubprocessError, configparser.Error, UnicodeError, KeyError):
        pass  # Ukjent standardoppsett: prøv skrivebordets vanlige åpner først.

    if not ugyldig_standard:
        try:
            subprocess.run(["xdg-open", adresse], check=True, timeout=15,
                           capture_output=True, text=True)
            return
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass

    # Velg bare en faktisk nettleser. Globale standardprogrammer endres ikke.
    for navn in ("firefox", "chromium", "chromium-browser", "google-chrome",
                 "google-chrome-stable", "microsoft-edge", "microsoft-edge-stable"):
        program = shutil.which(navn)
        if not program:
            continue
        try:
            prosess = subprocess.Popen([program, adresse], close_fds=True, start_new_session=True)
            try:
                status = prosess.wait(timeout=5)
            except subprocess.TimeoutExpired:
                return  # En nystartet nettleser fortsetter å kjøre.
            if status == 0:
                return
        except OSError:
            continue
    raise RuntimeError("Kunne ikke åpne en nettleser. Installer Firefox, Chrome eller Edge, "
                       "eller velg en nettleser som standard for nettlenker.")


def start(mappe, demo, uten_nettleser):
    bok = Dagbok(mappe)
    if demo:
        eksempel(bok)
    with ThreadingHTTPServer(("127.0.0.1", 0), LokalApp) as app:
        app.bok, app.demo = bok, demo
        app.vert = f"127.0.0.1:{app.server_port}"
        app.tilgangskode = secrets.token_urlsafe(32)
        adresse = f"http://{app.vert}/#{app.tilgangskode}"
        print("\nTreningsdagbok" + (" • DEMO, alt slettes ved avslutning" if demo else ""))
        print(f"Data: {bok.sti}\nÅpne: {adresse}\nAvslutt med Ctrl+C.\n", flush=True)
        if not uten_nettleser:
            threading.Thread(target=aapne_nettleser, args=(adresse,), daemon=True).start()
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description="Treningsdagbok på egen maskin")
    parser.add_argument("--mappe", type=Path, default=Path.home()/"Treningsdagbok",
                        help="Mappe for CSV-filene")
    parser.add_argument("--demo", action="store_true", help="Midlertidig dagbok med eksempeløkter")
    parser.add_argument("--uten-nettleser", action="store_true", help="Skriv ut adressen uten å åpne siden")
    args = parser.parse_args()
    try:
        if args.demo:
            with tempfile.TemporaryDirectory() as d:
                start(Path(d), True, args.uten_nettleser)
        else:
            start(args.mappe.expanduser().resolve(), False, args.uten_nettleser)
    except (OSError, ValueError, csv.Error) as feil:
        sys.exit(f"Kunne ikke starte dagboka. {feil}")


# Alt grensesnittet ligger i samme fil. Nettleseren kontakter bare den lokale Python-prosessen.
HTML = r'''<!doctype html>
<html lang="nb">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#123e37">
<title>Treningsdagbok</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 36 36'%3E%3Crect width='36' height='36' rx='10' fill='%23123934'/%3E%3Cpath d='M4 21h7l5-12 5 17 4-9h7' fill='none' stroke='%23cefa80' stroke-width='3'/%3E%3C/svg%3E">
<style>
:root{--bg:#f4f6f5;--ink:#142f2d;--muted:#5d706e;--line:#dfe6e3;--pine:#0e493f;--lime:#d5fa8b;--a:#259877;--b:#5583cf;--c:#eea23f;--d:#d65c61;--soft:#e7f2ec;--shadow:0 2px 4px #1d443605;--r:18px}
*{box-sizing:border-box}
body{margin:0;font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;background:var(--bg);color:var(--ink);font-variant-numeric:tabular-nums}
button,input,select,textarea{font:inherit;color:inherit}
button,.btn{border:1px solid transparent;background:none;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:40px;font-weight:600;font-size:14px;white-space:nowrap;border-radius:10px;padding:8px 15px;transition:background .14s,border-color .14s}
button:hover,.btn:hover{background:#edf3ef}button:disabled{opacity:.45;cursor:default}
:focus-visible{outline:3px solid #80bdac;outline-offset:2px}
svg{display:block;flex-shrink:0}h1,h2,h3,p{margin:0}h1{font-size:34px;line-height:1.15;letter-spacing:-1.3px}h2{font-size:19px;line-height:1.25;letter-spacing:-.5px}h3{font-size:16px;letter-spacing:-.25px}
small,.small{font-size:13px;color:var(--muted)}.sub{color:var(--muted);margin-top:5px;font-size:15px}.quiet{color:var(--muted)}.row,.between{display:flex;align-items:center;gap:10px}.between{justify-content:space-between}
[hidden]{display:none!important}
.primary{background:var(--pine);color:white;border-color:var(--pine)}.primary:hover{background:#166253}.outline{background:white;border:1px solid #d7e0dc;box-shadow:var(--shadow)}.outline:hover{background:#f7faf8;border-color:#a6bfb6}.square{width:39px;padding:0}.wrap{width:min(1152px,92%);margin:0 auto}
header{background:white;border-bottom:1px solid var(--line)}
.top{min-height:78px;display:grid;grid-template-columns:1fr auto 1fr;gap:20px;align-items:center}
.brand{display:flex;gap:11px;align-items:center;font-size:21px;font-weight:730;letter-spacing:-.8px}
.mark{width:38px;height:38px;background:#123e37;color:var(--lime);display:grid;place-items:center;border-radius:12px}
nav{display:flex;align-self:stretch;gap:22px}nav button{position:relative;border-radius:0;color:var(--muted);padding:0 5px;min-height:46px}
nav button[aria-current=page]{color:var(--pine)}nav button[aria-current=page]:after{position:absolute;bottom:-1px;left:0;right:0;content:"";height:3px;border-radius:2px;background:#177762}nav button:hover{background:#f7faf8}
.actions{justify-self:end}.actions .primary{padding-inline:18px}
main{padding:30px 0 48px}.pagehead{margin-bottom:21px;min-height:62px}.datebar{display:flex;gap:9px;align-items:center}
.datepick{position:relative}.datepick input{position:absolute;opacity:0;inset:0;width:100%;height:100%;cursor:pointer;padding:0}.datepick input::-webkit-calendar-picker-indicator{position:absolute;inset:0;width:100%;height:100%;margin:0;cursor:pointer}
.datepick:focus-within{outline:3px solid #80bdac}
.pager{display:flex;align-items:center;border:1px solid #d7e0dc;border-radius:10px;box-shadow:var(--shadow);background:white;padding:2px}
.pager button{min-height:34px;border-radius:7px;padding:5px 12px}.pager button:first-child,.pager button:last-child{padding:5px 9px}
.hero{border-radius:var(--r);background:linear-gradient(109deg,#103f38,#115346);position:relative;isolation:isolate;overflow:hidden;color:white;display:grid;grid-template-columns:1.2fr 1fr 1fr 1fr;padding:28px 0;box-shadow:0 3px 6px #133f3909}
.terrain{position:absolute;width:55%;height:100%;right:0;top:0;z-index:-1;pointer-events:none}
.stat{padding:0 clamp(18px,3vw,40px)}.stat+.stat{border-left:1px solid #ffffff2c}
.stat p{display:flex;align-items:center;gap:8px;color:#dcece6;font-size:14px;font-weight:500}
.stat svg{color:var(--lime)}.stat strong{display:block;margin-top:11px;font-size:36px;line-height:1.08;letter-spacing:-1.25px;font-weight:600;white-space:nowrap}.unit{font-size:.61em;letter-spacing:-.45px;font-weight:500}.stat:first-of-type strong{color:var(--lime)}
.panels{display:grid;grid-template-columns:1.32fr 1fr;gap:18px;margin:18px 0}
.card{background:white;border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--shadow);min-width:0}
.pad{padding:23px 26px}.cardhead{min-height:26px;gap:8px}.cardhead .quiet{font-size:13px}
.chart{display:flex;position:relative;height:182px;margin:26px 0 1px;padding-left:39px;isolation:isolate}
.axis{position:absolute;left:0;top:0;right:0;bottom:34px;z-index:-1;color:#697e7a;font-size:12px}
.tick{position:absolute;display:flex;align-items:center;left:0;right:0;transform:translateY(50%);gap:9px}.tick span{width:30px;text-align:right}.tick i{height:0;flex:1;border-top:1px dashed #dfe6e3}.tick:first-child i{border-top-style:solid}
.column{display:flex;flex:1;min-width:0;flex-direction:column;gap:0;padding:0 1px;justify-content:end;align-items:center;border:0;position:relative;border-radius:5px;font-weight:500;color:var(--muted)}
.column:hover,.column:focus-visible{background:#1787640a}.column:hover .label{color:var(--pine)}
.column .label{height:34px;display:flex;align-items:end;padding-bottom:1px;font-size:13px}
.column.today .label{color:#11604e;font-weight:700;text-decoration:underline;text-underline-offset:5px}
.track{height:calc(100% - 34px);width:51%;max-width:44px;display:flex;flex-direction:column;justify-content:end}
.stack{width:100%;min-height:3px;border-radius:6px 6px 2px 2px;display:flex;flex-direction:column-reverse;overflow:hidden;background:#e6eeea}
.stack i+i{border-bottom:1px solid #ffffffa0}
.tip{display:none;position:absolute;bottom:calc(100% + 6px);background:#103c35;color:white;box-shadow:0 3px 10px #082a2320;border-radius:7px;padding:5px 8px;font-size:12px;z-index:1}
.column:hover .tip,.column:focus-visible .tip{display:block}
.ringrow{display:flex;align-items:center;justify-content:space-between;gap:7%;min-height:204px;padding-top:16px}
.ring{display:grid;place-items:center;position:relative;width:41%;max-width:165px;aspect-ratio:1;border-radius:100%;background:#e9eeec}
.ring div{display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:50%;background:white;position:absolute;inset:13%}
.ring b{font-size:clamp(17px,1.65vw,23px);letter-spacing:-.7px;line-height:1.3}.ring small{font-size:12px}
.legend{flex:1;min-width:0}.legend div{display:grid;align-items:center;grid-template-columns:auto 1fr auto;gap:9px;white-space:nowrap;font-size:14px;min-height:39px}
.legend div+div{border-top:1px solid #edf1ef}.dot{display:inline-block;flex-shrink:0;width:10px;height:10px;border-radius:50%}
.legend b{font-size:14px;font-weight:600}
.tabletop{padding:20px 26px 15px}.counter{font-size:13px;font-weight:600;padding:2px 9px;background:#ecf2ef;border-radius:20px;color:#48615a}
.link{font-size:14px;color:#146b59;padding:5px 2px;min-height:32px}.link:hover{background:none;text-decoration:underline}
table{border-collapse:collapse;width:100%;font-size:14px;text-align:left}
th,td{padding:14px 12px;border-top:1px solid #e7edea;white-space:nowrap}th:first-child,td:first-child{padding-left:26px}th:last-child,td:last-child{padding-right:26px;text-align:right}
th{background:#f8faf9;font-weight:550;color:#5a6d68;font-size:13px;padding-block:10px}
td strong{font-weight:600}.editrow{cursor:pointer}.editrow:hover{background:#f7faf8}.editrow:last-child td:first-child{border-bottom-left-radius:var(--r)}.editrow:last-child td:last-child{border-bottom-right-radius:var(--r)}
.pencil{color:#5b746c;min-height:32px;width:32px;padding:3px}
.sport{display:flex;align-items:center;gap:11px;white-space:normal;line-height:1.35}
.sporticon{flex-shrink:0;display:grid;place-items:center;width:36px;height:36px;border-radius:11px;background:#e6f4ec;color:#19725e}
.sporticon.s1{background:#eef0fb;color:#5261a1}.sporticon.s2{background:#e6f1fc;color:#3c70a0}.sporticon.s3{background:#f9f1df;color:#946819}
.sport small{display:block;margin-top:2px}.conditions{max-width:260px;overflow-wrap:anywhere}.place{white-space:normal;overflow-wrap:anywhere;max-width:180px}
.zone{display:inline-flex;align-items:center;gap:7px;white-space:nowrap}.mix{display:inline-flex;gap:2px;align-items:end}.mix i{width:4px;border-radius:2px}
.blank{text-align:center;padding:14px 15px 30px}.blank h3{margin-block:8px 5px}.blank button{margin-top:15px}
.blankicon{margin:auto;width:43px;height:43px;display:grid;place-items:center;border-radius:14px;color:var(--pine);background:var(--soft)}
.foot{display:flex;align-items:center;justify-content:center;gap:6px;font-size:12px;color:#647a72;margin-top:22px}
.filters{display:flex;gap:12px;align-items:end;margin-bottom:18px;flex-wrap:wrap}.filters label{flex:1;min-width:150px}.filters label:first-child{flex:1.5}.filters .outline{height:43px}
.totals{display:flex;gap:22px;flex-wrap:wrap;padding:0 26px 16px;color:var(--muted);font-size:14px}.totals b{color:var(--ink)}
.activitylist{margin-top:14px}.activitylist>div{display:grid;grid-template-columns:minmax(120px,1fr) minmax(50px,1.1fr) auto;gap:16px;align-items:center;border-top:1px solid var(--line);padding:13px 0;font-size:14px}
.meter{display:flex;background:#e7efec;height:10px;border-radius:12px;overflow:hidden}.meter i{height:100%}
#status{background:#fff1d5;padding:8px;text-align:center;font-size:14px;font-weight:600}
dialog{color:var(--ink);padding:0;border:0;border-radius:20px;background:white;width:min(678px,95vw);max-width:none;max-height:94vh;max-height:94dvh;box-shadow:0 24px 80px #051b1b35}
dialog::backdrop{background:#0d26275c;backdrop-filter:blur(3px)}body:has(dialog[open]){overflow:hidden}
.dialogtitle{padding:18px 25px;border-bottom:1px solid var(--line);background:white;position:sticky;top:0;z-index:2}
.dialogtitle h2{font-size:23px;letter-spacing:-.7px}.dialogtitle button{color:var(--muted);min-height:34px}
.inside{padding:20px 26px 22px}.grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:16px 14px}
label,.field{display:block;font-size:14px;font-weight:600;min-width:0}label small{font-weight:400}
input,select,textarea{display:block;width:100%;font-weight:400;font-size:15px;min-width:0;background:white;border:1px solid #cdd9d4;border-radius:9px;padding:9px 11px;height:43px;margin-top:6px}
input:disabled{background:#edf5f1;opacity:1;color:#16493d}input::placeholder,textarea::placeholder{color:#7b8c88;opacity:1}input:focus,select:focus,textarea:focus{outline:2px solid #a9d4c6;outline-offset:1px;border-color:#297c69}
textarea{height:63px;resize:vertical}
.g12{grid-column:span 12}.g8{grid-column:span 8}.g6{grid-column:span 6}.g4{grid-column:span 4}.g3{grid-column:span 3}
.segments{display:flex;gap:6px;margin-top:6px}.segments button{flex:1;border:1px solid #d1ddd8;padding:7px 6px;font-weight:500;min-height:42px;gap:7px}
.segments button[aria-pressed=true]{background:#e7f5ee;border-color:#18705c;color:#075b49;box-shadow:inset 0 0 0 .5px #18705c;font-weight:650}
.zonearea{grid-column:span 12;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:15px 0 17px}
.check{display:inline-flex;align-items:center;gap:7px;font-weight:500;font-size:14px;cursor:pointer}.check input{width:17px;height:17px;margin:0;accent-color:var(--pine)}
.split{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0 0}
.split label{font-size:13px}.split .dot{margin-right:5px}.split input{text-align:center}
.hint{color:var(--muted);font-size:13px;font-weight:400;margin-top:7px}
.sum{background:#eef6f1;border-radius:10px;padding:10px 12px;display:flex;align-items:center;gap:12px;justify-content:space-between;margin-top:10px;font-size:14px}
.sum .meter{width:46%}summary{cursor:pointer;font-weight:600;font-size:14px}
.dialogfoot{padding:15px 26px;display:flex;align-items:center;gap:9px;background:#fbfcfb;border-top:1px solid var(--line);position:sticky;bottom:0;z-index:2}
.spacer{flex:1}.danger{color:#ae3036}.danger:hover{background:#ffeded}.danger.primary{background:#af333a;color:white;border-color:#af333a}
.error{color:#9f252b;background:#ffeded;padding:10px 14px;border-radius:10px;font-size:14px;overflow-wrap:anywhere;margin-top:14px}
.error:empty{display:none}.dialogfoot .error{margin:0;flex:0 0 100%}.dialogfoot{flex-wrap:wrap}
dialog.compact{width:min(520px,94vw)}.path{display:block;white-space:normal;overflow-wrap:anywhere;padding:12px 14px;background:#f1f5f3;border-radius:9px;font-size:14px;margin:10px 0}
.line{border:0;border-top:1px solid var(--line);margin:20px 0}.inside p+p,.inside p+button{margin-top:12px}
#importlist{max-height:200px;overflow:auto;margin:14px 0;font-size:13px}
#importlist div{display:flex;justify-content:space-between;gap:8px;padding:7px 0;border-top:1px solid var(--line);flex-wrap:wrap}
#mapping label{margin-top:12px;overflow-wrap:anywhere}#skip{max-height:135px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
.importconflict{border:1px solid var(--line);border-radius:10px;padding:12px;margin-top:12px}.importconflict details{margin-top:8px}.importchanges{white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow:auto;font-size:13px;margin-top:8px}
#toast{position:fixed;bottom:25px;left:50%;transform:translateX(-50%);background:#133d36;color:white;border-radius:12px;box-shadow:0 6px 25px #133d3626;z-index:10;padding:13px 22px;max-width:90%;width:max-content;font-size:14px}
#daylist button{width:100%;white-space:normal;text-align:left;justify-content:space-between;border-bottom:1px solid var(--line);padding:14px 6px;border-radius:0}
@media(max-width:1020px){
.wrap{width:94%}.top{gap:12px}.brand{font-size:19px}nav{gap:12px}.actions{gap:6px}.actions button{padding:8px 10px}.pad{padding:20px}.ringrow{gap:5%}.legend div{font-size:13px;gap:6px}.legend b{font-size:13px}.panels{grid-template-columns:1.15fr 1fr;gap:14px}.stat strong{font-size:32px}td,th{padding-inline:8px}
}
@media(max-width:850px){
.top{grid-template-columns:1fr auto;grid-template-rows:62px 44px;gap:0}
nav{grid-area:2/1/3/3;gap:24px}nav button{min-height:43px}.panels{grid-template-columns:1fr 1fr}.ringrow{flex-direction:column;gap:10px}.ring{width:110px}.legend{width:100%}.legend div{min-height:30px}
.chart{height:239px}.place,.puls{display:none}td:first-child,th:first-child{padding-left:15px}td:last-child,th:last-child{padding-right:15px}.tabletop{padding-inline:20px}.stat{padding:0 18px}
}
@media(max-width:715px){
.wrap{width:92%}main{padding-top:21px}.panels{grid-template-columns:1fr;gap:13px;margin:13px 0}.chart{height:165px}.ringrow{flex-direction:row;gap:8%;min-height:0;padding-top:14px}.ring{width:40%;max-width:135px}.ring b{font-size:19px}.legend div{min-height:34px}
.hero{grid-template-columns:1fr 1fr;padding:18px 0;row-gap:19px}.stat:nth-of-type(3){border:0}.stat{padding:0 21px}.stat p{font-size:13px}.stat strong{font-size:28px;margin-top:7px}.terrain{width:81%}
h1{font-size:28px}.sub{font-size:14px}.pagehead{margin-bottom:17px;min-height:0}.datebar{gap:5px}.pager button{font-size:13px;padding-inline:7px}.pager button:first-child,.pager button:last-child{padding-inline:5px}.datepick{width:37px}.actions .outline{padding:0;width:38px}.actions span{display:none}.actions .primary{padding:8px 12px}
table,tbody{display:block}thead{display:none}tr.editrow{display:grid;grid-template-columns:1fr max-content max-content;gap:5px 10px;padding:12px 17px;border-top:1px solid var(--line);align-items:center}td,td:first-child,td:last-child{padding:0;border:0;font-size:13px}
td.when{grid-row:1;grid-column:1/3;color:var(--muted);font-size:12px}td.what{grid-row:2;grid-column:1/3;font-size:14px}td.duration{grid-area:2/3;text-align:right;font-size:15px}td.edit{grid-area:1/3;line-height:0}.pencil{min-height:22px;width:22px;padding:1px}
td.zonecell{grid-row:3;grid-column:1/3;padding-left:47px;color:var(--muted)}td.distance{grid-area:3/3;text-align:right;color:var(--muted)}.filters{gap:10px}.filters label{min-width:45%}
.dialogtitle{padding:13px 18px}.inside{padding:16px 18px}.grid{gap:13px 10px}.dialogfoot{padding:12px 16px}.dialogfoot button{padding-inline:11px}.segments button{font-size:13px;gap:4px}.g3{grid-column:span 6}.g4{grid-column:span 6}.g8{grid-column:span 6}.split{grid-template-columns:1fr 1fr}
}
@media(max-width:500px){
:root{--r:15px}.brand{font-size:17px;gap:7px}.mark{width:32px;height:32px;border-radius:10px}.actions .primary{padding:7px 10px;gap:5px}.actions button{min-height:36px}.top{grid-template-rows:58px 40px}
nav{justify-content:space-between;gap:3px}nav button{font-size:14px;padding:0 3px;min-height:38px}h1{font-size:25px}.sub{font-size:13px;white-space:nowrap}.pagehead{gap:6px}.datepick{display:none}
.card h2{font-size:17px}.pad{padding:17px}.tabletop{padding:15px 17px}.link{font-size:13px}.ringrow{gap:6%}.ring b{font-size:16px}.ring small{font-size:11px}.chart{padding-left:32px;height:155px}.tick{gap:5px}.tick span{width:26px}.track{width:59%}.column .label{font-size:12px}
.segments{display:grid;grid-template-columns:1fr 1fr}.segments button{min-height:36px}.g6.wide{grid-column:span 12}label,.field,.check{font-size:13px}input,select,textarea{font-size:16px;padding-inline:8px;height:41px}
#fActivity{font-size:14px}.fdate{grid-column:span 7}.fnum{grid-column:span 5}.dialogfoot .danger{padding-inline:4px}.dialogfoot button{font-size:13px}.legend div,.legend b{font-size:12px}.stat{padding:0 16px}
.activitylist>div{grid-template-columns:1fr auto;gap:6px}.activitylist .meter{grid-area:2/1/3/3}.totals{padding-inline:17px;gap:10px}
}
@media(max-width:370px){.brand{font-size:16px}.actions .primary{padding-inline:6px}.stat strong{font-size:24px}.pager button{padding-inline:4px;font-size:12px}.ringrow{gap:4%}.legend div{gap:4px}.legend b{font-size:12px}.ring b{font-size:14px}.sub{font-size:12px}}
</style>
</head>
<body>
<div id="status" hidden>Demoversjon · Eksempeløktene og endringene slettes når du avslutter.</div>
<header><div class="wrap top">
<div class="brand"><span class="mark" data-i="logo"></span>Treningsdagbok</div>
<nav aria-label="Hovedmeny"><button data-page="uke" aria-current="page">Ukeoversikt</button><button data-page="alle">Alle økter</button><button data-page="trend">Utvikling</button></nav>
<div class="actions row"><button class="outline" id="fileBtn" aria-label="CSV-fil og innstillinger"><i data-i="file"></i><span>CSV-fil</span></button><button class="primary" id="newBtn"><i data-i="plus"></i>Ny økt</button></div>
</div></header>
<main class="wrap" id="main"><p>Åpner dagboka …</p></main>
<div id="toast" role="status" hidden></div>

<dialog id="editor" aria-labelledby="editorTitle">
<form id="entry" autocomplete="off">
<div class="dialogtitle between"><h2 id="editorTitle">Ny økt</h2><button type="button" class="square" data-close aria-label="Lukk" data-i="x"></button></div>
<div class="inside grid">
<label class="g4 fdate">Dato<input id="fDate" type="date" min="1900-01-01" max="9998-12-31" required></label>
<div class="g4 fnum field">Økt<div class="segments" id="numbers" role="group" aria-label="Øktnummer"></div></div>
<label class="g4" id="timeField">Aktivitetstid <small id="timeUnit">(min)</small><input id="fTime" inputmode="numeric" placeholder="45 eller 1:30" required></label>
<label class="g6 wide">Bevegelsesform<select id="fActivity" required></select></label>
<label class="g6 wide">Sted<input id="fPlace" maxlength="120" placeholder="Hvor trente du?" list="places"><datalist id="places"></datalist></label>
<label class="g6">Vær <small>(valgfritt)</small><input id="fWeather" maxlength="120" placeholder="F.eks. sol og vind" list="weather"><datalist id="weather"><option value="Sol"><option value="Skyet"><option value="Regn"><option value="Snø"><option value="Tåke"><option value="Vind"><option value="Innendørs"></datalist></label>
<label class="g6">Temperatur <small>(°C, valgfritt)</small><input id="fTemperature" inputmode="decimal" placeholder="F.eks. -2,5"></label>
<div class="zonearea">
<div class="between"><strong class="field">Intensitet</strong><label class="check"><input type="checkbox" id="split">Fordel tiden</label></div>
<div class="segments" role="group" id="zones" aria-label="Intensitet"></div>
<div id="splitBox" hidden>
<p class="hint">Oppgi minutter per intensitet. Aktivitetstiden summeres automatisk.</p>
<div class="split" id="splitFields"></div><div class="sum"><span id="totalTime"></span><span class="meter" id="totalBar"></span></div>
</div>
</div>
<label class="g3">Distanse <small>(km)</small><input id="fKm" inputmode="decimal" placeholder="–"></label>
<label class="g3">Snittpuls <small>(bpm)</small><input id="fAvg" inputmode="numeric" placeholder="–"></label>
<label class="g3">Makspuls <small>(bpm)</small><input id="fMax" inputmode="numeric" placeholder="–"></label>
<label class="g3">Kroppsvekt <small>(kg)</small><input id="fWeight" inputmode="decimal" placeholder="–"></label>
<label class="g4">Dagsform<select id="fForm"><option value="">Ikke angitt</option><option value="1">1 · Dårlig</option><option value="2">2 · Under middels</option><option value="3">3 · Middels</option><option value="4">4 · God</option><option value="5">5 · Svært god</option></select></label>
<label class="g4" id="loadField"><span id="loadLabel">Sekk/pulk</span> <small>(kg)</small><input id="fLoad" inputmode="decimal" placeholder="–"></label>
<label class="g4">Høydemeter <small>(m)</small><input id="fUp" inputmode="numeric" placeholder="–"></label>
<label class="g12">Notat <small>(valgfritt)</small><textarea id="fNote" maxlength="2000" placeholder="Intervaller, øvelser eller hvordan økta kjentes …"></textarea></label>
</div>
<div class="dialogfoot">
<div id="formError" class="error" role="alert"></div>
<button type="button" id="remove" class="danger" hidden><i data-i="bin"></i>Slett</button><span class="spacer"></span>
<button type="button" data-close>Avbryt</button><button class="primary" type="submit" id="saveBtn">Lagre økt</button>
</div></form>
</dialog>

<dialog class="compact" id="dayDialog" aria-labelledby="dayTitle">
<div class="dialogtitle between"><h2 id="dayTitle"></h2><button class="square" data-close aria-label="Lukk" data-i="x"></button></div>
<div class="inside"><p class="quiet" id="dayStats"></p><div id="daylist"></div></div>
<div class="dialogfoot"><button class="primary" id="addDay"><i data-i="plus"></i>Ny økt denne dagen</button></div>
</dialog>
<dialog class="compact" id="confirmBox" aria-labelledby="confirmTitle">
<div class="dialogtitle between"><h2 id="confirmTitle">Slette økta?</h2></div>
<div class="inside"><p id="confirmText"></p></div>
<div class="dialogfoot"><span class="spacer"></span><button data-close>Avbryt</button><button id="doRemove" class="primary danger">Slett økt</button></div>
</dialog>
<dialog id="files" aria-labelledby="filesTitle">
<div class="dialogtitle between"><h2 id="filesTitle">Filer og iPhone</h2><button class="square" data-close aria-label="Lukk" data-i="x"></button></div>
<div class="inside">
<h3 id="localTitle">På denne maskinen</h3><code id="filepath" class="path"></code>
<p class="quiet">Den forrige versjonen ligger i samme mappe som <strong>okter_forrige.csv</strong>. Lagre en egen kopi hvis du vil ta vare på flere versjoner.</p>
<p class="quiet">Avslutt appen før du redigerer selve CSV-filen i et regneark. Da unngår du at to programmer lagrer over hverandres endringer.</p>
<button class="outline" id="download"><i data-i="down"></i>Last ned en kopi</button>
<button class="outline" id="downloadMobile"><i data-i="down"></i>Last ned iPhone-fil</button>
<p class="hint">Send iPhone-filen til telefonen med KDE Connect, og velg «Importer økter» i iPhone-appen. Fildeling overfører nye og endrede økter; slettinger gjøres på hver enhet.</p>
<hr class="line">
<h3>Importer økter</h3><p class="hint">Velg en øktfil fra iPhone, en tidligere <b>training_log.csv</b> eller en kopi av <b>okter.csv</b>. Du får se øktene før import. Endrede iPhone-økter erstatter bare PC-versjonen når du velger det nedenfor.</p>
<input id="csvFile" type="file" accept=".csv,.json,text/csv,application/json" aria-label="Velg øktfil fra iPhone eller CSV-fil">
<div id="preview" hidden>
<p id="importCount" style="margin-top:14px"></p>
<p class="hint" id="legacyHelp">Rolig blir Lett, og Konkurranse blir Max/distanse. Dårlig, Ok og God blir 1, 3 og 4. Kontroller bevegelsesformene før import.</p>
<div id="mapping"></div><div id="importlist"></div><div id="conflicts"></div>
<p id="skip" class="small"></p>
</div>
<div class="error" role="alert" id="fileError"></div>
</div>
<div class="dialogfoot"><button id="stop" class="danger">Avslutt appen</button><span class="spacer"></span><button data-close>Lukk</button><button class="primary" id="importBtn" hidden>Importer</button></div>
</dialog>
<script>
'use strict';
const $=id=>document.getElementById(id);
const icons={
logo:'<path d="M1 14h5l4-10 5 16 3.5-9H23" stroke-width="2.4"/>',
plus:'<path d="M5 12h14M12 5v14"/>',x:'<path d="m6 6 12 12M18 6 6 18"/>',
left:'<path d="m15 6-6 6 6 6"/>',right:'<path d="m9 6 6 6-6 6"/>',
arr:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
file:'<path d="M5 2h10l5 5v15H5Z M14 2v6h6 M8 12h9m-9 4h9m-6-4v7"/>',
cal:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18m-13 5h2m4 0h2"/>',
time:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
run:'<circle cx="15" cy="4" r="2"/><path d="m5 11 3-4 5 1 3.5 5H21M13 8l-3 6 5 2 1 6M10 14l-3 4H2"/>',
pulse:'<path d="M2 12h5l3-9 4 18 3-9h5"/>',
route:'<circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="6" r="2.5"/><path d="M7.5 18H17a3 3 0 0 0 0-6H7a3 3 0 0 1 0-6h9.5"/>',
bin:'<path d="M3 6h18M8 6V3h8v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
pen:'<path d="m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1Zm10-10 4 4"/>',
down:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
pc:'<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M9 20h6m-3-3v3"/>',
pack:'<path d="M5 21V10a7 7 0 0 1 14 0v11ZM9 4V2h6v2M5 12H3v6h2m14-6h2v6h-2M9 21v-7h6v7M9 10h6"/>',
bike:'<circle cx="5" cy="16" r="4"/><circle cx="19" cy="16" r="4"/><path d="m5 16 4-8h7l-4 8H5L9 8 8 5H6m13 11-4-13h3m-6 13L9 8"/>',
weight:'<path d="m7 14 7-7M3 12l9 9M2 15l7 7m3-19 9 9M15 2l7 7M3 18l3 3m12-18 3 3M5 14l-2 2m7 3-2 2M14 5l2-2m3 7 2-2"/>',
boat:'<circle cx="13" cy="4" r="1.8"/><path d="m9 14 2-6 6 3 3-2M3 14h18l-4 4H7Zm1-8 13 14M2 21l3-1 4 1 4-1 4 1 5-1"/>',
swim:'<circle cx="17" cy="4" r="2"/><path d="m3 13 5-5 5 3 3-3 4 3M8 8l4-4 3 1M2 17c2-2 3-2 5 0s3 2 5 0 3-2 5 0 3 2 5 0M2 21c2-2 3-2 5 0s3 2 5 0 3-2 5 0 3 2 5 0"/>',
ski:'<circle cx="15" cy="4" r="1.8"/><path d="m10 12 3-4 4 2 3-2m-10 4 5 2-4 5m-1-7-5 5M3 6l7 6m10-4-3 12M2 18l16 4 4-1"/>'
};
function icon(i,size=18){return '<svg aria-hidden="true" width="'+size+'" height="'+size+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+icons[i]+'</svg>'}
document.querySelectorAll('[data-i]').forEach(el=>el.innerHTML=icon(el.dataset.i,el.dataset.i==='logo'?27:18));
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key=location.hash.slice(1),fields=['lett','moderat','hardt','maks'],colors=['var(--a)','var(--b)','var(--c)','var(--d)'];
const months='januar februar mars april mai juni juli august september oktober november desember'.split(' ');
const weekDays='Man Tir Ons Tor Fre Lør Søn'.split(' ');
// Bruk lokal dato for i dag. Beregn kalenderdager i UTC for å unngå feil ved sommertid.
const pad=n=>String(n).padStart(2,'0');
function today(){let d=new Date();return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())}
function date(s){return new Date(s+'T12:00:00Z')}
function shift(s,d){let a=date(s);a.setUTCDate(a.getUTCDate()+d);return a.toISOString().split('T')[0]}
const dow=s=>(date(s).getUTCDay()+6)%7;
const monday=s=>shift(s,-dow(s));
function isoWeek(mon){let y=shift(mon,3).slice(0,4);return 1+Math.round((date(mon)-date(monday(y+'-01-04')))/604800000)}
function niceDate(s,long=false){let d=date(s);return d.getUTCDate()+'. '+(long?months[d.getUTCMonth()]:months[d.getUTCMonth()].slice(0,3)+'.')}
function span(s,e){
 const end=niceDate(e,true)+' '+e.slice(0,4);
 if(s.slice(0,7)===e.slice(0,7))return Number(s.slice(-2))+'.–'+end;
 return niceDate(s,true)+(s.slice(0,4)===e.slice(0,4)?'':' '+s.slice(0,4))+' – '+end
}
const num=n=>Number(n).toLocaleString('nb-NO',{maximumFractionDigits:3});
function time(n,styled=false){
 let h=Math.floor(n/60),m=n%60;
 const unit=x=>styled?'<span class="unit">'+x+'</span>':x;
 return (h?h+' '+unit('t'):'')+(h&&m?' ':'')+(m||!h?m+' '+unit('min'):'')
}
function minutes(v){v=String(v).trim();if(!v)return 0;if(/^\d+$/.test(v))return +v;
 if(/^\d{1,2}:[0-5]\d$/.test(v)){let [h,m]=v.split(':');return h*60+Number(m)}return NaN}
const sum=(rows,k)=>rows.reduce((s,r)=>s+Number(r[k]||0),0);
const totals=rows=>fields.map(k=>sum(rows,k));
const dot=i=>'<i class="dot" style="background:'+colors[i]+'"></i>';
const sorted=rows=>[...rows].sort((a,b)=>b.dato.localeCompare(a.dato)||a.okt-b.okt);
let book,week=monday(today()),page='uke',interval=8,editId=null,number=1,zone=0,tm,preview,shown=50;
let query={q:'',a:'',from:'',to:''};
let mutationPending=false;
async function api(path,body){
 let response;
 try{response=await fetch('/'+path,{method:body?'POST':'GET',headers:{'X-Dagbok':key,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined})}
 catch{throw Error('Ingen kontakt med dagboka. Kontroller at Python-programmet kjører.')}
 if((path==='csv'||path==='mobil')&&response.ok)return await response.blob();
 let result=await response.json();
 if(!response.ok)throw Error(result.feil||'Åpne hele lenken fra terminalen for å koble til dagboka.');
 return result
}
function toast(s){clearTimeout(tm);$('toast').textContent=s;$('toast').hidden=false;tm=setTimeout(()=>$('toast').hidden=true,3300)}
function options(s='Velg bevegelsesform'){return '<option value="">'+s+'</option>'+book.aktiviteter.map(n=>'<option>'+esc(n)+'</option>').join('')}
function within(start,end){return book.rader.filter(r=>r.dato>=start&&r.dato<=end)}
function sport(r){
 let i=book.aktiviteter.indexOf(r.aktivitet),k=r.aktivitet==='Svømming'?['swim',2]:i<2?['weight',1]:i<4?['run',0]:[4,5,8].includes(i)?['boat',2]:[9,10].includes(i)?['bike',0]:[6,11,12].includes(i)?['ski',2]:i>12?['pack',3]:['pulse',0];
 let load=r.last!=null?(i===13?'Sekk ':'Sekk/pulk ')+num(r.last)+' kg':'';
 let conditions=[r.vaer||'',r.temperatur!=null?num(r.temperatur)+' °C':''].filter(Boolean).join(' · ');
 return '<div class="sport"><span class="sporticon s'+k[1]+'">'+icon(k[0],21)+'</span><div><strong>'+esc(r.aktivitet)+'</strong>'+(load?'<small>'+load+'</small>':'')+(conditions?'<small class="conditions">'+esc(conditions)+'</small>':'')+'</div></div>'
}
// Ukeoversikt og diagrammer
function terrain(){
 let path='';
 for(let i=0;i<39;i++){
  let a=i*10-50,b=i*7-25;
  path+='<path d="M'+a+' 194 C'+(a+78)+' '+(98-i*2)+' '+(b+76)+' '+(182-i*3)+' '+(b+169)+' '+(104-i*2)+' S'+(b+240)+' '+(149-i*2.9)+' '+(b+318)+' '+(87-i*3.2)+' S'+(b+410)+' '+(104-i*3.1)+' '+(b+500)+' '+(62-i*3.6)+' S'+(b+556)+' '+(3-i*3.6)+' '+(b+640)+' '+(-28-i*3.6)+'"/>'
 }
 return '<svg class="terrain" aria-hidden="true" viewBox="0 0 600 150" preserveAspectRatio="none" fill="none" stroke="url(#fade)" stroke-width="1"><defs><linearGradient id="fade"><stop stop-color="#a8e2b2" stop-opacity="0"/><stop offset=".87" stop-color="#a8e2b2" stop-opacity=".27"/></linearGradient></defs>'+path+'</svg>'
}
function hero(rows){
 let days=new Set(rows.map(r=>r.dato)).size;
 let stats=[['time','Aktivitetstid',time(sum(rows,'tid'),true)],['pulse','Antall økter',rows.length],['route','Distanse',rows.some(r=>r.km!=null)?num(sum(rows,'km'))+' <span class="unit">km</span>':'– <span class="unit">km</span>'],['cal','Aktive dager',days+' <span class="unit">av 7</span>']];
 return '<section class="hero" aria-label="Ukesummer">'+terrain()+stats.map(a=>'<div class="stat"><p>'+icon(a[0],19)+a[1]+'</p><strong>'+a[2]+'</strong></div>').join('')+'</section>'
}
function bar(values,max){
 return values.map((n,i)=>n?'<i style="background:'+colors[i]+';width:'+(n/max*100)+'%"></i>':'').join('')
}
function donut(rows){
 let v=totals(rows),n=sum(rows,'tid'),prev=0;
 let stops=v.map((x,i)=>{if(!x)return '';let a=prev;prev+=100*x/n;return colors[i]+' '+a+'% '+prev+'%'}).filter(Boolean);
 return '<section class="card pad"><div class="between cardhead"><h2>Tid per intensitet</h2></div><div class="ringrow"><div class="ring" '+(n?'style="background:conic-gradient('+stops.join(',')+')"':'')+'><div><b>'+time(n)+'</b><small>Totalt</small></div></div><div class="legend">'+v.map((x,i)=>'<div title="'+(n?num(Math.round(1000*x/n)/10):0)+' %">'+dot(i)+'<span>'+book.soner[i]+'</span><b>'+time(x)+'</b></div>').join('')+'</div></div></section>'
}
function chart(data,trend=false){
 const high=Math.max(...data.map(a=>sum(a.rows,'tid')),trend?180:60);
 const step=[15,20,30,40,45,60,75,90,120,150,180,240,300,360,480,720,900,1200,1800,2400,3000,3600].find(n=>n*3>=high&&(!trend||n%60===0));
 let axis=Array.from({length:4},(_,i)=>'<div class="tick" style="bottom:'+i*100/3+'%"><span>'+i*step/(trend?60:1)+'</span><i></i></div>').join('');
 let cols=data.map(({rows,label,d})=>{
  let n=sum(rows,'tid'),v=totals(rows);
  let title=(trend?'Uke '+isoWeek(d):niceDate(d,true))+', '+time(n);
  return '<button class="column '+(d===today()?'today':'')+'" '+(trend?'data-week':'data-day')+'="'+d+'" aria-label="'+esc(title)+'"><span class="tip">'+time(n)+'</span><span class="track"><span class="stack" style="height:'+100*n/(step*3)+'%">'+v.map((x,i)=>x?'<i style="background:'+colors[i]+';height:'+100*x/n+'%"></i>':'').join('')+'</span></span><span class="label">'+label+'</span></button>'
 }).join('');
 return '<section class="card pad"><div class="between cardhead"><h2>'+(trend?'Aktivitet per uke':'Aktivitet per dag')+'</h2><span class="quiet">'+(trend?'Timer':'Minutter')+'</span></div><div class="chart"><div class="axis">'+axis+'</div>'+cols+'</div></section>'
}
function table(rows,all=false){
 let html='<section class="card"><div class="between tabletop"><div class="row"><h2>'+(all?'Økter':'Ukas økter')+'</h2><span class="counter">'+rows.length+'</span></div>'+(all?'':'<button class="link" data-page="alle">Se alle økter '+icon('arr',16)+'</button>')+'</div>';
 if(!rows.length){
  return html+'<div class="blank"><div class="blankicon">'+icon('cal',22)+'</div><h3>'+(all?'Ingen økter funnet':'Ingen økter denne uka')+'</h3><p class="quiet">'+(all?'Prøv et annet søk eller legg til en ny økt.':'Registrer en økt for å se tid og intensitet her.')+'</p><button data-new class="primary">'+icon('plus')+'Ny økt</button></div></section>'
 }
 if(all)html+='<div class="totals"><span>Tid <b>'+time(sum(rows,'tid'))+'</b></span><span>Distanse <b>'+(rows.some(r=>r.km!=null)?num(sum(rows,'km'))+' km':'–')+'</b></span>'+totals(rows).map((n,i)=>n?'<span>'+dot(i)+' '+book.soner[i]+' <b>'+time(n)+'</b></span>':'').join('')+'</div>';
 html+='<table><thead><tr><th>Dato</th><th>Bevegelsesform</th><th class="place">Sted</th><th>Tid</th><th>Intensitet</th><th>Distanse</th><th class="puls">Snittpuls</th><th aria-label="Rediger"></th></tr></thead><tbody>';
 html+=sorted(rows).slice(0,all?shown:21).map(r=>{
  const ix=book.soner.indexOf(r.intensitet);
  const mix=ix<0?'<span class="mix">'+fields.map((f,i)=>r[f]?'<i style="height:'+(6+i*3)+'px;background:'+colors[i]+'"></i>':'').join('')+'</span>':dot(ix);
  const title=fields.map((k,i)=>r[k]?book.soner[i]+' '+time(r[k]):'').filter(Boolean).join(' · ');
  return '<tr class="editrow" data-edit="'+r.id+'"><td class="when">'+(all?niceDate(r.dato)+' '+r.dato.slice(0,4):weekDays[dow(r.dato)]+' '+niceDate(r.dato))+' <small>· Økt '+r.okt+'</small></td><td class="what">'+sport(r)+'</td><td class="place">'+(esc(r.sted)||'–')+'</td><td class="duration"><strong>'+time(r.tid)+'</strong></td><td class="zonecell"><span title="'+esc(title)+'" class="zone">'+mix+esc(r.intensitet)+'</span></td><td class="distance">'+(r.km!=null?num(r.km)+' km':'–')+'</td><td class="puls">'+(r.snitt||'–')+'</td><td class="edit"><button class="pencil" aria-label="Rediger '+esc(r.aktivitet)+' '+r.dato+' økt '+r.okt+'">'+icon('pen',17)+'</button></td></tr>'
 }).join('');
 return html+'</tbody></table>'+(all&&rows.length>shown?'<div style="text-align:center;padding:16px"><button id="more" class="outline">Vis flere</button></div>':'')+'</section>'
}
function controls(){
 return '<div class="datebar"><div class="pager"><button id="prev" aria-label="Forrige uke">'+icon('left')+'</button><button id="now">Denne uka</button><button id="next" aria-label="Neste uke">'+icon('right')+'</button></div><label class="btn square outline datepick" title="Velg dato">'+icon('cal',19)+'<input aria-label="Velg en dato i uka" type="date" min="1900-01-01" max="9998-12-31" value="'+week+'" id="picker"></label></div>'
}
function weekPage(){
 let end=shift(week,6),rows=within(week,end);
 let data=weekDays.map((label,i)=>{let d=shift(week,i);return {label,d,rows:rows.filter(r=>r.dato===d)}});
 return '<div class="pagehead between"><div><h1>Uke '+isoWeek(week)+'</h1><p class="sub">'+span(week,end)+'</p></div>'+controls()+'</div>'+hero(rows)+'<div class="panels">'+chart(data)+donut(rows)+'</div>'+table(rows)
}
function trendPage(){
 const start=shift(week,7*(1-interval)),end=shift(week,6);
 let rows=within(start,end);
 let data=Array.from({length:interval},(_,i)=>{let d=shift(start,i*7);return {label:isoWeek(d),d,rows:within(d,shift(d,6))}});
 let n=sum(rows,'tid'), list=book.aktiviteter.map(a=>{let group=rows.filter(r=>r.aktivitet===a);return {a,tid:sum(group,'tid'),v:totals(group),count:group.length}}).filter(x=>x.tid).sort((a,b)=>b.tid-a.tid);
 return '<div class="pagehead between"><div><h1>Utvikling</h1></div>'+controls()+'</div><div class="between" style="flex-wrap:wrap;margin-bottom:15px"><p class="quiet">'+span(start,end)+'</p><div class="segments" style="margin-top:0">'+[4,8,12].map(x=>'<button style="min-height:34px;padding:6px 12px" data-period="'+x+'" aria-pressed="'+(x===interval)+'">'+x+' uker</button>').join('')+'</div></div><div class="panels">'+chart(data,true)+donut(rows)+'</div><section class="card pad"><div class="between" style="flex-wrap:wrap"><h2>Tid per bevegelsesform</h2><p class="quiet">'+time(Math.round(n/interval))+' i snitt per uke</p></div><div class="activitylist">'+(list.map(x=>'<div><span><b>'+esc(x.a)+'</b> <small>· '+x.count+(x.count===1?' økt':' økter')+'</small></span><span class="meter">'+bar(x.v,n)+'</span><b>'+time(x.tid)+'</b></div>').join('')||'<p class="quiet">Ingen økter i perioden.</p>')+'</div></section>'
}
function allPage(){
 return '<div class="pagehead between"><h1>Alle økter</h1></div><div class="filters"><label>Søk<input type="search" id="search" placeholder="Sted, aktivitet, vær eller notat" value="'+esc(query.q)+'"></label><label>Bevegelsesform<select id="activityFilter">'+options('Alle aktiviteter')+'</select></label><label>Fra dato<input type="date" id="from" value="'+query.from+'"></label><label>Til dato<input type="date" id="to" value="'+query.to+'"></label><button class="outline" id="clear">Nullstill</button></div><div id="results"></div>'
}
function filterResults(){
 query={q:$('search').value,a:$('activityFilter').value,from:$('from').value,to:$('to').value};
 let rows=book.rader.filter(r=>(!query.a||r.aktivitet===query.a)&&(!query.from||r.dato>=query.from)&&(!query.to||r.dato<=query.to)&&[r.aktivitet,r.sted,r.vaer,r.notat,r.intensitet].join(' ').toLocaleLowerCase('nb').includes(query.q.toLocaleLowerCase('nb').trim()));
 $('results').innerHTML=table(rows,true)
}
function render(){
 document.querySelectorAll('nav button').forEach(b=>{if(b.dataset.page===page)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')});
 $('main').innerHTML=(page==='uke'?weekPage():page==='trend'?trendPage():allPage())+'<div class="foot">'+icon('pc',15)+(book.demo?'Midlertidige eksempeldata':'Lagret lokalt på denne maskinen')+'</div>';
 if(page==='alle'){
  $('activityFilter').value=query.a;
  ['search','activityFilter','from','to'].forEach(id=>$(id).oninput=()=>{shown=50;filterResults()});filterResults()
 }else{
  $('prev').disabled=week<='1900-01-01';$('next').disabled=week>='9998-12-28';
  $('prev').onclick=()=>{week=shift(week,-7);render()};
  $('next').onclick=()=>{week=shift(week,7);render()};
  $('now').onclick=()=>{week=monday(today());render()};
  $('picker').onclick=e=>{
   if(e.target.showPicker){try{e.target.showPicker()}catch{}}
  };
  $('picker').onchange=e=>{if(e.target.value&&e.target.validity.valid){week=monday(e.target.value);render()}}
 }
}
function showDay(d){
 let rows=sorted(within(d,d));$('dayTitle').textContent=weekDays[dow(d)]+' '+niceDate(d,true);
 $('dayStats').textContent=rows.length?time(sum(rows,'tid'))+' totalt':'Ingen økter registrert.';
 $('daylist').innerHTML=rows.map(r=>'<button data-edit="'+r.id+'">'+sport(r)+' <span>Økt '+r.okt+' · '+time(r.tid)+'</span>'+icon('pen',16)+'</button>').join('');
 $('addDay').hidden=rows.length>=3;$('addDay').onclick=()=>{$('dayDialog').close();editor(null,d)};$('dayDialog').showModal()
}
// Registrering og redigering
function sessions(preferred){
 let busy=book.rader.filter(r=>r.dato===$('fDate').value&&r.id!==editId).map(r=>r.okt);
 number=(preferred&&!busy.includes(preferred)?preferred:[1,2,3].find(i=>!busy.includes(i)))||0;
 $('numbers').innerHTML=[1,2,3].map(i=>'<button type="button" aria-pressed="'+(i===number)+'" data-nr="'+i+'" '+(busy.includes(i)?'disabled title="Registrert"':'')+'>'+i+'</button>').join('');
 $('formError').textContent=number?'':'Alle tre øktene denne dagen er i bruk. Velg en annen dato eller rediger en økt.'
}
function zones(){
 $('zones').innerHTML=book.soner.map((n,i)=>'<button type="button" data-zone="'+i+'" aria-pressed="'+(zone===i)+'">'+dot(i)+n+'</button>').join('')
}
function updateLoad(){
 const isPack=$('fActivity').value==='Gange med sekk';
 $('loadLabel').textContent=isPack?'Sekkvekt':'Sekk/pulk';
 $('fLoad').placeholder=isPack?'f.eks. 12,5':'–';
 $('loadField').style.color=isPack?'#116450':'';
 $('fLoad').style.background=isPack?'#f1f9f4':'';
}
function splitTimes(){return fields.map(k=>minutes($('z'+k).value))}
function updateSplit(){
 const v=splitTimes(),n=v.reduce((s,x)=>s+x,0);
 $('totalTime').textContent='Totalt '+(Number.isFinite(n)?time(n):'–');
 $('fTime').value=Number.isFinite(n)?time(n):'–';
 $('totalBar').innerHTML=bar(v,n||1)
}
function mode(){
 const split=$('split').checked;
 $('splitBox').hidden=!split;$('zones').hidden=split;
 $('timeUnit').textContent=split?'(sum)':'(min)';
 $('fTime').disabled=split;
 $('splitFields').querySelectorAll('input').forEach(x=>x.disabled=!split);
 if(split)updateSplit()
}
$('split').onchange=()=>{
 let v=splitTimes(),n=v.reduce((s,x)=>s+x,0);
 if($('split').checked){
  if(!n||n!==minutes($('fTime').value)){
   fields.forEach((k,i)=>$('z'+k).value=i===zone?$('fTime').value:'')
  }
 }else{
  $('fTime').value=Number.isFinite(n)&&n?n:'';
  if(n>0)zone=v.indexOf(Math.max(...v));zones()
 }
 mode()
};
$('fDate').onchange=()=>sessions();$('fActivity').onchange=updateLoad;
const inputs={fPlace:'sted',fWeather:'vaer',fTemperature:'temperatur',fKm:'km',fAvg:'snitt',fMax:'topp',fWeight:'vekt',fForm:'form',fLoad:'last',fUp:'hoyde',fNote:'notat'};
function editor(r=null,d=null){
 if(mutationPending)return;
 $('entry').reset();editId=r?.id||null;
 $('editorTitle').textContent=r?'Rediger økt':'Ny økt';$('saveBtn').textContent=r?'Lagre endringer':'Lagre økt';$('remove').hidden=!r;
 $('fDate').value=r?.dato||d||((page==='uke'&&week!==monday(today()))?week:today());
 $('fActivity').value=r?.aktivitet||'';$('fTime').value=r?.tid||'';
 $('places').innerHTML=Array.from(new Set(sorted(book.rader).map(x=>x.sted).filter(Boolean))).slice(0,40).map(s=>'<option value="'+esc(s)+'"></option>').join('');
 for(let [id,k] of Object.entries(inputs))$(id).value=typeof r?.[k]==='number'?String(r[k]).replace('.',','):r?.[k]??'';
 const v=r?fields.map(k=>r[k]):[0,0,0,0];
 $('split').checked=v.filter(Boolean).length>1;
 zone=v.indexOf(Math.max(...v));
 fields.forEach((k,i)=>$('z'+k).value=v[i]||'');
 sessions(r?.okt);zones();mode();updateLoad();
 $('editor').showModal();$('editor').scrollTop=0
}
async function change(path,body,btn,err){
 if(mutationPending)return false;
 mutationPending=true;
 const dialog=$(btn).closest('dialog');
 const controls=[...dialog.querySelectorAll('button,input,select,textarea'),$('newBtn'),$('fileBtn')];
 const disabled=controls.map(el=>el.disabled);
 controls.forEach(el=>el.disabled=true);dialog.setAttribute('aria-busy','true');
 $(err).textContent='';
 try{let result=await api(path,{...body,versjon:book.versjon});Object.assign(book,result);return true}
 catch(e){$(err).textContent=e.message;$(err).scrollIntoView({block:'nearest'});return false}
 finally{
  controls.forEach((el,i)=>el.disabled=disabled[i]);dialog.removeAttribute('aria-busy');
  mutationPending=false
 }
}
$('entry').onsubmit=async e=>{
 e.preventDefault();if(mutationPending)return;
 let r={dato:$('fDate').value,okt:number,aktivitet:$('fActivity').value};
 let v=$('split').checked?splitTimes():fields.map((_,i)=>i===zone?minutes($('fTime').value):0);
 if(!number){$('formError').textContent='Denne dagen har tre økter allerede.';return}
 if(!v.every(Number.isFinite)||!v.some(Boolean)){$('formError').textContent='Fyll inn tid i hele minutter eller timer:minutter, for eksempel 90 eller 1:30.';return}
 fields.forEach((k,i)=>r[k]=v[i]);
 for(let [id,k] of Object.entries(inputs))r[k]=$(id).value;
 if(await change('lagre',{id:editId,rad:r},'saveBtn','formError')){
  if(page!=='alle'||!editId){week=monday(r.dato);page='uke'}
  $('editor').close();render();toast(editId?'Økta er oppdatert':'Økta er lagret')
 }
};
$('remove').onclick=()=>{
 if(mutationPending)return;
 let r=book.rader.find(x=>x.id===editId);
 $('confirmText').textContent=r.aktivitet+', '+niceDate(r.dato,true)+' '+r.dato.slice(0,4)+' · Økt '+r.okt+' · '+time(r.tid);
 $('confirmBox').showModal()
};
$('doRemove').onclick=async()=>{
 if(mutationPending)return;
 $('confirmBox').close();
 if(await change('slett',{id:editId},'remove','formError')){$('editor').close();render();toast('Økta er slettet')}
};
$('newBtn').onclick=()=>editor();
document.addEventListener('cancel',e=>{if(mutationPending)e.preventDefault()},true);
document.addEventListener('click',e=>{
 let el=e.target.closest('button,[data-edit]');if(!el)return;
 if(mutationPending){e.preventDefault();return}
 if(el.matches('[data-close]')){el.closest('dialog').close();return}
 if(!book)return;
 const data=el.dataset;
 if(data.page){page=data.page;render();window.scrollTo(0,0)}
 else if(data.day)showDay(data.day);
 else if(data.week){week=data.week;page='uke';render()}
 else if(data.period){interval=Number(data.period);render()}
 else if(el.hasAttribute('data-new'))editor();
 else if(el.closest('[data-edit]')){
  const id=el.closest('[data-edit]').dataset.edit;
  if($('dayDialog').open)$('dayDialog').close();editor(book.rader.find(r=>r.id===id))
 }
 else if(data.nr){sessions(+data.nr);$('numbers').querySelector('[aria-pressed=true]').focus()}
 else if(data.zone!==undefined){zone=Number(data.zone);zones();$('zones').querySelector('[aria-pressed=true]').focus()}
 else if(el.id==='clear'){query={q:'',a:'',from:'',to:''};shown=50;render()}
 else if(el.id==='more'){shown+=50;filterResults()}
});
// Filkopi og import. Brukeren må godkjenne før radene lagres.
$('fileBtn').onclick=()=>{
 if(mutationPending)return;
 $('filepath').textContent=book.sti;$('localTitle').textContent=book.demo?'Midlertidig demomappe':'På denne maskinen';
 $('fileError').textContent='';$('csvFile').value='';$('preview').hidden=true;$('importBtn').hidden=true;
 $('files').showModal();$('files').scrollTop=0
};
$('download').onclick=async()=>{
 try{let url=URL.createObjectURL(await api('csv'));let a=document.createElement('a');a.href=url;a.download='okter-'+today()+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)}
 catch(e){$('fileError').textContent=e.message}
};
$('downloadMobile').onclick=async()=>{
 try{let url=URL.createObjectURL(await api('mobil'));let a=document.createElement('a');a.href=url;a.download='treningsdagbok-iphone-'+today()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000)}
 catch(e){$('fileError').textContent=e.message}
};
function mobileReplacements(){return Array.from($('conflicts').querySelectorAll('input:checked'),x=>x.value)}
function importDifferences(before,after){
 const labels={dato:'Dato',okt:'Økt',aktivitet:'Bevegelsesform',sted:'Sted',lett:'Lett (min)',moderat:'Moderat (min)',hardt:'Hardt (min)',maks:'Max/distanse (min)',km:'Distanse (km)',snitt:'Snittpuls',topp:'Makspuls',vekt:'Kroppsvekt (kg)',form:'Dagsform',last:'Sekk/pulk (kg)',hoyde:'Høydemeter',vaer:'Vær',temperatur:'Temperatur (°C)',notat:'Notat'};
 const value=v=>v==null||v===''?'–':String(v);
 return Object.entries(labels).filter(([k])=>value(before[k])!==value(after[k])).map(([k,label])=>label+': '+value(before[k])+' → '+value(after[k])).join('\n')
}
function importList(){
 const menus=Array.from($('mapping').querySelectorAll('select'));
 const rows=preview.rader.map(r=>({...r,aktivitet:r.gruppe?menus.find(m=>m.dataset.group===r.gruppe)?.value:r.aktivitet}));
 $('importBtn').disabled=preview.mobil?!(rows.length||mobileReplacements().length):rows.some(r=>!r.aktivitet);
 $('importlist').innerHTML=rows.map(r=>'<div><span>'+r.dato+' · Økt '+r.okt+' · '+esc(r.aktivitet||'?')+'</span><b>'+time(r.tid)+' · '+esc(r.intensitet)+'</b></div>').join('');
 return rows
}
$('conflicts').onchange=importList;
function importPreview(){
 $('preview').hidden=false;
 $('importCount').textContent=preview.mobil?preview.rader.length+' nye økter. '+preview.konflikter.length+' endrede. '+preview.uendret+' uendret. '+preview.avvist.length+' utelatt.':preview.rader.length+' nye økter. '+preview.avvist.length+' utelatt.';
 $('skip').textContent=preview.avvist.join('\n');$('legacyHelp').hidden=!preview.gammel;
 $('mapping').replaceChildren();
 let groups=new Map(preview.rader.filter(r=>r.gruppe).map(r=>[r.gruppe,r.aktivitet]));
 for(let [g,a] of groups){
  let label=document.createElement('label');label.textContent=g+' →';let select=document.createElement('select');
  select.innerHTML=options();select.dataset.group=g;select.value=a;select.onchange=importList;
  label.append(select);$('mapping').append(label)
 }
 $('conflicts').innerHTML=(preview.konflikter||[]).map(c=>'<div class="importconflict"><label class="check"><input type="checkbox" value="'+esc(c.id)+'"><span>Bruk iPhone-versjonen av '+esc(c.ny.dato)+', økt '+c.ny.okt+'</span></label><details><summary>Vis endringer fra PC til iPhone</summary><p class="importchanges">'+esc(importDifferences(c.gammel,c.ny))+'</p></details></div>').join('');
 $('importBtn').hidden=!(preview.rader.length||(preview.konflikter||[]).length);importList()
}
$('csvFile').onchange=async()=>{
 $('fileError').textContent='';$('preview').hidden=true;$('importBtn').hidden=true;
 let f=$('csvFile').files[0];if(!f)return;
 $('csvFile').disabled=true;
 try{
  if(f.size>10000000)throw Error('Øktfilen må være mindre enn 10 MB.');
  let fil=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
  preview=await api('les',{fil});
  importPreview()
 }catch(e){$('fileError').textContent=e.message}
 finally{$('csvFile').disabled=false}
};
$('importBtn').onclick=async()=>{
 if(mutationPending)return;
 let rows=importList();
 let replacements=preview.mobil?mobileReplacements():[];
 if(preview.mobil&&!rows.length&&!replacements.length)return;
 const body=preview.mobil?{mobil:preview.pakke,erstatt:replacements}:{rader:rows};
 if(await change('import',body,'importBtn','fileError')){
  $('files').close();page='alle';query={q:'',a:'',from:'',to:''};render();toast((rows.length+replacements.length)+' økter importert')
 }
};
$('stop').onclick=async()=>{
 if(mutationPending)return;
 try{
  await api('stopp',{});$('files').close();
  document.body.innerHTML='<main class="wrap"><h1>Treningsdagboka er avsluttet</h1><p class="sub">Du kan lukke fanen.</p></main>'
 }catch(e){$('fileError').textContent=e.message}
};
(async()=>{
 $('newBtn').disabled=$('fileBtn').disabled=true;
 try{
  book=await api('data');$('status').hidden=!book.demo;
  $('fActivity').innerHTML=options('Velg aktivitet');
  $('splitFields').innerHTML=fields.map((k,i)=>'<label>'+dot(i)+book.soner[i]+'<input inputmode="numeric" id="z'+k+'" placeholder="0"></label>').join('');
  $('splitFields').oninput=updateSplit;
  render();$('newBtn').disabled=$('fileBtn').disabled=false
 }catch(e){$('main').innerHTML='<div class="card pad"><h2>Kunne ikke åpne dagboka</h2><p class="error">'+esc(e.message)+'</p><button class="outline" onclick="location.reload()">Prøv igjen</button></div>'}
})();
</script>
</body>
</html>
'''


def vis_dagbok():
    """Åpne samme lokale dagbok ved gjentatte klikk på startikonet."""
    import fcntl
    import re
    import time

    mappe = Path(__file__).resolve().parent
    with (mappe / "aktiv.lock").open("a+b") as laas:
        try:
            fcntl.flock(laas.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            for _ in range(50):
                laas.seek(0)
                url = laas.read().decode("ascii", errors="ignore")
                if re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]{1,5}/#[A-Za-z0-9_-]{43}", url):
                    aapne_nettleser(url)
                    return
                time.sleep(0.1)
            raise RuntimeError("Oppstarten tar tid. Prøv igjen om noen sekunder.")
        os.fchmod(laas.fileno(), 0o600)
        laas.truncate(0)
        bok = Dagbok(Path.home() / "Treningsdagbok")
        with ThreadingHTTPServer(("127.0.0.1", 0), LokalApp) as app:
            app.bok, app.demo = bok, False
            app.vert = f"127.0.0.1:{app.server_port}"
            app.tilgangskode = secrets.token_urlsafe(32)
            url = f"http://{app.vert}/#{app.tilgangskode}"
            laas.write(url.encode("ascii"))
            laas.flush()
            tjener = threading.Thread(target=app.serve_forever, daemon=True)
            tjener.start()
            try:
                aapne_nettleser(url)
                while tjener.is_alive():
                    tjener.join(timeout=0.5)
            finally:
                laas.truncate(0)
                app.shutdown()


def start_fra_ikon(tjener=False):
    import subprocess
    try:
        if sys.platform == "darwin" and not tjener:
            # La .app-prosessen avslutte, slik at neste Finder-klikk starter
            # ikonet igjen. Arbeideren lever videre og bruker samme fillås.
            subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).resolve()), "--ikon-tjener"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                close_fds=True, start_new_session=True,
            )
            return
        vis_dagbok()
    except KeyboardInterrupt:
        return
    except Exception as feil:
        melding = "Kunne ikke åpne Treningsdagbok. " + str(feil)
        print(melding, file=sys.stderr)
        try:
            if sys.platform == "darwin":
                subprocess.run(["/usr/bin/osascript", "-e",
                                'on run argv\ndisplay alert "Treningsdagbok" message (item 1 of argv)\nend run',
                                melding], timeout=120)
            else:
                subprocess.run(["notify-send", "Treningsdagbok", melding], timeout=5)
        except (OSError, subprocess.SubprocessError):
            pass
        sys.exit(1)


if __name__ == "__main__":
    if sys.argv[1:] == ["--ikon"]:
        start_fra_ikon()
    elif sys.argv[1:] == ["--ikon-tjener"]:
        start_fra_ikon(tjener=True)
    else:
        main()
