# Changelog

## 0.9.0-beta.43
- Mere stabil fornyelse af rumdata til Pi-styringen: opsætnings-/katalogtjek har nu stram timeout (8 s), beskyttelse mod overlappende kørsler og hurtigt genforsøg på rum-push ved kortvarige netværksudfald, så 180-sekunders leasen ikke udløber ved stille rumsensorer.
- Gendannede eftervarme-setpunkter markerer nu korrekt `unavailable` hvis forbindelsen mistes, afledte temperaturer (bl.a. luft delta-T over varmeflade) opdateres straks ved nyt svar fra Pi'en, tom rumliste på Pi'en efter migration falder ikke tilbage til gamle indstillinger, sikker lukning af HTTP-forbindelser mod 1-Wire-tjenesten samt ekstra MKII-robusthed på valgfrie registre.

## 0.9.0-beta.42
- Nyt integrations-ikon og logo med varmegenvinding (hus med krydsende kold og varm luftstrøm), så Home Assistant og Dantherm Control WebUI (`1.14.0-beta.56`) har samme udseende.

## 0.9.0-beta.41
- Ny valgfri sensor under *Controller → Sensorer*: **Cirkulationspumpen til varmen**. Vælg en entitet, der viser, om pumpen kører (til/fra, eller pumpens omdrejninger eller flow). Pi'en lader så eftervarmens ventil hvile, mens pumpen er stoppet, i stedet for at regulere uden varmt vand. Kræver Dantherm Control 1.14.0-beta.54 eller nyere med Shelly-styret ventil. Vælges ingen sensor, ændres intet.

## 0.9.0-beta.40
- Rettet **Luft delta-T over varmeflade**, som tidligere viste `0,0 °C` med 1-Wire-føler efter varmefladen, fordi den samme temperatur blev trukket fra sig selv. Nu bruges den faktiske stigning over varmefladen fra Pi'en.
- Rettet **Rum setpoint** og **Udsugning setpoint**, som tidligere kunne tilføje gentagne `°C` efter `OFF` ved genstart af Home Assistant.
- Eftervarme-modelsensorer (bl.a. **Eftervarme skift pr. time 24 t**) vises nu som `unknown` i stedet for `unavailable`, når Pi'en er online men en enkelt delværdi endnu ikke er klar.
- Drop-beskyttelse på de løbende varmetællere (`TOTAL_INCREASING`), så små fald efter Pi-genstart ikke udløser falske hop i Energipanelet; dagens energisensorer får nu også korrekt energiklasse og nulstillingsbeskyttelse.
- Rettet udglatningsfilteret så effekt/RPM ikke fryser over `0`, afvisning af `NaN`/ugyldige tal, hurtigere `unavailable`-markering ved tabt forbindelse til Pi'en samt direkte MKII-kompatibilitet (bl.a. `filter_status` og udeladelse af rene MK1-sensorer).

## 0.9.0-beta.39
- Sommer-natkøling og elpris-dæmpning indlæses igen efter genstart af Home Assistant.
- HCH5 MK1 viser fugt fra register 4 uden korrektion med afkasttemperaturen. Tjek grænser i egne fugtautomationer.
- Mindre udsving på anlæggets CO₂-visning dæmpes. De to løbende varmetællere viser seneste præcise værdi én gang i minuttet og reagerer straks på nulstilling. Styringen bruger fortsat de originale målinger.

## 0.9.0-beta.38
- **Skorstenseffekt- og nulpunktskompensation på hustryk-sensoren:** `Trykforskel inde/ude` vises nu med 2 decimaler (`−0,04 Pa`) og udstiller attributterne `kompenseret`, `ra_maaling_pa`, `skorstenseffekt_pa`, `skorstenshoejde_m` og `nulpunkt_offset_pa`, når kompensation er slået til på Pi'en (HCH5 Control `1.14.0-beta.49+`).

## 0.9.0-beta.37
- **Filter- og balancevagt på hustrykket:** Ny diagnosesensor **Hustryk: filtertrend** (oprettes når Pi'en har trykmåler på 1.14.0-beta.47+) med 7-dages snit, udgangspunkt og afvigelse i Pa.
- **Sommer-natkøling & Elpris-dæmpning:** Nye kontakter (**Sommer-natkøling**, **Elpris-dæmpning**) og statussensorer (**Sommer-natkøling aktiv**, **Elpris-dæmpning aktiv**) med direkte styring mod Pi'en.

## 0.9.0-beta.36
- **Trykmåler inde/ude og styret overtryk:** Har Pi'en en trykmåler på I2C (kræver HCH5 Control 1.14.0-beta.45), kommer tre nye enheder på controller-enheden, så snart den første måling er der:
  - **Trykforskel inde/ude** (Pa, 1 minuts middel, plus = overtryk i huset). Egenskaberne viser 10-sekunders-middel, målerens temperatur, måler og status.
  - **Styret overtryk** (til/fra, slået fra fra start): holder et lille overtryk, mens pejsefunktionen kører. Egenskaberne viser med almindelige ord, hvad den gør lige nu, luften ind i procent og tid tilbage.
  - **Overtryk mål** (1–5 Pa i trin på 0,5).
  Uden måler (eller med en ældre Pi) kommer de ikke.

## 0.9.0-beta.35
- **Udeluftens fugt forsvinder ikke længere i tåge:** Fugtmålere (også DMI) viser tit lidt over 100 % i tåge. Den slags målinger (op til 105 %) sendes nu som 100 % i stedet for at blive smidt væk, så Pi'en ikke melder fugtføleren som manglende.

## 0.9.0-beta.34
- **Ventilens åbningspunkt-måling og "Lær forfra" styres kun i Dantherms WebUI:** De tre admin-knapper (*Find ventilens åbningspunkt*, *Stop måling af åbningspunkt* og *Lær eftervarmen forfra*) er fjernet fra Home Assistant og ryddes automatisk op fra entitetsregisteret. Statussensorerne vises stadig i Home Assistant.

## 0.9.0-beta.33
- **Ingen reload-løkke uden eftervarme eller HAC 1:** Integrationen henter nu første tilstand fra Pi'en (med kort timeout) inden udstyrsprofilen og platformene sættes op, så anlæg uden eftervarme eller HAC 1 starter rent op uden gentagne genindlæsninger.
- **Mindre netværkstrafik mod Pi'en:** Controller-pollen bruger nu `/api/controller/state?compact=1` og eksplicit `ClientTimeout`, hvilket sparer størstedelen af JSON-trafikken hvert 5. sekund.
- **Ventilens åbningspunkt-sensor rettet:** Sensoren genkender nu tilstanden `refused` ("Afvist"), udtrækker forslagsteksten fra Pi'ens strukturerede `suggestion`-objekt og viser `blocked_reason` som attribut.
- **Oprydning, trend og robusthed:** Orphan-oprydning kører nu for alle platforme (også `number`, `select` og `binary_sensor`), `PassiveLinkCoordinator` tåler manglende `controller_state` og genkender `collecting` ("Indsamler data") i `heat_recovery_trend`, `remove_empty_afterheat_device` bruger `find_entry_device`, og config flow fanger nu også `aiohttp.ClientError`.

## 0.9.0-beta.32
Ændret af Claude AI.
- **Varmegenvinding er nu det rigtige tal:** Med Pi'en viser hovedsensoren (før "Temperaturvirkningsgrad") hvor meget den friske luft varmes op, altså den varme der kommer tilbage i huset, og samme tal som Pi'ens side. Status "God" fra 80 %.
- "Genvinding indblæsningsside" hedder nu "Varmegenvinding (ind i huset)", og "Genvinding udsugningsside" hedder "Afkastets afkøling (udsugningsside)". Entity-id'erne og historikken er de samme.
- Median og reference følger med fra gateway 1.14.0-beta.37.

## 0.9.0-beta.31
Ændret af Claude AI.
- Pi'ens info-beskeder (fx frostrisiko i veksleren, som anlægget selv klarer) bliver ikke længere til en notifikation i Home Assistant. Advarsler og kritiske alarmer gør stadig. En eksisterende frostrisiko-notifikation fjernes af sig selv. Kræver gateway 1.14.0-beta.35 for frostrisikoen.

## 0.9.0-beta.30
Ændret af Claude AI.

- **Udsugningskanalens egen temperaturføler.** Nye sensorer fra Pi'en (1.14.0-beta.31+): "Udsugningskanal temperatur" (med status og alder som egenskaber), "Udsugningsluft temperatur" (med kilde som egenskab: kanalføleren eller T3), "T3 rå (anlæg)" og "T3 afvigelse forslag" (K, med samples/needed/learning som egenskaber). De to sidste er diagnose.
- Sensorerne oprettes kun, når Pi'en sender felterne (ældre Pi giver ingen nye entiteter). Er værdien tom, vises sensoren som ukendt i stedet for at fejle.
- **Ingen målinger korrigeres længere.** Gatewayen (1.14.0-beta.32) bruger kanalføleren som udsugningstemperatur overalt. Den eksisterende sensor for udsugningstemperatur (T3, uændret entitets-id) viser nu Pi'ens `extract_air_temperature`, når kilden er `onewire_extract_duct`, ellers anlæggets rå busværdi. Egenskaben `kilde` viser hvilken. Virkningsgrad, forskelle og alarmer bruger den samme værdi.
- T3-tillægget (`duct_t3_offset_k`) lægges ikke længere til nogen værdi; alle tal er rå.
- **Ny advarsel "Udsugningsføler: bruger T3 i stedet"** (fejl, diagnose) ud fra `extract_air_fallback`, med `extract_air_status` (ok/not_configured/missing/stale/range/disagree/returning/error) som egenskab. Oprettes kun, når Pi'en sender feltet.

## 0.9.0-beta.29
Ændret af Claude AI.

- **Kun det udstyr, anlægget har.** Pi'en (1.14.0-beta.29+) melder nu, hvad der sidder på anlægget. Siger den udtrykkeligt "nej" til eftervarme, oprettes ingen eftervarme-entiteter (termostat, knapper, sensorer, ventil, model, frostlås, spoletemperaturer m.m.), og de der allerede findes, fjernes fra entitetsregisteret sammen med enheden "Eftervarme". Siger den "nej" til HAC 1, skjules kun HAC 1-entiteterne (CO₂, luftkvalitet, "HAC 1 forbundet" og eftervarmens busmålinger), mens eftervarmestyringen med Shelly-ventil bliver.
- Kun et tydeligt "nej" skjuler noget. Manglende felt (ældre Pi), "registrerer", "ja" og "fejl" lader alt stå, så en fejl altid kan ses. Ændrer meldingen sig (fx fra nej til ja), genindlæses integrationen af sig selv, så entiteterne dukker op eller forsvinder.
- Reparationspunktet "HAC1-indeklimamodulet svarer ikke" udløses ikke, når Pi'en melder, at der ikke er noget HAC 1.
- **Nye diagnosesensorer** "Anlæggets udstyr" (tekst fra Pi'en, med hw_*-felterne som egenskaber) og "Shelly-ventil: firmware". De oprettes kun, når Pi'en sender felterne.
- Alarmen `hac1_lost` ("Eftervarmens styreboks (HAC 1) svarer ikke") vises som notifikation med Pi'ens egen tekst, som alle andre diagnosealarmer; HA oversætter ikke selv alarmkoder.

## 0.9.0-beta.28
Ændret af Claude AI.

- **Frostsikringens kilde vises.** Ny sensor "Frostsikring: kilde": enten "Anlæggets egen melding" eller "Blæserens omdrejninger".
- **Fejl på indblæsningsblæseren.** Ny fejlsensor "Indblæsningsblæser: fejl" og ny fejlsensor "Eftervarmeventil: lækker ved lukning" (med Pi'ens egen tekst som egenskab).
- **Find ventilens åbningspunkt.** Sensoren "Ventilens åbningspunkt: måling" viser Klar / Måler / Færdig / Afbrudt, med trin, årsag, forslag og resultater som egenskaber. Knapperne "Find ventilens åbningspunkt" og "Stop måling af åbningspunkt" starter og stopper målingen.
- **Lær eftervarmen forfra.** Ny knap under indstillinger, der nulstiller eftervarmens model.
- Frostlåsens årsag (`reason`) var allerede en egenskab på "Eftervarme frostlås" og er uændret. Entiteterne oprettes først, når Pi'en sender felterne; ældre Pi'er giver ingen nye entiteter.

## 0.9.0-beta.27
Ændret af Claude AI.

- **Man kan følge, hvor langt eftervarmens model er i at lære.** To nye sensorer under controlleren: "Eftervarme: indlæring" (procent, med en dansk tekst, minutter lært, forudsigelsesnøjagtighed og tidspunkt for næste forfra-læring som egenskaber) og "Eftervarme: model" (Lærer / Usikker / Klar).
- **Samme oplysninger står ved temperaturen.** Eftervarme-termostaten har fået egenskaberne `model_state`, `learning_progress` og `learning_text`, så et termostatkort kan vise dem ved siden af den ønskede temperatur.
- Kræver Dantherm Control 1.14.0-beta.23 eller nyere; ældre Pi'er giver ingen nye sensorer og ingen fejl.

## 0.9.0-beta.26
Ændret af Claude AI.

- **Fjernvarmens fremløb kan sendes til Pi'en.** Under "Sensorer til controlleren" kan du vælge fjernvarmeunittens målte fremløb til varmen og dens ønskede fremløb (fx Wavin Calefa). Felterne er tomme som standard, og så sendes intet. Valgt sendes de, når de ændrer sig, og hvert minut. Kommer en ændring under 10 sekunder efter den sidste, sendes den, så snart de 10 sekunder er gået (den tabes ikke). Kun sensorer i °C bruges (°F regnes om). Dantherm Control (1.14.0-beta.20+) viser dem i WebUI og bruger det målte fremløb, hvis dens egen føler på eftervarmens fremløb mangler.

## 0.9.0-beta.25
Ændret af Claude AI.

- **Indblæsningen vises fra den egne føler efter eftervarmefladen.** Når Dantherm Control (1.14.0-beta.18+) bruger sin egen 1-wire-føler efter fladen, viser "Indblæsningstemperatur", "Luft efter varmeflade" og termostatens nuværende temperatur nu den føler i stedet for HAC1's, som laver korte forkerte dyk. Det gælder også forskellen mellem indblæsning og udsugning og advarslen om for kold indblæsning.
- **HAC1 er reserve.** Falder Pi'en selv tilbage til HAC1's føler, eller svarer Pi'en ikke, bruges værdien fra anlægget som før.
- **T3 udsugning rettes som på Pi'en.** Den korrektion, der er sat i Dantherm Control (fx +0,35 °C), lægges nu også til T3 i Home Assistant, før genvinding og forskelle regnes ud.

## 0.9.0-beta.24
- Eftervarme-termostaten kan stilles i trin på 0,5 °C (Shelly-ventilen styrer efter halve grader).

## 0.9.0-beta.23
Ændret af Claude AI.

## Nyt

- **Hvem styrer eftervarmens ventil.** Ny sensor "Eftervarme ventilstyring" viser, om Shelly'en styrer ventilen ("Shelly styrer"), er ved at tage over ("Shelly tager over"), eller om HAC1 styrer den selv ("HAC1 styrer"). Sensoren kommer kun, når Pi'en melder det (Dantherm Control 1.14.0+).
- **Korte varmestød vises forståeligt.** Når Shelly'en skifter mellem to åbninger (fx 11 % og 16 %), virker ventilen som en jævn, mindre åbning (fx 12,1 %). Den værdi, og om der gives varmestød, sendes nu med til HCH5-kortet som attributter på termostaten og ventilsensoren. Ventilsensorens egen værdi er stadig den rigtige åbning, så historikken er uændret.
- **Kortet kan se, når HAC1 har overtaget.** Shelly'en er den normale styring. Termostaten fortæller nu også, om der er sat en Shelly op, om HAC1 har overtaget efter en fejl, hvorfor, hvornår Shelly'en prøver igen, og om relæet og Shelly'en svarer. Så kan HCH5-kortet vise en tydelig advarsel, når HAC1 har taget over.

Med en ældre Pi ser alt ud som før.

## 0.9.0-beta.22
Ændret af Claude AI.

## Ændret

- **Eftervarme ventil vises med én decimal.** Ventilåbningen (sensor og klimaattributten `valve_percent`) er nu et tal med én decimal (fx 14,6 %), så man kan se præcis, hvor meget Pi'en åbner ventilen. I HAC1-tilstand er den stadig hele tiende dele (0, 10 ... 100).

## 0.9.0-beta.21
Ændret af Antigravity.

## Nyt

- **Tør luft: slip i trin fra Home Assistant.** Ny switch "Tør luft slip i trin" (med aktuelt trinloft som attribut) og talindstilling "Tør luft CO₂ pr. trin" til den trinvise frigivelse på Pi'en (Dantherm Control 1.13.0-beta.30+).
- **Filter- og varmegenvindings-tendensvagt.** Nye sensorer fra Pi'en for filterets mætningsgrad ud fra belastning (%), omdrejningsændring mod rene filtre, filterets belastningstilstand samt 7-dages og 30-dages median og tendens for varmegenvindingen. Integrationens egen varmegenvindings-reference og tendens bruger nu Pi'ens vedvarende 30-dages reference, så den bevares efter HA-genstart.

## 0.9.0-beta.20
Ændret af Claude AI.

## Sikkerhed

- **Controllerens nøgle kommer ikke længere med i diagnosefilen.** "Hent diagnostik" skjuler nu `controller_token` og andre nøgler og adgangskoder samt Pi'ens og føler-modulets adresser. Integrationens indstillinger kommer nu også med i filen, men også her er nøgler og adresser skjult. Har du delt en diagnosefil før, så lav gerne en ny nøgle til Home Assistant på Pi'en.

Styringen af anlægget er uændret.

## 0.9.0-beta.19
Ændret af Claude AI.

## Rettet

- **Ingen entiteter, der altid står som utilgængelige.** "House temperature" (HRC2-fjernbetjeningens egen rumføler, T5) oprettes nu først, når enheden sender en rigtig værdi. Uden HRC2 får den aldrig en værdi. Brug i stedet rummet "Hus" i Smart rum.
- **Trin 3/4-indstillingerne og "Gearafstand trin 1-2"** gælder kun med 4 Dantherm-trin. De oprettes nu først, når Pi'en kører med 4 trin. Skifter du til 4 trin, kommer de frem med det samme.
- **Oprydning.** Har enheden meldt "ingen HRC2" i 14 dage, mens controlleren er i gang, fjernes den gamle "House temperature" fra registret. Trin 3/4-indstillingerne fjernes aldrig af sig selv, da du kan skifte tilbage til 4 trin. Får de en værdi igen, oprettes de på ny.

Styringen af anlægget er uændret.

## 0.9.0-beta.18
Ændret af Claude AI.

## Rettet

- **"Eftervarme energi i dag" kan ikke længere falde inden for samme døgn.** Bragte en genstart af Pi'en et lidt ældre tal tilbage (fx 1,77 → 1,754 kWh), læste Home Assistant det som en nulstilling og klagede. Nu holder sensoren det højeste tal, til Pi'en er nået forbi igen. Et nyt døgn eller en rigtig nulstilling (tæt på 0) går igennem som før. Pi'en er også rettet (Dantherm Control 1.13.0-beta.29).

## Ændret

- **Langt færre rækker i databasen.** Ventilatorernes omdrejninger, genvundet varme, eftervarmens effekt og rettelse, luftbalancen, luftmængde, SFP, genvinding, udsugningskanalens tab og filterets strøm skiftede ved hver måling (op til 21.000 rækker i døgnet hver). De viser nu gennemsnittet af det seneste minut (30 sekunder for eftervarmens effekt og rettelse) og skifter kun, når det har flyttet sig mærkbart, fx 10 o/min eller 10 W. Et rigtigt skift, fx et nyt ventilatortrin, vises med det samme. Kun visningen i Home Assistant er ændret; Pi'en og dens styring er uændret.

## 0.9.0-beta.17
Udkast til udgivelsesbeskrivelse. Versionsnummeret sættes ved udgivelsen. Ændret af Claude AI.

## Rettet

- **Forbindelsen til RS485-strømmen kan ikke længere gå i stå.** Hvis forbindelsen blev nulstillet, døde baggrundsopgaven stille, og den kom først i gang igen ved genindlæsning. Nu forbinder den igen af sig selv med stigende ventetid, og enhederne står som utilgængelige imens. Forbindelsen tjekkes nu hvert minut, så reparationsbeskeden "Ingen forbindelse" også kommer, når strømmen er helt stille.
- **Uventet fejl i forbindelsen til Pi-controlleren** fik før enhederne til at stå frosne som tilgængelige. Nu logges en advarsel, enhederne bliver utilgængelige, og forbindelsen prøves igen. Står controlleren uden svar i længere tid end 30 sekunder, regnes den for væk.
- **Reparation og ny nøgle til controlleren.** Er controlleren væk i mere end 15 minutter, kommer en klar reparationsbesked. Afviser Pi'en nøglen (401/403), starter Home Assistant selv "Godkend igen", hvor du indtaster nøglen på ny. Der kommer en særskilt reparationsbesked, hvis nøglen stadig ikke virker efter 15 minutter.
- **Genstart af Home Assistant nulstiller ikke længere målingernes alder.** Integrationen husker, hvornår hver rumføler sidst rapporterede, og sender den rigtige alder til Pi'en, hvis værdien er uændret efter en genstart. Så virker Pi'ens vagt på 3 timer også lige efter en genstart. Nye målinger tæller som friske med det samme.
- **Pi'en får rum og katalog med det samme, når den kommer tilbage** efter en genstart, i stedet for at vente op til et minut.
- **Integrationens unikke id følger adressen.** Skifter du IP eller port under indstillinger, opdateres integrationens interne id, så den gamle adresse ikke hænger fast. Findes adressen allerede i en anden indgang, får du besked. Enheds- og entitets-id'er er uændrede.
- **Forældreløse udsugningsentiteter ryddes op.** "Udsugningskanal afkøling", "Udsugningskanal andel tabt" og "Udsugningsrum temperatur" fjernes fra registret, hvis Pi'en ikke har haft en værdi til dem i 14 dage, mens controlleren er i gang. Får de en værdi igen, oprettes de på ny. Andre valgfrie entiteter røres ikke.

## Nyt

- **Dugpunkt sendes med.** Hvert rum med både temperatur og luftfugtighed sender nu dugpunktet med, og vejrdata får et udregnet dugpunkt, hvis vejrentiteten ikke har et. Det bruges til at regne udeluftens fugt om til enhedens T1. Selve omregningen og valget af kilde sker på Pi'en.
- **Slået fra som standard:** "Se en sensor som levende, når dens enhed sender andre værdier" (under controllerens indstillinger). Når den er slået til, sender integrationen også, hvor længe siden hele enheden bag hver sensor sidst rapporterede noget. Det gælder fx en PM2.5-føler, der kun melder ved ændring, mens CO2 på samme enhed melder hvert sekund. Pi'en skal kunne læse feltet, før det har virkning.

## Skal du gøre noget

- Intet er påkrævet. Pi-siden af tidsvagten og dugpunktet kræver den tilsvarende Pi-version.
- Udeluftens fugt: sæt "kilde til udeluftens fugt" til vejrentiteten på Pi'en (WebUI), så bruges dugpunktet.

## 0.9.0-beta.16

- Seksten nye diagnosesensorer viser eftervarmens model, forudsigelse og ydelse (kræver Pi 1.13.0-beta.11): styringsmetode, modelstatus, forudsagt luft om 1 og 10 minutter, laveste forudsagte luft, forudsigelsesfejl, varme pr. trin, reaktionstid op og ned, forsinkelse, rettelse, effekt (kW), energi i dag (kWh, kan bruges i energioversigten) samt tid under bund, middelafvigelse og skift pr. time over 24 timer.
- Ældre Pi-versioner sender ikke tallene: så oprettes sensorerne ikke. En sensor uden værdi vises som utilgængelig.
- Kun aflæsning; styringen er uændret. Genstart Home Assistant efter installationen. Ændret af Claude AI.

Se [release notes](docs/releases/0.9.0-beta.16.md).

## 0.9.0-beta.15

- Send for hvert rum feltet `missing_sensors` med de målingstyper (`temperature`, `humidity`, `co2`, `pm25`), hvor en valgt sensor er utilgængelig, ukendt, ikke-numerisk, uden for området eller fjernet fra HA. Typer uden valgt sensor tælles ikke med, og feltet udelades, når intet mangler.
- Vis manglende valgte sensorer på **Smart Auto input online** (attributten `manglende_sensorer`) og i diagnosticeringen.
- Pi 1.13.0-beta.5 viser advarslen; ældre Pi-versioner ignorerer feltet. Rumbeskeden er ellers uændret. Genstart Home Assistant efter installationen.

Se [release notes](docs/releases/0.9.0-beta.15.md).

## 0.9.0-beta.14

- Slå hovedenheden og Pi-controlleren op med Home Assistant's nye `async_get_device_by_identifier` inden for integrationens egen post. Det udfasede `async_get_device` (fjernes i HA 2027.8) bruges kun på HA før 2026.8.
- Identifikatorer, enhedsnavne og entity-ID'er bevares. Ingen ny Pi-version kræves. Genstart Home Assistant efter installationen.

Se [release notes](docs/releases/0.9.0-beta.14.md).

## 0.9.0-beta.13

- Send alderen på hver temperatur-, fugt-, CO₂- og PM2.5-måling fra rummene. Alderen bygger på seneste HA-rapport, og gentagen videresendelse nulstiller den ikke.
- Markér den nye aldersprotokol, så Pi 1.13.0-beta.1 kan udelade enkelte for gamle målinger og vise deres kvalitet. Ugyldige eller fremtidige tidsstempler bliver ukendte.
- Bevar kompatibilitet med ældre Pi-versioner. Entity-ID'er, rumopsætning og controllerindstillinger bevares.
- Genstart Home Assistant efter installationen. Den eksisterende indirekte HAC1-eftervarmestyring bevares; direkte 0–10 V-styring er ikke en del af opdateringen.

Se [samlede release notes, versionskrav og validering](docs/releases/0.9.0-beta.13.md).
