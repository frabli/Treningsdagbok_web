// app.js kobler knappene og feltene i index.html til øktobjektet.
// opprettNyOkt() er definert i oktdata.js, som lastes før denne fila.
// Foreløpig leser vi bare første del av skjemaet. Varig lagring er ikke laget.


// 1. Finn HTML-elementene vi skal bruke.
// getElementById finner elementet som har den oppgitte id-en i index.html.
// Disse variablene peker på HTML-elementer; selve øktdataene ligger i gjeldendeOkt.

const nyOktKnapp = document.getElementById("ny-okt-knapp");
const oktSkjema = document.getElementById("okt-skjema");
const trinnOkt = document.getElementById("trinn-okt");

const aktivitetsvalg = document.getElementById("Aktivitet");
const aktivitetsdetaljer = document.getElementById("aktivitetsdetaljer");
const underaktivitetsvalg = document.getElementById("underaktivitet");
const Intensitetsområde = document.getElementById("Intensitetsområde");

// Disse to områdene finnes i HTML, men er ennå ikke koblet til åpning og lesing.
const PulsOgDistanse = document.getElementById("Puls-vekt-og-distanse");
const Tilleggsdata = document.getElementById("Tilleggsdata");

const datoFelt = document.getElementById("Dato");
const stedFelt = document.getElementById("Sted");
const oktNummerValg = document.getElementById("okt-nr");


// 2. Hold orden på økta vi arbeider med.
// null betyr at vi ikke har opprettet en økt ennå.
// let brukes fordi variabelen senere skal få et øktobjekt som verdi.
// Objektet finnes bare i minnet og forsvinner når siden lastes på nytt.

let gjeldendeOkt = null;


// 3. Beskriv hvilke underaktiviteter som hører til hvert aktivitetsvalg.
// Tallene samsvarer med value i aktivitetsvalgets <option>-elementer i HTML.
// Listen etter hvert tall brukes til å fylle nedtrekksfeltet for underaktivitet.

const underaktiviteter = {
    "1": ["Vei", "Terreng", "Fjellvandring"],
    "2": ["Vei", "Terreng"],
    "3": ["Vei", "Terreng"],
    "4": ["Inne", "Ute"],
    "5": ["Klassisk", "Fristil", "Rulleski"],
    "6": ["Inne", "Ute"],
    "7": ["Maksimal", "Hypertrofi", "Utholdene", "Funksjonell"],
};


// 4. Når brukeren klikker «Ny økt»: opprett et utkast og vis første skjemadel.
// addEventListener knytter funksjonen til en bestemt hendelse, her "click".
// Funksjonen inni kallet kjører først når knappen klikkes.

nyOktKnapp.addEventListener("click", function () {
    // === sammenligner. = gir variabelen en ny verdi.
    // Vi oppretter objektet én gang, slik at utkastet beholder samme id.
    if (gjeldendeOkt === null) {
        gjeldendeOkt = opprettNyOkt();
    }

    // hidden = false gjør de eksisterende HTML-elementene synlige.
    oktSkjema.hidden = false;
    trinnOkt.hidden = false;

    // Viser objektet i utviklerkonsollen. Dette lagrer det ikke i en database.
    console.log("Økta vi arbeider med:", gjeldendeOkt);
});


// 5. Når aktiviteten endres: bygg listen over tilhørende underaktiviteter.

aktivitetsvalg.addEventListener("change", function () {
    // Fjern gamle alternativer og skjul intensiteten mens en ny type velges.
    underaktivitetsvalg.replaceChildren();
    Intensitetsområde.hidden = true;

    // new Option lager ett valg: først teksten som vises, deretter verdien.
    underaktivitetsvalg.add(new Option("Velg type", ""));

    if (aktivitetsvalg.value === "") {
        // Tom verdi betyr at brukeren ennå ikke har valgt aktivitet.
        aktivitetsdetaljer.hidden = true;
    } else {
        aktivitetsdetaljer.hidden = false;

        // Slå opp listen ved hjelp av aktivitetsvalgets verdi, for eksempel "6".
        const typer = underaktiviteter[aktivitetsvalg.value];

        // for ... of går gjennom listen og legger til ett valg for hver type.
        for (const type of typer) {
            underaktivitetsvalg.add(new Option(type, type));
        }
    }
});


// 6. Når underaktiviteten endres: vis intensiteten hvis en type er valgt.

underaktivitetsvalg.addEventListener("change", function () {
    if (underaktivitetsvalg.value === "") {
        Intensitetsområde.hidden = true;
    } else {
        // Parentesene etter navnet betyr at vi kaller funksjonen nedenfor.
        visIntensitetsområde();
    }
});


// 7. Hjelpefunksjoner: beskriver oppgaver som kan kalles fra hendelseslytterne.

// Gjør intensitetsområdet synlig. Dette leser ikke verdiene i sonefeltene.
function visIntensitetsområde() {
    Intensitetsområde.hidden = false;
}


// Kopier første skjemadels verdier inn i det eksisterende øktobjektet.
// Denne funksjonen kalles etter at «Ny økt» har opprettet objektet.
// Den endrer feltene i objektet, men beholder blant annet øktas id.
function lesOktinformasjon() {
    // .value henter innholdet i HTML-feltet.
    // Punktum i gjeldendeOkt.sted betyr feltet sted på øktobjektet.
    gjeldendeOkt.dato = datoFelt.value;
    gjeldendeOkt.sted = stedFelt.value;

    // Skjemaverdier kommer som tekst. Number gjør øktnummeret om til et tall.
    gjeldendeOkt.oktNummer = Number(oktNummerValg.value);

    // Aktiviteten bruker HTML-valgets kode. Underaktiviteten bruker typenavnet.
    gjeldendeOkt.aktivitet = aktivitetsvalg.value;
    gjeldendeOkt.underaktivitet = underaktivitetsvalg.value;

    // Uten en valgt aktivitet skal økta heller ikke ha noen underaktivitet.
    if (aktivitetsvalg.value === "") {
        gjeldendeOkt.underaktivitet = "";
    }
} // Slutt på lesOktinformasjon.


// 8. Når et felt i første skjemadel endres: les opplysningene og vis objektet.
// change-hendelser fra feltene når også beholderen trinnOkt rundt dem.
// For tekstfelt skjer dette vanligvis når verdien er endret og feltet forlates.

trinnOkt.addEventListener("change", function () {
    if (gjeldendeOkt === null) {
        // return avslutter denne kjøringen hvis ingen økt er opprettet.
        return;
    }

    lesOktinformasjon();
    console.log("oppdatert økt:", gjeldendeOkt);
});


// 9. Når skjemaet sendes: behold siden og kontroller øktinformasjonen.
// submit fanger både lagreknappen og innsending med Enter.
// KNAPPEN LAGRER ENNÅ IKKE VARIG. Her skal databaselagring kobles til senere.

oktSkjema.addEventListener("submit", function (hendelse) {
    // Stopp vanlig skjemainnsending, som ellers ville lastet siden på nytt.
    hendelse.preventDefault();

    if (gjeldendeOkt === null) {
        return;
    }

    lesOktinformasjon();
    console.log("Økt klar for lagring:", gjeldendeOkt);
});

// I avslutningen }); lukker } funksjonsblokken, ) kallet og ; setningen.
