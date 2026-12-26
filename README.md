# Score MusicXML

Convertitore locale per spartiti stampati. Carica un PDF, confronta l’immagine di ogni pagina con lo spartito riconosciuto, scarica MusicXML o MXL. Su schermi stretti le anteprime si dispongono una sotto l’altra. Lingua italiana se il browser è in italiano, inglese altrimenti: il server invia la pagina già tradotta quando `Accept-Language` preferisce l’italiano, così il primo disegno e il titolo della scheda non passano dall’inglese.

## Avvio

Linux x86-64, CPU, [uv](https://docs.astral.sh/uv/), Node.js 22 con npm e sha256sum. Provato con Python 3.12.14 e Node 22.16.0. uv può installare Python 3.12. Il primo avvio richiede accesso a PyPI, npm e GitHub.

```sh
./setup.sh
./start.sh
```

Apri [127.0.0.1:8097](http://127.0.0.1:8097). Agli avvii successivi basta il secondo comando. Chiudi con Ctrl+C. Avvia una sola istanza sulla porta 8097. Nessuna chiave API. Setup installa anche gli strumenti di test, esegue `homr --init --no-title` e verifica i sei pesi CPU contro le impronte in `models.sha256`. Se cambiano, verificare origine e licenza prima di aggiornare le impronte.

Configurazione facoltativa, valori interi positivi. Esempio `MAX_MB=12 MAX_PAGES=6 TIMEOUT=240 TTL=300 ./start.sh`.

| Variabile | Default | Massimo | Significato |
|---|---:|---:|---|
| MAX_MB | 10 | 50 | MiB per caricamento |
| MAX_PAGES | 10 | 15 | Pagine per PDF |
| TIMEOUT | 600 | 900 | Secondi per worker, attesa in coda esclusa. Pagina densa di pianoforte circa 50 s su CPU |
| TTL | 600 | 1800 | Secondi di conservazione massima dopo la conversione sul server |

## Beta pubblica

Per un’istanza pubblica usare il servizio in `deploy/` con Python gestito da uv, Linux x86-64, systemd, Bubblewrap con namespace utente e Caddy direttamente esposto su HTTPS. Il servizio imposta `PUBLIC_BETA=1 MAX_PAGES=5 MAX_MB=10 TTL=600`. Conservare un solo processo Uvicorn su loopback con `--no-proxy-headers`. Caddy deve sovrascrivere `X-Real-IP` con l’indirizzo della connessione e `Host` con localhost. Un ulteriore proxy richiede una nuova configurazione di fiducia.

- Prima di inviare ogni PDF il browser calcola una prova SHA-256 monouso valida due minuti. Rallenta i client automatici, anche un bot può risolverla. Massimo tre conversioni accettate per ora mobile per IP (IPv6 /64), inclusi lavori annullati o falliti. Contatori pseudonimi in RAM azzerati al riavvio.
- Ogni PDF viene aperto in un nuovo sandbox senza rete. Solo la cartella di lavoro è condivisa in scrittura, su filesystem temporaneo del servizio. Un test di avvio blocca il servizio se il sandbox non funziona. Nessun ripiego sulla modalità locale.
- `deploy/release.sh` va installato fuori dal checkout come comando SSH obbligatorio per un utente dedicato senza privilegi, con solo il permesso sudo di riavviare il servizio. Richiede accesso in scrittura alla directory delle release, uv, npm, Git e curl. Il workflow richiede i segreti `VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `VPS_KNOWN_HOSTS` e la variabile di repository `DEPLOY_ENABLED=true`. Verifica il commit di main, prepara una nuova directory, riavvia e controlla i limiti. Se il controllo fallisce ripristina la release precedente, quando presente. I riavvii interrompono i lavori. Monitorare spazio libero e rimuovere manualmente le vecchie release inutilizzate.
- Prima della pubblicazione verificare limiti, indirizzo del proxy, informativa e licenze. Adattare dominio e link per altre installazioni.

## Architettura e privacy

- `app.py` gestisce FastAPI, upload binario PDF con limite durante la lettura, coda in RAM, stato, cancellazione e download. Un processo Uvicorn, un lavoro attivo, massimo otto richieste inclusi risultati conservati. Al riavvio la coda si perde.
- `worker.py` apre il PDF con PDFium, già richiesto da homr. Accetta pagine da 10 a 14.400 punti per lato, il limite PDF. Crea anteprime JPEG senza servire il PDF attivo al browser. Classifica euristicamente testo/tracciati come vettoriali, immagini come scansioni, entrambi come misti. Un logo o un livello OCR può falsare la classificazione. Entrambi i tipi usano OMR raster a 300 dpi; le pagine più grandi di A3 vengono ridotte a 5000 pixel sul lato lungo, come un A3 a 300 dpi, così memoria e tempi restano quelli di un A3. Analisi dei glifi vettoriali rinviata.
- [homr 1.0.0](https://pypi.org/project/homr/1.0.0/) dichiara Python >=3.11 e <3.16. `recognize.py` usa le API Python di homr 1.0.0 con ONNX CPU, senza OCR del titolo. Elabora le pagine in ordine conservando il metro, aggiunge `print new-page="yes"` all’inizio di ogni pagina riconosciuta successiva alla prima e usa relieur per unire le parti. I file scaricati mantengono le interruzioni. Il worker registra gli indici delle pagine incluse e comunica l’avanzamento senza salvare i log. In caso di memoria insufficiente o timeout indica la pagina in corso, se disponibile. Una pagina senza pentagrammi può essere saltata. Il selettore conserva la numerazione PDF e mostra un avviso sulle pagine saltate.
- `pedals.py` aggiunge il pedale di risonanza solo per spartiti di pianoforte con una parte. Nei PDF vettoriali legge le parentesi “Ped.” complete, una per battuta, con rilascio alla stanghetta. Su ogni altra pagina, scansioni comprese, legge dall’immagine le linee sotto il basso: gancio iniziale, tacche `^` di cambio, gancio finale, linea aperta a fine rigo che prosegue nel rigo successivo. Ogni segno va alla nota più vicina, stimata fra le teste piene con gambo della battuta in base al ritmo riconosciuto. Una linea che finisce senza gancio sotto un oggetto stampato sopra, come un QR code, prosegue solo se il rigo successivo si apre con una linea. Un rigo dubbio non riceve segni e chiude l’eventuale pedale aperto alla fine del rigo precedente. Nei righi senza linee legge i segni separati “Ped.” e “*”: il pedale parte dalla prima nota sopra “Ped.” e si rilascia alla nota o alla stanghetta più vicina a “*”; senza “*” resta abbassato anche nel rigo successivo e un nuovo “Ped.” diventa un cambio. Le due forme vengono prese dai segni nitidi che si ripetono di più nella stessa pagina e poi cercate in tutta la pagina, anche dove toccano altre note. Senza “*” basta “Ped.”, se la stessa forma compare almeno tre volte nella pagina. Un “Ped.” che non si allinea a una nota va alla nota più vicina in proporzione alla larghezza della battuta. Le scritte “con Ped.”, “Ped. simile” e “sempre simile” sotto il basso, lette con l’OCR, fanno ricambiare il pedale sul primo tempo di ogni battuta seguente fino al prossimo “Ped.” o “*”, anche nelle pagine senza segni. Servono pentagrammi orizzontali e stanghette che uniscono i due pentagrammi. Battute con sole semibrevi o note vuote non forniscono riferimenti.
- `layout.py` legge dall’immagine di ogni pagina pentagrammi, righi e stanghette per i controlli sull’output di homr. Unisce in un rigo i pentagrammi collegati da una stanghetta, raddrizza le pagine inclinate oltre 0,25°, e sulle scansioni a bassa risoluzione, dove le linee ingrandite restano chiare, ripete la lettura con una soglia più chiara se la prima non trova pentagrammi e scarta come battuta lo spazio di chiave, armatura e tempo prima di un ritornello iniziale. Un rigo che non corrisponde al MusicXML viene lasciato com’è.
- `endings.py` toglie i finali di ritornello (volte) che homr riporta ma che la pagina non stampa: nessuna parentesi sopra il pentagramma superiore in tutte le battute del finale. homr scambia talvolta un ritornello iniziale per un primo finale: se la stanghetta è doppia spessa con i due punti, il ritornello viene ripristinato.
- `clefs.py` controlla la chiave di violino all’inizio di ogni rigo: se la pagina stampa un 8 sopra o sotto la chiave e homr non l’ha letto, o il contrario, corregge la chiave e sposta di un’ottava le note di quel pentagramma fino al primo cambio di chiave; il rigo seguente riprende la chiave letta da homr. Un rigo dove la forma della chiave non è chiara resta com’è.
- `ottava.py` legge le linee di quindicesima, che homr non riconosce: una linea punteggiata sopra il pentagramma superiore o sotto quello inferiore, con l’etichetta “15” letta dall’OCR, sposta di due ottave le note che copre e aggiunge l’indicazione 15ma o 15mb. La linea può proseguire nel rigo seguente. Dove homr ha già letto un’ottava sullo stesso pentagramma non cambia nulla.
- `words.py` legge le scritte con l’OCR che homr installa già (RapidOCR, modelli inclusi nel pacchetto, nessun download). Lavora solo sulle fasce sotto il basso nelle pagine con segni di pedale e sui piccoli riquadri all’inizio delle linee punteggiate: qualche secondo per pagina.
- `worker.py` toglie anche un cambio di tempo quando nessuna battuta successiva lo riempie e almeno tre quarti riempiono il tempo precedente. Succede con tempi diversi fra i pentagrammi, come 12/8 sopra C: homr ne legge uno solo per rigo. Il risultato resta nel tempo precedente con le terzine, il tempo del pentagramma superiore non viene stampato.
- Limiti di homr noti: alterazione sopra un ornamento (diesis sopra `tr`) non letta; trillo e mordente superiore (zig-zag) letti entrambi come trillo.
- `schema/` contiene gli [XSD W3C MusicXML 4.0](https://github.com/w3c/musicxml/tree/v4.0/schema) con avvisi originali. lxml risolve gli import localmente. Sono richiesti score-partwise, XML valido, nessuna DTD o risorsa esterna e almeno una nota intonata. Il controllo segnala anomalie di metro, durata, voci, accordi, pentagrammi e lunghezza delle parti. All’inizio di un rigo o di una pagina riunisce i riavvii identici di ottava sullo stesso pentagramma, anche dopo uno stop nello stesso punto. Conserva altezze, durate e indicazioni con offset. Il report conta i riavvii riuniti, segnala sovrapposizioni residue e segnala incompatibilità grafiche osservate in MuseScore 3 per arpeggi senza direzione e stanghette doppie spesse. Questi avvisi non modificano le note. Anacrusi o cambi complessi possono generare falsi positivi. Il totale battute è il massimo fra le parti. Le pause non contano come note. MXL include mimetype non compresso, META-INF/container.xml e lo stesso XML.
- `web/` usa JS e OpenSheetMusicDisplay 3.0.0 servito localmente. Il browser richiede i file con un token casuale per lavoro in un header, crea URL blob e chiede subito la cancellazione al server. I blob rimangono nella pagina fino a nuova selezione o chiusura. Un errore di rendering viene mostrato anche con XSD valido. Se annulli durante l’upload la richiesta di cancellazione parte appena disponibile il token. `web/manifest.webmanifest` rende la pagina installabile sullo smartphone con nome e icona: le PNG (192, 512, maskable 512 e `apple-touch-icon.png` 180 per iOS) si rigenerano da `favicon.svg` e `icon-maskable.svg` con `rsvg-convert -w N -h N`. Nessun service worker: la conversione avviene sul server, quindi l’app non funziona offline.
- In modalità locale, solo loopback, header personalizzato obbligatorio, nessun CORS, token assente da URL e log. Directory privata per lavoro rimossa a fine elaborazione, errore o annullamento. Timeout e annullamento terminano il gruppo di processi. Limiti Linux per processo di 6 GiB di spazio virtuale e 32 MiB per file. Dopo arresto forzato del server possono restare directory temporanee. Per evitare che le allocazioni native esauriscano lo spazio virtuale sui PDF multipagina, il processo usa `MALLOC_ARENA_MAX=2` e `OPENCV_FOR_THREADS_NUM=2`. Il worker ha gli stessi permessi OS del server. Per uso pubblico servono isolamento senza rete, quote, autenticazione, limiti per utente, pulizia dopo crash e revisione delle licenze. Usare solo PDF autorizzati.

## Confronto pagina per pagina

Il selettore PDF cambia entrambe le colonne e riparte dall’alto. L’intestazione indica le battute della pagina. OSMD legge lo spartito intero per mantenere il contesto musicale, mostra solo l’intervallo selezionato e usa le interruzioni di rigo riconosciute da homr. La larghezza di incisione si adatta alla densità prima di ridimensionare l’SVG. Lo scorrimento è sincronizzato nei due sensi.

Il worker cerca gruppi regolari di cinque linee nell’anteprima PDF. Quando numero di pentagrammi e spazio disponibile coincidono, la vista centra ogni sistema sulla posizione originale. Altrimenti conserva la spaziatura di OSMD. Scansioni inclinate, righi corti e omissioni OMR possono impedire l’allineamento. Le singole note e le stanghette possono avere spaziature diverse. Le conversioni precedenti prive dei cambi pagina vanno ripetute.

## Test riproducibili

Servono Inkscape per generare PDF e Google Chrome per Playwright. MuseScore 3 è facoltativo. Dalla radice, con server avviato in un altro terminale e limiti predefiniti, eseguire in ordine.

```sh
. .venv/bin/activate
python -m tests.samples
python -m tests.check
python -m tests.beta
python -m tests.seo
python -m tests.language
# Linux con Bubblewrap e namespace utente abilitati
python sandbox.py
python -m tests.public_browser
python -m tests.octaves
python -m tests.pedals
python -m tests.endings
python -m tests.clefs
python -m tests.ottava
python -m tests.meters
TIMEOUT=1 TTL=1 python -m tests.edges
python -m tests.browser
sh tests/muse.sh
python evaluate.py samples/ode.musicxml samples/ode/score.musicxml
ruff check *.py tests
node --check web/app.js
```

I campioni generati in `samples/` sono esclusi da Git. Verovio e Inkscape creano PDF da riferimenti indipendenti. La suite ASGI usa homr reale e controlla anche coda, annullamento, token errato, tipi, dimensioni, troppe pagine, PDF tronco, upload vuoto e pagina bianca. Il test separato forza timeout, scadenza, avvisi e XML non valido. Starlette avvisa che il supporto TestClient con httpx verrà rimosso. Migrare a httpx2 al prossimo aggiornamento delle dipendenze di test.

`evaluate.py atteso.musicxml ottenuto.musicxml` allinea le note per distanza di modifica, normalizza le durate in quarti e ordina le altezze all’interno di ogni accordo. Accuratezza = corrette / (attese + extra). Un errore sia di durata sia di altezza conta come una sola sostituzione. Limite di 16 milioni di coppie. Confronta ordine XML delle parti e delle voci, senza valutare pause, legature, ritornelli, assegnazione alle voci o resa grafica.

## Licenze

Codice del progetto: [AGPL-3.0](LICENSE).

Uses homr (https://github.com/liebharc/homr), licensed under AGPL-3.0.

- [AGPL §13](https://www.gnu.org/licenses/agpl-3.0.html#section13) e [permesso aggiuntivo](https://github.com/liebharc/homr/blob/main/LICENSE_EXCEPTION.md). Qui la CLI è invocata senza modifiche. Il permesso per moduli indipendenti riguarda il codice in homr/, richiede attribuzione e rispetto delle condizioni sul sorgente nella distribuzione. Se si modifica la libreria e gli utenti vi interagiscono via rete, offrire loro il sorgente corrispondente della versione modificata. Il training resta escluso dal permesso.
- [Pesi homr](https://github.com/liebharc/homr/blob/main/LICENSE_WEIGHTS.md) dei contributori homr, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), invariati, scaricati separatamente. Mantenere attribuzione, indicare modifiche e condividere eventuali adattamenti distribuiti con la stessa licenza. La [FAQ ufficiale](https://github.com/liebharc/homr/blob/main/LICENSE_FAQ.md) segnala incertezze sui dati di addestramento e sui backbone ImageNet. Verifica legale prima dell’uso commerciale.
- [Inventario delle licenze dichiarate](licenses.md) dei pacchetti Python e npm, inclusi strumenti di test. OSMD BSD-3-Clause, VexFlow MIT e [avvisi frontend](web/licenses/). Conservare anche le licenze dei componenti nativi inclusi nelle wheel, in particolare PDFium, OpenCV e ONNX Runtime. Schemi W3C sotto [Community Final Specification Agreement](https://www.w3.org/community/about/agreements/final/). Inkscape GPL e MuseScore GPL sono strumenti esterni usati dai test. Inventario basato sui metadati, senza audit legale completo delle dipendenze native.
