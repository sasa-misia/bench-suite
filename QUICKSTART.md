# Guida rapida

Lo stesso contenuto, sempre aggiornato, è nel terminale: `.\bench.ps1 help`.

## 1. Avviare

Serve solo la cartella del progetto e, la prima volta, la connessione a Internet. Niente da
installare, niente privilegi di amministratore: i pochi test che ne hanno bisogno (verifica del
sistema, latenza dei driver) li chiedono con la finestra di Windows solo per il loro passo, e il
terminale dice subito prima quale programma parte e cosa fa; rispondere No salta solo quel test.

**Con la finestra (Windows)**: aprire `bench-suite.exe`, scegliere livello e moduli, premere Avvia. La
prima apertura scarica Python e le librerie. L'exe non è firmato: se Windows mostra "PC protetto",
*Ulteriori informazioni* → *Esegui comunque*; un antivirus può chiedere conferma. Per togliere
tutto basta cancellare l'exe e la cartella `bench-suite` accanto (dentro ci sono i risultati).

**Dal terminale**: aprirlo **nella cartella del progetto**.

| Voglio… | Windows | Linux / macOS |
| --- | --- | --- |
| sapere come sta il PC (2-3 min) | `.\bench.ps1 scan --open` | `./bench.sh scan --open` |
| un controllo rapido di tutto (circa 12 min) | `.\bench.ps1 run --level quick --open` | `./bench.sh run --level quick --open` |
| confrontare due PC, o prima/dopo una modifica | `.\bench.ps1 run --level standard --label studio --open` | `./bench.sh run --level standard --label studio --open` |
| solo un modulo | `.\bench.ps1 run --domains audio` | `./bench.sh run --domains audio` |
| solo un test | `.\bench.ps1 run --only cpu.7zip` | `./bench.sh run --only cpu.7zip` |
| vedere cosa è cambiato | `.\bench.ps1 compare previous latest --open` | `./bench.sh compare previous latest --open` |

Se PowerShell blocca gli script (succede su un PC nuovo): usare `bench.cmd` con gli stessi comandi, per
esempio `bench.cmd run --level quick --open`.

### Quale livello

- **standard** su ogni PC da confrontare: è il livello del confronto. Si confronta solo standard
  con standard.
- **quick** per un controllo veloce dello stesso PC (prima/dopo una modifica): i numeri sono
  meno stabili, non servono a confrontare PC diversi.
- **deep** non serve per la panoramica: misura le stesse cose più a lungo (ore, download grandi).
  Usarlo per un problema preciso, limitato al modulo che interessa:
  - il PC rallenta dopo minuti di lavoro (calore): `run --level deep --domains cpu,gpu`;
  - crepitii audio rari, che compaiono dopo un po': `run --level deep --only audio.dsp_rt`;
  - rendering 3D o AI locale grande come lavoro principale: `run --level deep --domains render,ai`.

## 2. Prima di una run

- Chiudere i programmi pesanti (browser, giochi, Docker): la suite elenca chi consuma di più.
- Collegare l'alimentatore, non usare il PC durante i test, non lasciarlo andare in sospensione.
- Una run alla volta. Si interrompe con Ctrl+C: i test già finiti restano salvati.

## 3. Leggere i risultati

Il report è in `.bench/results/<nome-pc>-<id>/<data>_<ora>_<livello>_<cosa>/report.html` (l'id distingue due PC con lo stesso nome). In cima ci
sono il punteggio (100 = run di riferimento), il confronto con gli altri PC e i problemi trovati,
dal più grave, con la guida per risolverli. Per scegliere il riferimento:
`.\bench.ps1 config reference latest`. Se un test fallisce il dettaglio è in
`logs/run.log`, nella stessa cartella.

## 4. Aiuto nel terminale

```powershell
.\bench.ps1 help                # guida, comandi e moduli
.\bench.ps1 help audio          # i test di un modulo
.\bench.ps1 help audio.dsp_rt   # cosa misura, quanto dura, cosa scarica
.\bench.ps1 help run            # tutte le opzioni di un comando
```

Lingua: `--lang it` o `--lang en` su qualsiasi comando; `config lang it` la salva.

## 5. Da chiavetta o disco esterno

Funziona, e viene segnalato all'avvio. Per misurare il PC e non la chiavetta, i file temporanei e
gli strumenti in uso vanno in una cartella del disco interno dal nome esplicito,
`bench-suite-temp-safe-to-delete-<numero>`, cancellata alla fine. Risultati e download restano
sulla chiavetta. Con `--temp-dir CARTELLA` si sceglie dove; con `--drive E` si misura proprio la
chiavetta.

## 6. Cosa resta sul PC

- Tutto sta in `.bench/` dentro il progetto; i file temporanei in `.bench/temp-safe-to-delete/`,
  cancellata alla fine di ogni run, anche se fallisce.
- A fine run, anche in caso di errore, sono elencate le cartelle usate. Se una non si riesce a
  cancellare viene indicato quale, e che si può eliminare a mano.
- Dopo uno spegnimento improvviso ci pensa la run successiva, oppure `.\bench.ps1 clean`.
- `.\bench.ps1 clean --downloads` cancella anche strumenti e modelli scaricati.
- Per rimuovere tutto: cancellare la cartella del progetto.

Non dipendono dalla suite e restano le tracce che il sistema operativo tiene di qualunque
programma: registro eventi, Prefetch, cache degli shader del driver video, cronologia
dell'antivirus.
