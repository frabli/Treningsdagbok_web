# Slik henger treningsdagboka sammen

Dette er arbeidsversjonen av den nye webappen. Nå kan vi opprette et øktutkast,
velge aktivitet og lese første del av skjemaet. Databasen og offlineoppsettet
er ennå ikke laget.

## De fire kodefilene

| Fil | Oppgave |
| --- | --- |
| `index.html` | Beskriver knappene, feltene og områdene på siden. Hvert `id` gjør at JavaScript kan finne riktig element. |
| `style.css` | Bestemmer hvordan siden ser ut: farger, størrelse, luft og plassering. |
| `oktdata.js` | Har funksjonen `opprettNyOkt()`, som lager og returnerer et tomt øktobjekt med startverdier. |
| `app.js` | Bestemmer hva som skjer når vi klikker, velger og fyller ut. Leser verdier fra HTML inn i øktobjektet. |

`index.html` laster `oktdata.js` før `app.js`. Begge har `defer`, slik at
HTML-elementene er klare når JavaScript kjøres.

## Hva skjer når du bruker skjemaet?

1. **Siden åpnes.** Skjemaet er skjult. `gjeldendeOkt` er `null`, altså ingen økt.
2. **Du klikker «Ny økt».** `app.js` kaller `opprettNyOkt()` i `oktdata.js`.
   Funksjonen returnerer et nytt objekt. `gjeldendeOkt` får dette objektet som
   verdi, og skjemaet vises. Klikker du igjen, beholdes det samme utkastet.
3. **Du velger aktivitet.** `app.js` fyller underaktivitetsvalget med tilhørende
   typer. Velger du en type, blir intensitetsområdet synlig.
4. **Du endrer et felt i første skjemadel.** Hendelseslytteren for `change`
   kaller `lesOktinformasjon()`. Den kopierer dato, sted, øktnummer, aktivitet
   og underaktivitet fra HTML-feltene inn i `gjeldendeOkt`.
5. **Du klikker «Lagre økt».** `preventDefault()` stopper vanlig innsending og
   omlasting av siden. Første skjemadel leses igjen, og objektet vises i
   konsollen med teksten «Økt klar for lagring». Varig lagring er ikke koblet til.

## Ett konkret eksempel: sted

I HTML finnes et skrivefelt med `id="Sted"`.

```javascript
const stedFelt = document.getElementById("Sted");
```

Dette finner selve HTML-elementet. Etter at brukeren har skrevet «Bergen», gjør
denne linjen i `lesOktinformasjon()` jobben:

```javascript
gjeldendeOkt.sted = stedFelt.value;
```

Venstre side er stedet opplysningen skal legges i øktobjektet.
Høyre side henter teksten fra HTML-feltet. `=` tildeler verdien.
`sted: ""` i `oktdata.js` ga bare feltet en tom startverdi.

```text
HTML-feltet «Sted» → lesOktinformasjon() → gjeldendeOkt.sted
```

## Funksjoner og hendelser

`function lesOktinformasjon() { ... }` definerer hva oppgaven er.
`lesOktinformasjon();` kaller funksjonen og utfører oppgaven.
`addEventListener("change", function () { ... });` bestemmer når oppgaven kalles.

I den siste avslutningen `});` avslutter `}` funksjonsblokken, `)` avslutter
kallet til `addEventListener`, og `;` avslutter setningen.

`opprettNyOkt()` gir et nytt objekt tilbake med `return`. `lesOktinformasjon()`
oppdaterer objektet som allerede finnes. `visIntensitetsområde()` viser et
HTML-område. Funksjonene har forskjellige oppgaver.

## Hvor ligger økta nå, og hva gjenstår?

Økta ligger bare i nettleserens midlertidige minne. `console.log()` viser den
i utviklerkonsollen; utskriften er ikke lagring. Omlasting eller lukking av
siden gjør at utkastet forsvinner.

Første skjemadel er koblet til øktobjektet. Resten skal bygges videre:

- Sonefeltene vises, men minuttene leses ennå ikke inn. Summen beregnes ikke.
- Puls, distanse og tilleggsdata er fortsatt skjult og skal kobles til senere.
  Datamodellen har startverdier for flere av disse feltene, men er ikke komplett.
- «Avbryt» har ennå ingen hendelseslytter.
- Neste/tilbake mellom skjemadelene og varig lagring med IndexedDB gjenstår.
- Installasjon som PWA, offlineoppsett, eksport og synkronisering gjenstår.

Målet med egne øktobjekter er at skjemaet kan fylles og endres uten at vi må
endre databasekoden samtidig. Senere kan en egen lagringsfunksjon ta imot det
samme objektet. En stabil id gjør også at vi kan kjenne igjen økta ved senere
synkronisering. Selve synkroniseringen er ikke implementert.
