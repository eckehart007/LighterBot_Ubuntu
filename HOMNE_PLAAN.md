# LighterBot – tööjärg 21.12.2026

## Tänane seis (20.12.2026)
- Eelmine 6 päeva ja 7 tunni paper-test on peatatud. Serveris on vana DB varukoopia /root/lighterbot_final.sqlite3 ning /root/paper_final.json.
- Valmis uus Paper V1.3.34 pakett koos C# lähtekoodiga. 481 kontost 276 on plaanitud käivitada; 205 on arhiivis. Serveri 171 automaattesti ja täiendavad paper-kontrollid läbisid. Tegelik serveri käivitumine ja C# Windowsi kompileerimine vajavad kinnitust.
- Uues paketis on varasemate MAIN-ide ja teiste strateegiate võrdlused, madalamad ATR-katsed, 41 optimeeritud varianti, Extended Shorti, Early Bothi, Ribbon V4.1 ning Profit Depthi kontrollid. Kõik vanad andmed jäävad alles.
- MAIN 50B valitud 15 katset on paketis MAIN50B_VALIK.csv. 1m #1/#2/#6/#7/#11; 2m #12/#13/#17/#18/#22; 3m #23/#24/#28/#29/#33. Kasumlikkust tuleb kinnitada paperis; 2m variandid ei pidanud 0,015% kulule ajaloolises DD-piiri stressis vastu.
- Profit Depth: viis ajaraami (1/2/3/5/15m), igaühel algvariant ning Full-katse ja selle Close/Breakout võrdluspaar. Ära loobu strateegiaperekonnast üksiku kehva katse tõttu.
- Lisatud 1s-põhise analüüsi finalistid Extended Short 15m #772, #775 ning Early Both 15m #792.
- V12.1 suur Full simulatsioon on kasutaja arvutis töös. Täpne lõpetamise olek tuleb homme üle vaadata.

## 1. Esimene asi: paperi kontroll
- Veendu, et käib õige versioon 1.3.34-study ning 276 valitud kontot on käivitunud või põhjendatult DD-kaitsega peatunud.
- Kontrolli /dashboard/study, C# Paper Study, turu- ja depth-voogude värskust, warmup'i, ATR-i, writer queue_depth/healthy, RAM-i ja vaba kettaruumi.
- Eesmärk on järgmised umbes 7 päeva lasta andmeid koguneda, ilma reegleid jooksvalt muutmata (välja arvatud päris vead). Säilita kontode ajalugu. Järgmise testi lõpus salvesta status ja tee SQLite .backup.

## 2. Suured simulatsioonid
- Impordi lõpetanud Full-jooksu tulemuste ZIP. Kontrolli katvust, lõpufaasi ja CPU/GPU parity't. Kui jäi pooleli, jätka sama menüüvalikuga.
- Tee eraldi TOP 5m ja TOP 15m, MAIN ja non-MAIN; erista maksimaalset tootlust, WR-i, PF-i, madalat DD-d ja tasakaalustatud/stabiilset tulemust. Näita ka tehingute arvu, kulusid ja train/validation perioode.
- Käivita veel tegemata suured V12.1 jooksud (5m/15m Full ja Mixed Full 5+15/15+5, sh MAIN-ide eraldi otsingud, kui need puuduvad). Ära kuluta aega juba lõpuni tehtud jooksudele. Menüü valik sõltub hommikul tegelikust tulemuskaustast.
- Säilita Extended Short, Profit Depth, Early Both ja Ribbon V4.1 eraldi menüüvalikutena. Uuri edasi ka halva tulemusega perekondi, mille käitumisest pole veel aru saadud.
- Põhifookus 5m ja 15m. 1m andmed turuseisundi hindamiseks, 1/2/3m on eraldi uurimiskatsed. 5m breakout ja 15m close on hüpoteesid, mitte lõplik otsus.

## 3. Paranda optimeerijat 1s andmetega
- Kohalik andmetee C:\PROGS\Lighter_BTC_1s_AWS_FIX\1s_AWS. Umbes 2 GB Lighteri BTC 1s ajalugu. Ära lae kogu andmestikku chatti: anna vajadusel väiksed kokkuvõtted ja JAGA.zip.
- Ühenda täpselt samade katse-ID-de ja seadete järgi V12.1 finalistid (sh Profit Depth kõik saadaolevad 55 ja MAIN 50B tabeli 33; paperiks valitud 15 eraldi), mitte üksnes strateegia nime järgi.
- Võrdle ühisel kuupäevavahemikul, selgelt eristades Bitstampi 1m backtesti ja Lighteri 1s replaysid. Kontrolli ajatsooni, lünki, küünalde sulgumist ja signaali ajastust.
- Mõõda sisenemise/väljumise nihke mõju 0/1/2/3/5 sekundiga ning kulu 0,0064% ja 0,015% round-trip, lisaks 0,018/0,024% stress. Väldi sama kulu topeltlahutamist. 1s tehinguandmetest ei saa kindlalt tuletada orderiraamatu mahtu, rejected ega osalist täitmist; paperi logid on nende võrdlusalus.
- Testi 10% kontopõhist DD-kaitset, realistlikku SL/TP järjekorda ning 1s täitmise eeldusi. Võrdle varasema simulatsiooni 20% kaitsega eraldi.
- Lisa iga mustri kohta WR, PF, netokasum, tehingute arv, MFE/MAE võimalusel. Algne 6 mustrit, algne + kasumlikud lisamustrid, üksikute nõrkade eemaldamine ja mustrikombinatsioonid. Vali mustrid treeningul, valideeri puutumata perioodil, arvuta iga eemaldatud kombinatsioon uuesti läbi.
- Katseta varasemad avastused süstemaatiliselt: MAIN madalam ATR lävi 0,20/0,40%, 0,15–0,35% ümbrus otsingus, 30m/45m ATR, 1h ATR cap, adaptiivne ATR, SMA/ER/CHOP. Need on erinevate konfiguratsioonide variandid, mitte universaalne kohustuslik lävi. Vaata üle Early Bothi dubleeruvad otsinguteljed ja SMA100 0,020% katse.
- Arvuta paperi logidest tegelik round-trip kulu ja signaalinihe strateegia, ajaraami ning sisenemise liigi kaupa. Erista spread/depth/fees/extra slippage ja turuliikumine (drift).

## 4. Järgmise nädala otsused
- Paperi esmane 7 päeva on ainult esimene kontroll, mitte tulevase kasumi garantii.
- Ära eemalda veel optimeerimata strateegiat üksnes madala PF-i põhjal. Korduvalt kehvad, piisava valimiga variandid jäävad arhiivi.
- Eesmärk on võrrelda sama perioodi ja samu parameetreid 1m simulatsioonis, 1s replays ja paperis. Valikul arvestada netotootlust, PF-i, WR-i, DD-d, stabiilsust ning tehingute arvu.
