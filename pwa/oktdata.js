// oktdata.js beskriver hvordan ett øktobjekt ser ut når det opprettes.
// Denne fila leser ikke HTML-felter og lagrer ikke data i en database.
// app.js kaller funksjonen og fyller deretter objektet med skjemaverdier.


// Lag og returner et nytt, selvstendig objekt for én økt.
// Funksjonen kjøres først når app.js kaller opprettNyOkt().
// return { må stå på samme linje: objektet er resultatet som sendes tilbake.
function opprettNyOkt() {
    return {
        // Versjonen beskriver dataformatet, slik at det kan utvikles videre.
        formatVersjon: 1,

        // Unik id for denne økta. Den opprettes én gang per nytt øktobjekt.
        id: crypto.randomUUID(),
        status: "utkast",

        // Første skjemadel. Disse feltene fylles av lesOktinformasjon() i app.js.
        // "" er tom tekst. Øktnummeret starter som tallet 1.
        dato: "",
        sted: "",
        oktNummer: 1,
        aktivitet: "",
        underaktivitet: "",

        // Et eget objekt samler minuttene i fem soner pluss anaerobt.
        // 0 er startverdien. Koblingen til HTML-feltene skal lages senere.
        soner: {
            sone1: 0,
            sone2: 0,
            sone3: 0,
            sone4: 0,
            sone5: 0,
            anaerobt: 0,
        },

        // Plass til flere opplysninger. Disse leses ennå ikke fra skjemaet.
        // null betyr «ingen verdi oppgitt». Det er forskjellig fra tallet 0:
        // temperaturC: 0 ville for eksempel betydd null grader.
        snittpuls: null,
        makspuls: null,
        sekkPulkKg: null,
        distanseKm: null,
        dagsform: null,
        vaer: "",
        temperaturC: null,
        notat: "",
    };
} // Slutt på opprettNyOkt.
