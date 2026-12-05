# LighterBot V1 — PAPER ONLY

Eraldi projekt StockBot V8 kõrval. **Ei saada pärisordereid ega vaja walleti/API privaatvõtmeid.**

## Sisu

- `server/strategy.py`: muutmata külmutatud Pattern Breakout uurimismootor (6 mustrit, Profit Only / Always, 7R, 0.1% SL buffer, 2% risk, 1×).
- `server/paper.py`: samade mustrireeglitega sündmuspõhine paper trading, kaks sõltumatut 1000 USDC kontot.
- `server/app.py`: Lighteri avalik REST (BTC perpetual market ID avastamine), read-only WebSocket (trade ja ticker), FastAPI HTTP, SQLite.
- `deploy/lighterbot.service`: eraldiseisev systemd teenus, port 8001 (ainult localhost).
- `data/`: kasutaja antud Bitstampi 2025 BTCUSD 1m CSV, mitte Lighteri ajalooline feed.
- `tests/`: paper trading'u ühiktestid.
- `backtest_reference.txt`: tegelikult käivitatud ajaloolise võrdlustesti väljund.

## 1. Ubuntu paigaldus

Paki ZIP lahti. Laadi LighterBot_Ubuntu kausta sisu WinSCP abil serveri `/opt/lighterbot/` kausta. Käivita root või sudo õigustes:

```bash
sudo apt update
sudo apt install -y python3-venv libgomp1
sudo adduser --system --group --no-create-home lighterbot
cd /opt/lighterbot
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r server/requirements.txt
sudo install -d -o lighterbot -g lighterbot /var/lib/lighterbot
sudo install -o lighterbot -g lighterbot -m 0640 data/BTCUSD_bitstamp_1min_2025.csv /var/lib/lighterbot/
sudo cp deploy/lighterbot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lighterbot
sudo systemctl status lighterbot
curl http://127.0.0.1:8001/status
```

Kui `adduser` teatab, et kasutaja juba eksisteerib, jäta see samm vahele. Kui Python 3.14 jaoks puudub ühilduv NumPy/Numba wheel, kasuta serveris saadaolevat toetatud Python 3.12 või 3.13 versiooni ja loo venv sellega. Ära paigalda Torch/CUDA pakette. Olemasolevat `/opt/aktsiabot` ega `aktsiabot-heartbeat` teenust ei muudeta. Kontrolli vaba kettaruumi (`df -h`), sest market data koguneb.

Logi: `sudo journalctl -u lighterbot -f`.

## Windowsi kliendiga ühendamine

Windowsi klient on eraldi paketis `LighterBot_Windows.zip`. API kuulab aadressil `127.0.0.1:8001`; kasuta SSH tunnelit. Ära ava porti 8001 internetti.

## 3. Kasutamine

Dashboard näitab turuühendust, bid/ask, spreadi ja mõlemat kontot. Market Data lehel saab laadida viimased 300 hinnasämplit ja suletud küünalt. Paper Trading lehel Start Profit või Always (või mõlemad). Stop peatab uued sisenemised, kuid jätab olemasoleva positsiooni kaitse aktiivseks. Close peatab sisenemised ja ajastab paper-market väljumise; Reset kustutab selle konto tehingud, lubatud ainult suletud positsiooniga. Pärast serveri restarti on uued sisenemised peatatud; avatud virtuaalpositsioon säilib. Feed'i katkemisel ei sünteesita täitmisi. Esimene osaline minut jäetakse kõrvale ja oodatakse vähemalt kolme täielikku küünalt.

Backtest: vali failinimi (serveri data kaustas), timeframe (60 jagaja), kogukulu protsent; Run both. `Legacy fills` taastab võrdlustesti ajaloolise TP täitmismudeli. `Delayed entry` viivitab sisenemist järgmise minuti avamiseni, see ei modelleeri 300 ms. Strategy Settings: Load settings, muuda JSON-i, Apply JSON; enne tuleb kontod peatada, sulgeda ja reset'ida. `extra_slip_pct` on lisalibisemine *ühe orderi kohta* paper trading'us, bid/ask spread on juba hinnas. Backtesti `cost_pct` on mõlema tehingupoole kogukulu, millele lisandub seadete börsitasu per side. Hoia leverage 1× (koodis fikseeritud).

## 4. Võrdlustest

```bash
cd /opt/lighterbot
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python server/strategy.py /var/lib/lighterbot/BTCUSD_bitstamp_1min_2025.csv --costs .01 --legacy-fills
```

Kontrollkeskkonnas läbisid 3 ühiktesti ning HTTP smoke test. 525600 minuti peal kordusid Profit Only +27149.505512% ja Always +41697.548765%. Need on optimistlikud OHLC backtestid, mitte tõendatud pärisraha tootlus. 0.01% on hinnanguline kogukulu, mitte mõõdetud Lighteri kulu.

## 5. Teadaolevad piirangud

- Live WebSocket ja REST ei ole siinses keskkonnas võrguühenduseta testitud. Lighteri skeemid põhinevad avalikul dokumentatsioonil: https://apidocs.lighter.xyz/docs/websocket-reference ja https://github.com/elliottech/lighter-python. Server näitab ühendusvigu `/status` kaudu; kui market discovery ei leia BTC perpetualit, ei tee ta tehinguid.
- C# lähtekoodi pole siin kompileeritud (.NET SDK puudub); Windowsis tuleb build üle kontrollida.
- Paper kasutab parimat bid/ask taset ning selle nähtavat mahtu, mitte kogu order book'i sügavust. Täitmiseks oodatakse pärast seadistatud viivitust uut kehtivat hinnapakkumist; ebapiisava mahu korral sisenemine jäetakse vahele ning väljumine jääb ootele. Osalisi täitmisi, hinnasammu, börsi min orderit, funding'ut ja likvideerimist ei modelleerita. 300 ms on modelleeritud viivitus, mitte mõõdetud garantii. Paper ja OHLC backtest erinevad täitmismudelilt.
- SQLite salvestab suletud küünlaid, umbes 1 s hinnasämpleid, tehinguid ja konto olekut; täielikke tick-andmeid ega kogu order book'i ei arhiveerita. V1 ei sisalda ajalooliste Lighteri küünalde allalaadijat. Tee andmebaasi varukoopiaid; automaatset säilituspoliitikat ei ole.
- Riskipiir 2% kirjeldab algse stopi teoreetilist riski enne kulusid. Tegelik kahjum võib olla suurem; shorti likvideerimine ei ole modelleeritud. Ei ole mõeldud pärisrahaga kauplemiseks.
