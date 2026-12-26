# bench-suite

Benchmark modulari e ripetibili per capire **quanto vale davvero un PC negli usi reali** —
audio real-time e produzione, gaming e GPU, rendering e video, elaborazione dati,
programmazione, AI locale, oltre a CPU, memoria, archiviazione e rete — e **cosa non funziona e
come sistemarlo**.

- **Gira su qualsiasi PC**: il launcher scarica tutto ciò che serve (uv, Python, librerie,
  strumenti, modelli) nella cartella locale `.bench/`, non tracciata. Niente installazioni di
  sistema, niente privilegi di amministratore: i pochi test che ne hanno bisogno li chiedono con
  la finestra di Windows, solo per il loro passo, dicendo prima nel terminale cosa fanno.
- **Numeri oggettivi e affidabili**: ogni misura è ripetuta; il report mostra mediana,
  intervallo di confidenza e segnala le misure instabili. Prima di ogni test il runner
  aspetta che la macchina sia a riposo e registra le condizioni (carico di fondo, batteria, RAM).
- **Carichi reali**: strumenti standard del settore con versioni e checksum fissati
  (7-Zip, DiskSpd, ffmpeg, Blender Open Data, llama.cpp, PresentMon, DuckDB TPC-H…), risultati
  confrontabili anche con i database pubblici.
- **Diagnosi**: ogni problema rilevato riporta evidenza, fonte della soglia e una guida passo
  per passo, con come tornare indietro e come verificare.
  Il programma non modifica mai le impostazioni del sistema.

## Uso rapido

Passi, consigli e uso da chiavetta: **[QUICKSTART.md](QUICKSTART.md)**. Nel terminale: `help`.

**Con la finestra (Windows)**: scaricare `bench-suite.exe` dalle
[Release](https://github.com/sasa-misia/bench-suite/releases), copiarlo in una cartella vuota e aprirlo
(non è firmato: se Windows avvisa, «Ulteriori informazioni» e «Esegui comunque»). Si scelgono
livello, moduli e test, si segue l'avanzamento, si aprono e si confrontano i risultati. L'exe
contiene la suite e la mette in una cartella `bench-suite` accanto a sé; Python e gli strumenti
li scarica quando servono. Per crearlo dal codice: `.bench\venv\Scripts\python scripts/build_app.py` (finisce in `dist\`).

**Dal terminale**, Windows (PowerShell):

```powershell
.\bench.ps1 run --level quick --open
```

Linux / macOS:

```sh
./bench.sh run --level quick --open
```

Su un PC Windows nuovo PowerShell può bloccare gli script: `bench.cmd` accetta gli stessi comandi
(`bench.cmd run --level quick --open`) e funziona sempre. Con un doppio clic esegue il livello
standard e apre il report.

| Comando | Cosa fa |
| --- | --- |
| `run --level quick` | controllo di salute di questo PC in 10–15 minuti, senza download grandi; numeri troppo instabili per confrontare PC diversi |
| `run --level standard` | il confronto di riferimento tra PC: il livello da usare su ogni PC (la durata stimata è nel piano all'avvio) |
| `run --level deep` | le stesse misure, più lunghe, e download grandi (Blender, LLM 8B): ore. Solo per un problema preciso, con `--domains` o `--only` (vedi la [guida rapida](QUICKSTART.md#quale-livello)) |
| `run --domains audio,cpu` | solo alcuni domini; `--only id1,id2` singoli benchmark; `--exclude` |
| `run --label "dopo-bios"` | etichetta nel nome della cartella dei risultati |
| `run --drive D` | unità su cui fare i test di archiviazione |
| `run --audio-loopback` | latenza reale della scheda audio (cavo da un'uscita a un ingresso) |
| `run --game-process gioco.exe` | frame time di un gioco in esecuzione (PresentMon) |
| `help`, `help audio`, `help cpu.7zip` | guida rapida; aiuto su un comando, un modulo o un test (anche `--help`: `audio --help`) |
| `clean` | elimina i file temporanei lasciati da una run interrotta (mai i risultati) |
| `list` | domini, benchmark, download necessari |
| `runs` | run salvate |
| `pc` | dice se il PC è pronto per una run adesso: memoria libera, CPU occupata, alimentazione |
| `compare previous latest --open` | confronto A/B (anche più di due run; la prima è il riferimento) |
| `report latest` | rigenera il report |
| `fetch --level deep --yes` | scarica in anticipo tutto, per usare poi un PC offline (`--offline`) |
| `scan --open` | fotografia dello stato del PC: hardware, app in background, avvio, spazio, eventi, programmi installati |
| `config reference latest` | la run che vale 100 nei punteggi (senza, lo diventa la prossima run completa di ogni livello) |
| `--lang it` / `--lang en` | lingua di terminale e report per un comando (vale per tutti i comandi) |
| `config lang it` / `config lang auto` | salva la lingua (`auto` = quella di sistema, predefinita) |

## Dove finiscono i risultati

```
.bench/results/<nome-pc>-<id>/<data>_<ora>_<livello>_<cosa>[_<etichetta>]/
  report.html   report.md   run.json   logs/run.log   raw/<benchmark>/
```

`<cosa>` dice che cosa è stato eseguito: `completa`, i moduli (`audio`, `audio-cpu`), un test
(`cpu.7zip`) o quanti (`3-moduli`, `2-test`). Esempio: `2026-12-22_10-30_quick_completa_studio`.
Le cartelle create prima della versione 0.3.0 tengono il nome che hanno.

Durante la run il terminale mostra ogni passo, il tempo trascorso e la stima del tempo residuo;
`logs/run.log` registra tutto (condizioni misurate, comandi eseguiti, download, errori con il
dettaglio) per capire dove e perché qualcosa è andato storto. Il report di una run passata si
può rigenerare in un'altra lingua: `report latest --lang en`.

Formato completo: [docs/results-format.md](docs/results-format.md). Domini e benchmark:
[docs/domains.md](docs/domains.md).

## Come leggere i risultati

- **Mediana** = valore tipico; **±%** = intervallo di confidenza della mediana (con la
  confidenza effettiva, che dipende dal numero di ripetizioni); **instabile** = la variabilità
  supera il 5%: ripetere a PC fermo e collegato alla corrente. Per le serie di osservazioni (ping,
  secondi di carico continuo) si mostra l'intervallo p5–p95, non una confidenza.
- Nel **confronto** una differenza conta solo se supera il rumore di misura (10%) e gli
  intervalli di confidenza non si sovrappongono; si confrontano solo misure con lo stesso carico
  di lavoro (stesso livello e parametri), non se un solo PC era a batteria o se altri programmi
  occupavano la CPU. Per differenze più piccole ripetere le prove a PC fermo. Il **punteggio** è relativo a
  una run di riferimento: 100 = uguale, 120 = 20% meglio (media geometrica per test, modulo e
  totale). Non è una scala assoluta: due PC si confrontano con lo stesso riferimento.
- Per vedere più PC nello stesso report basta copiare le loro cartelle in `.bench/results/`.
- I risultati valgono per lo stato in cui è il PC (piano energetico, antivirus, driver): il
  report li elenca, per confrontare situazioni equivalenti.

## Licenza

Libero da usare, modificare e condividere: [licenza MIT](LICENSE). `bench-suite.exe` contiene anche
componenti di altri autori: le loro licenze sono in `THIRD_PARTY_LICENSES.txt` e
`RUST_STANDARD_LIBRARY_LICENSES.html`, accanto all'exe e nella cartella `bench-suite` che crea. Gli strumenti scaricati durante i test (ffmpeg, Blender,
modelli AI…) mantengono la propria licenza.

## Per chi sviluppa

```powershell
.\bench.ps1 check        # formattazione, lint, tipi, test, convenzioni
```

Istruzioni per agenti e sviluppatori: [AGENTS.md](AGENTS.md); documentazione: [docs/](docs/README.md);
aggiungere un benchmark: [docs/adding-a-benchmark.md](docs/adding-a-benchmark.md).
