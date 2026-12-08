# Changelog – Ryzen 9000 Sweet-Spot Tuner

## v1.1.3-alpha (2026-12-08) – Feld-Forensik (28 Logs, 9950X): Hard-Lock-Schleife behoben

**Befund aus 28 echten Feld-Logs (`v1.1.0` + `v1.1.2-alpha`, PDX-Enigma, 9950X, PBO +200 MHz / 5950 MHz, Curve Shaper = Auto):**
* `Quick_Check.bat` (`v1.1.2-alpha`) war zu 100 % grün (`zen5_stress 2.1.1`, `zen5_smu_bridge 1.1.1`, `165,5 / 164,4 GOPS` auf C0/C8).
* `[RESUME]` und `Crash Guard` funktionierten zuverlässig, lieferten aber 16+ Hard-Locks bis C7. Gemessene echte CCD0-Wände: `C1=-26`, `C2=-26`, `C4=-50`, `C5=-26`, `C0=-32`, `C3=-47`, `C6=-50` — stark individuell pro Kern, nicht streng linear zum CPPC-Rang.
* **5 Ursachen eindeutig nachgewiesen:**
  1. `zen5_stress 2.1.1` (`quick`) übersah echte Zen-5-CO-Wände um bis zu 24 Punkte (32–64 KB L1/L2-Buffer ohne L3/DRAM-Streaming) und marschierte blind bis `-50`.
  2. `deep_edge` startete **Prime95 SSE vor y-cruncher**. `y-cruncher` fing instabile Kerne fast immer in 1–5 s sauber ab (`0xC0000005` / `ConvolutionFailedException`), während `Prime95` bei 15–24 Punkten Overshoot hart einfror.
  3. `Crash Guard (+3)` + `EDGE-BACKOFF (+3)` erzeugten eine 4–6-Reboot-Treppe pro engem Kern (`-50 → -47 → -44 → -41 → -38 → -35 → -32 → -29`).
  4. Lineare Interpolation startete Silver-Kerne (`C5` bei `-34`, `C0` bei `-38`) direkt *unterhalb* ihrer echten Wand (`-26` / `-32`).
  5. `AutoTuner.log()` schrieb ohne `os.fsync()` → 11 von 28 Logs endeten nach Hard-Locks mit `\x00`-Nullbytes; Step 1/2 loggte geprüfte CO-Stufen nicht mit.

### Fixes (`SmartEngine 1.1.3`, `zen5_stress 2.2.0`, `autotuner.py`, `stress_pack.py`)
* **Schnelle `y-cruncher`-Probe direkt in Step 1 & Step 2 (`BKT/VT3/SFTv4`, 12–15 s):** Fängt echte Wände wie `-26` / `-32` sauber bei `-29` / `-34` in 1–5 s ab, bevor die Suche jemals `-35..-50` erreicht. Ist `y-cruncher` nicht installiert, geht die gesparte Zeit automatisch in `zen5_stress`.
* **Reihenfolge gedreht (`deep_edge` & Phase-5-Validierung):** `y-cruncher` läuft jetzt **vor** `Prime95`. `Prime95` sieht nie wieder unbestätigte Werte tief unter der Wand.
* **Sicherer Start von oben (`-10`, nicht-Anker max. `-15`) + kleinere Schritte (`-5` bis `-25`, `-4` bis `-35`, `-3` darunter):** Kein Kern springt mehr blind in eine Hänger-Zone.
* **Eskalierender Crash-Guard & schneller AV-Backoff:** `+5` beim ersten Hard-Lock eines Kerns, `+8` bei wiederholtem Lock; `+5` bei sofortigem `y-cruncher`-Absturz (`< 8 s` oder `0xC0000005`). `floor_base_reserve` greift nur noch beim echten `-50`-Floor (Crash-Ceilings erhalten sauber `+reserve + extra + 1`).
* **`zen5_stress 2.2.0` (`bigmul_int` + `vt3_stream`):** Zwei neue fehlererhaltende Kernel — 128-Bit-Carry-Chain-Multiplikation bei Fmax (`bigmul_int`, BKT-inspiriert) und 16-MB-L2/L3-Streaming mit AVX-512/AVX2-FMA, Cross-Lane-Permute und Readback-Verify (`vt3_stream`, VT3-inspiriert), beide in `quick` und `full`.
* **Crash-sicheres Logging & Resume-Speedup:** `flush()` + `os.fsync()` nach jeder Logzeile, klares `[PROBE]`/`[BISECT]`-Logging, Phase-2-Referenztakte im Resume-Cache (spart ~25 s pro Resume).

### Verifikation
* `tests/kernel_check.cpp`: Alle Kernel inkl. `bigmul_int` und `vt3_stream` **100,0 % (45/45)** Fehlerinjektion + 100 % Determinismus.
* `tests/run_sim.py` (8 Seeds × 3 Presets): **0/128** unsichere Kerne in allen 3 Presets (`Standard` & `Safest` **0** Validierungs-Korrekturen; `148,0 min` vs. UI-Schätzung `154 min`).
* PDX-Enigma-Siliziummodell (reale CCD0-Grenzen, pessimistischer `quick`-Wert): Hard-Locks sinken von Ø **11,8 → 2,6 (−78 %)**, inkl. Läufen mit **0 Hard-Locks**.

## v1.1.2-alpha (2026-12-07) – Downloads: Zertifikatsfehler behoben

**Befund (Entwickler-PC, v1.1.1):** „Prime95 download failed: … CERTIFICATE_VERIFY_FAILED … unable to get local issuer certificate“.

* **Ursache:** Python unter Windows vertraut nur den Stammzertifikaten, die **bereits** im Windows-Zertifikatspeicher liegen. Windows lädt fehlende Stammzertifikate nur bei eigenen Verbindungen nach (Edge, Schannel), Python tut das nie. `download.mersenne.ca` nutzt die neue Let's-Encrypt-Kette (YR1 → ISRG Root YR → ISRG Root X1), `www.mersenne.org` Sectigo R46. Fehlt die Wurzel lokal, scheitert der Download. Der Cloud-Test hatte das nicht gezeigt, weil dort ein Proxy mit eigener CA dazwischen sitzt.
* **Fix (`stress_pack.py`):**
  * Alle Downloads nutzen Windows-Speicher **plus** das certifi-Stammzertifikat-Bündel (Mozilla). Es wird von `Build_Windows.bat` installiert (falls nötig) und in die EXE gepackt.
  * Meldet Python trotzdem einen Zertifikatsfehler, lädt das Tool über Windows selbst (`curl.exe`, sonst PowerShell). Windows prüft das Zertifikat dabei selbst und holt fehlende Stammzertifikate nach.
  * Die Zertifikatsprüfung wird **nie** abgeschaltet.
  * Scheitern beide Wege, nennt die Meldung die üblichen Ursachen (Datum/Uhrzeit, HTTPS-Scan des Virenscanners, Proxy).
* Gilt für alle Downloads: Prime95, y-cruncher, PawnIO, RyzenSMU.bin.
* **Geprüft:** Mit leerem Zertifikatspeicher tritt exakt der gemeldete Fehler auf. Mit certifi laden download.mersenne.ca, www.mersenne.org, github.com und numberworld.org über ihre echten Zertifikate. `tests/test_stress_pack.py` hat 8 neue Prüfungen für den Ausweichweg (alle 23 grün).

## v1.1.1-alpha (2026-12-07) – Erkenntnisse aus dem ersten echten Voll-Lauf (9950X, PDX-Enigma)

**Befund des Testers (v1.1.0):** Stabilitätsprüfung seiner BIOS-Werte 10 min stabil. Im Voll-Lauf ging die Suche bei C1 (CPPC #14, BIOS -12) bis -44. Der Tiefentest fand AI-GEMM-Fehler bei -44/-42/-40 und ging in +2-Schritten zurück, bei -38 kam dann unter y-cruncher ein harter Hänger (14 %). Der Crash-Schutz hat korrekt gelernt („Core 1 at CO -38“). Danach Curve Shaper auf Auto gestellt, der Lauf kam weiter.

### Ursache und Fixes
* **Stress-Engine 2.1 – Mischmodi `quick`/`full` waren zu 98 % Leerlauf.** Jeder Durchlauf rief jeden Kernel nur einmal auf (Mikrosekunden), die Übergangs-Pausen dauerten aber 2–95 ms. Gemessen: `quick` 0,11 statt 44 GOPS (≈ 0,25 % Last). Die 15-s-Suchtests ließen dadurch viel zu tiefe Werte durch. Jetzt bekommt jedes Muster eine Zeitscheibe von 100 ms (wiederholte, geprüfte Aufrufe), dazu eine Pause + 15-ms-Boost-Burst als Übergang. Ergebnis: **≈ 95 % Last** (46 von 48 GOPS). Die Modi `transients`/`core_hop` bleiben absichtlich leerlauflastig.
* **Kleinere Suchschritte:** -5 bis -30, dann -4 bis -38, dann -3 (vorher immer -8). Eine Probe landet nie mehr als 4 Stufen hinter dem letzten bestandenen Wert. Jede Stufe jenseits der Grenze erhöht das Risiko eines harten Hängers, den kein Bit-Check fangen kann.
* **Tiefentest geht nach einem Fehler +3 statt +2 zurück.** Der Wert direkt über einem Fehler ist die typische Hänger-Zone.
* **Standard: Tiefentest an der Grenze jetzt für alle 16 Kerne** (vorher nur Risiko-Kerne). Laufzeit ca. 2 h 20 min statt 2 h 10 min.
* **Fortsetzen nach Hänger/Stopp (neu):** Grundlinie, gemessene Grenzen, Power-Ergebnis und validierte Kerne werden nach jedem Schritt gespeichert (`cpu_profile.json` → `resume`). Ein Neustart mit denselben Einstellungen (Signatur aus Engine-Version, CPU, Preset, Ziel, Power-Modus, BIOS-CO, BIOS-Limits, CO-Untergrenze; max. 48 h alt) macht dort weiter. Werte unter einer Crash-Guard-Grenze werden nie übernommen. Vorher begann jeder Neustart bei 0 %.
* **Hänger in All-Core-/Power-Phasen:** werden jetzt markiert (`in_flight core -1`). Beim Fortsetzen bekommen alle Kerne +1, so entsteht keine Endlosschleife im selben Soak.
* **Curve-Shaper-Hinweis vor jedem Tuning:** Curve Shaper auf Auto. Seine Offsets addieren sich zu den gemessenen CO-Werten, und das Ergebnis gilt nur mit genau den BIOS-Einstellungen, die beim Tuning aktiv waren.
* „Letzter Lauf unterbrochen“-Dialog erklärt jetzt das Fortsetzen (Kern- und All-Core-Fall). Ergebnisbericht enthält `resumed` und `crash_guard`.

### Externe Tests (Prime95 / y-cruncher) & Downloads – geprüft am 2026-12-07
* **y-cruncher läuft unsichtbar und streamt live** ins technische Log der App („[y-cruncher C3] BKT: Passed …“, danach „PASS (4 tests …)“). Vorher kamen nur Start und Ergebnis.
* **y-cruncher-Bewertung korrigiert:** Konfigurations- oder Tool-Probleme (ParseException, Test nicht gestartet, kein Test beendet) gelten als „übersprungen“, **nie als CPU-Fehler**. Vorher hätte so etwas einen Kern unnötig zurückgenommen. Gewertet werden nur eindeutige „Passed“/„Failed“-Meldungen, `\r`-Fortschrittsfragmente zählen nicht. Ein Absturz (Exit-Code ≠ 0) bleibt ein Fehler. Timeout +45 s.
* **Prime95:** `StartMinimized=1` und `TrayIcon=0` ergänzt (wie im 5800X3D-Tool). Das Fenster wird zusätzlich alle 250 ms unterdrückt, die `results.txt`-Zeilen laufen live ins technische Log.
* **Tiefentest:** WHEA-Prüfung jetzt auch nach Prime95/y-cruncher.
* **Downloads robuster:**
  * Prime95 von `download.mersenne.ca` (aktueller Link der mersenne.org-Seite, nur `.win64.zip`, nie die Service-Variante), mit Inhaltsprüfung und zwei Rückfall-URLs.
  * PawnIO-Installer: Exit-Code 3010/1641 („Neustart nötig“) gilt als Erfolg statt unnötigem winget-Fallback.
  * RyzenSMU.bin und y-cruncher: bei gesperrter GitHub-API Auflösung über `/releases/latest`, sonst geprüfte feste Links (PawnIO.Modules 0.2.12, y-cruncher v0.8.7.9547b über GitHub und numberworld-CDN).
  * Real getestet: RyzenSMU.bin (50 764 Bytes aus release_0_2_12.zip), y-cruncher (Zen-5-Binary „24-ZN5 ~ Komari.exe“ gefunden), Prime95 30.19b20; PawnIO_setup.exe 2.2.0 erreichbar, SHA256 = offizieller Wert.
* Neuer Test `tests/test_stress_pack.py` mit simulierten Tools: Bestehen, echter Fehler, Fortschrittsfragmente, Konfigurationsfehler, Absturz, vorzeitiges Ende, Live-Log, versteckte Prime95-Konfiguration. 16/16 grün.

### Stress-Engine 2.1.1
* „cycles“ zählt wieder die tatsächlich geprüften Kernel-Läufe (vorher nur Schritte, z. B. 23 statt 42 512).
* Alle 12 Modi geprüft: `transients`/`core_hop` absichtlich leerlauflastig, alle anderen Dauerlast.

### Virenscanner-Fehlalarm behoben (VirusTotal, 2026-12-07)
* **Befund:** ZIP v1.1.1 = 1/63 (nur Kaspersky `VHO:Trojan.Win32.Khalesi.gen`). Ursache war ausschließlich `zen5_smu_bridge.exe`. `zen5_stress.exe` ist sauber (0 Treffer), die Python-DLLs auch, und beim App-EXE gab es bisher keinen Treffer. „VHO“ ist Kasperskys Cloud-Heuristik. Khalesi ist eine Infostealer-Familie, und die Bridge passte ins Muster: statisch gelinkt, gestrippt, ohne Versionsinfo und Manifest, mit dynamischem `LoadLibrary`/`GetProcAddress`, System-/CPU-/Eventlog-Abfragen und Treiberzugriff.
* **Fixes:**
  * Beide Engines bekommen Versionsinformationen (Hersteller SpawnItems, Beschreibung, Version, Copyright, Quellcode-Link) und ein Manifest (`asInvoker`, Windows 10+): `zen5_smu_bridge.rc`, `zen5_stress.rc`, `zen5_engines.manifest`. `Build_Engines.bat` bindet sie per `windres` ein und warnt, falls `windres` fehlt.
  * `GetSystemCpuSetInformation` wird direkt importiert statt per `GetProcAddress` aufgelöst. Die Deklaration läuft über ein asm-Label und ist damit kompatibel mit alten und neuen MinGW-Headern.
  * Die Bridge wird nicht mehr gestrippt (`-s` entfernt). Bridge-Version 1.1.1.
* **Publish-Skript:** Die ZIP gilt nur noch als aktuell, wenn sie neuer ist als **jede** Quell-, Ressourcen- und Binärdatei. Vorher hätte die alte, markierte ZIP als aktuell gegolten.
* **Restrisiko:** Ohne Code-Signatur-Zertifikat lässt sich ein heuristischer Einzeltreffer nie ganz ausschließen. Dann die Datei bei Kaspersky OpenTip zur Neuanalyse einreichen (`opentip.kaspersky.com` → Datei → „Submit to reanalyze“).

### Build & Veröffentlichung
* **Neu: `Publish_GitLab.bat`:** prüft, ob EXE, Engines und ZIP zum aktuellen Quellcode passen (sonst automatisch `Build_Windows.bat nopause`), lädt den öffentlichen Quellcode (ohne Binaries, ohne `TEST_PLAN.md`) über `Portable_Release\` nach `gitlab.com/spawnitems-group/ryzen9000-sweetspot-tuner` und öffnet die Release-Seite samt ZIP und SHA256. ZIP und SHA256 entstehen nur in `Build_Windows.bat`.
* `Build_Windows.bat` akzeptiert `nopause`.
* **Release-Notes als Vorlage für GitLabs Plain-Text-Editor:** `RELEASE_NOTES_v1.1.1.md` folgt dem Format der RDNA4-Tuner-Releases: ganz oben `**Download:** `<add download link>``, danach `### Untertitel`, fettgedruckte Punkte mit Dateinamen und am Ende `### Checksums & VirusTotal` mit `<add VirusTotal link>` und `<paste release/SHA256SUMS_v1.1.1-alpha.txt>`. `Publish_GitLab.bat` öffnet die Notes und `release\SHA256SUMS_<ver>.txt` im Editor.

### Verifikation
* Kernel-Check unverändert 100 % Fehlererkennung (Kernel selbst unverändert).
* Simulation (30 Samples × 16 Kerne): Standard **0/480** unter der echten Grenze (Ø +2,7), Safest 0/480 (Ø +3,9), Maximum 3/480 genau -1. Validierungs-Korrekturen in Standard: 2 statt 24, die Suche ist also deutlich genauer.
* Neues Hänger-Modell in `tests/run_sim.py` (bewusst hart: ab 4 Stufen unter der Grenze kann eingefroren werden, Neustart + Fortsetzen). Standard: Ø 5,9 Hänger/Lauf mit v1.1.1 gegen 9,2 mit dem v1.1.0-Verhalten (−36 %). Die absoluten Zahlen sind modellabhängig, die echten liefert der Tester.

## v1.1.0-alpha (2026-12-06) – „Bulletproof“-Überarbeitung vor dem ersten echten Voll-Lauf

### Stress-Engine `zen5_stress.exe` 2.0 (komplett neu)
* **Fehlererhaltende Kernel statt Kontraktion.** v0.2 hat jeden FP-Akkumulator pro Schritt mit ~0,5 multipliziert. Ein Rechenfehler verschwand nach ~50 Schritten wieder, >95 % der AVX-/AVX-512-Arbeit waren praktisch ungeprüft. v2.0 rechnet nahezu identitätserhaltend (+x, dann −x) und faltet zusätzlich jeden Schritt in eine 64-Bit-Prüfsumme (AVX-512: 12 Akkumulatoren per `vpternlogq`).
  * Fehlerinjektion (`tests/kernel_check.cpp`, zufällige Position + zufälliges Bit): **v2.0 = 100 % (400/400) erkannt, v0.2 = 3,2 % (13/400)**.
  * Feste Stichprobe (Bits 0/1/26/51/62 an 9 Positionen): alle Kernel 100 % (45/45), v0.2 35,6 %.
* **FMA-Sättigung:** AVX-512 jetzt 12 unabhängige ZMM-Ketten (v0.2: 2, also latenzgebunden). Zen 5 braucht ≥ 8 Ketten für beide FMA-Pipes. Gemessen: **2,5× AVX-512-Durchsatz** gegenüber v0.2 auf der Testmaschine, also mehr Strom pro Kern und mehr Vdroop.
* **AI-GEMM neu:** 6×16 registerblockierter FP64-GEMM (12 ZMM-Akkumulatoren) + 4 VNNI-INT8-Dot-Products pro k-Schritt, Vorzeichenwechsel pro Runde statt Dämpfung.
* **Cross-Core-Referenz:** Erwartete Hashes werden 3× (TMR) auf einem **anderen Kern** berechnet (Standard: gegenüberliegendes CCD), bevor die Last startet. Ein Kern, der konsistent falsch rechnet, kann nicht mehr „mit sich selbst übereinstimmen“. Neue Option `--ref-core`.
* **Taktmessung robust:** abhängige `imul`-Kette (3 Takte Latenz auf Zen 3/4/5 und Intel) statt `add $1`. Intel Golden Cove faltet solche Adds beim Renaming, die alte Messung lieferte dort 0 bzw. unplausible Werte. Gleiche Korrektur in der Bridge.
* Portabel (Windows + Linux), damit die Kernel offline getestet werden können. `--version`, unbekannte Modi werden abgewiesen, L3-Pass jetzt bis 1 M Zeilen.
* Build mit `-Wa,-muse-unaligned-vector-move` (Schutz gegen den MinGW-Win64-Stack-Alignment-Bug bei AVX-512-Spills).

### Bridge `zen5_smu_bridge.exe` 1.1.0
* **PM-Table-Versionssperre:** Offsets werden nur für verifizierte Layouts interpretiert (`0x00620205`). Bei unbekanntem BIOS meldet sie `pm_layout_known=false`, verweigert Limit-Schreibvorgänge, und der Tuner läuft im **CO-only-Modus**. Vorher wurden plausible, aber falsche Werte durchgelassen.
* **PPT/TDC/EDC-Readback:** Jeder Limit-Schreibvorgang wird über die PM-Table (idx 2/8/63) verifiziert, sonst Fehler.
* Telemetrie meldet unbekannte Werte als 0 statt mit erfundenen Defaults (230/160/225/5750).
* **Build-Fix:** `-lwevtapi` fehlte in `Build_Engines.bat`, die Bridge ließ sich damit nicht linken.

### SmartEngine 1.1.0
* **Neue Phase 5 „Validierung“:** Jeder Kern läuft bei seinem **Endwert** die volle Sequenz (Boost-Trap → C-State-Transienten → Full-Mix → AI-GEMM → Prime95 SSE → y-cruncher). Bei Fehler: −1 Stufe zurück, danach **2× hintereinander bestehen** und +1 Extra-Reserve. Fehlen Prime95/y-cruncher, ersetzt die eigene Engine sie mit gleicher Zeit.
* **Bestätigungslauf nach der Bisektion** für jeden Kern. Ein einzelner kurzer Pass an der tiefsten Stufe gilt nicht mehr als Grenze.
* **Realistische Testdauern** (Standard: Probe 15 s, Bisektion 20 s, Bestätigung 30 s, Validierung ~4 min/Kern). Laufzeiten: Safest ~5 h, Standard/Maximum ~2 h 10 min (vorher 11–15 min).
* **Keine CPPC-Annahme mehr eingebaut:** Die „höherer CPPC = engere Grenze“-Regel stammte aus handgesetzten BIOS-Werten eines einzigen Testers. Reserve jetzt einheitlich, +1 nur für die 2 Kerne mit dem höchsten Boost je CCD (physikalisch begründet: höchste V/F-Punkte).
* **Maximum** misst jetzt so tief wie Standard und unterscheidet sich nur in der Reserve.
* Soak-Phasen dürfen bis zu 8 Kerne nachjustieren. Logische→physische Kernzuordnung nutzt `smt_stride`.
* ETA aus derselben Formel wie die UI (`estimate_minutes`). Ergebnis enthält `validated_min`, `validation_backoffs`, `engine_version`.

### Sicherheit im Alltag (`autotuner.py`, `apply_sweetspot.ps1`)
* **Kein halb getesteter CO-Wert mehr aktiv:** Bei Abbruch, Fehler oder instabilem Ergebnis wird automatisch der exakte BIOS-Snapshot von vor dem Tuning wiederhergestellt.
* **Crash-Canary korrigiert:** Er setzte vorher per `--reset` CO 0 + 230 W und überschrieb damit die BIOS-Werte des Nutzers (z. B. 260 W). Jetzt wird bei einem Treffer in diesem Boot nichts angewendet (die BIOS-Werte sind nach dem Neustart ohnehin aktiv) und alle Kerne gehen +1. Nach 3 Treffern deaktiviert sich der Task.
* **Neu: Kernel-Power-41-Erkennung** (unerwartetes Herunterfahren ohne WHEA-Zuordnung) → alle Kerne +1. Maximal 3 Feld-Korrekturen, danach Deaktivierung + Hinweis zur Neu-Validierung. Protokoll in `apply_log.txt`.
* **BOM-Bug behoben:** PowerShell 5.1 schrieb `sweetspot_values.json` mit BOM, Python konnte die Datei danach nicht lesen („Getunte Werte prüfen“ war nach dem ersten Neustart kaputt). PS schreibt jetzt BOM-frei, Python liest `utf-8-sig`.
* Neuer Ergebnisbericht `zen5_tuning_report.json` zum Teilen.
* Stabilitätsprüfung: 70 % der Zeit pro Kern (Boost-Trap + Full), Standarddauer 30 min.

### UI & Texte
* Preset-Texte und Zeitschätzung live aus der Engine. Entfernt: unbelegte Zahlen („spart bis zu 100 W & 20 °C“), fest eingebaute 5,95 GHz, die CPPC-Behauptung im Matrix-Tooltip.
* **Deutsch vollständig (190/190)**, 119 veraltete 5800X3D-Einträge aus allen Sprachdateien entfernt. ES/FR/PT/UK/ZH/JA/HI/AR: 106/190, neue Texte fallen auf Englisch zurück.
* Infotext-Umbruch korrigiert.

### Tests & Build
* **Testablauf dokumentiert:** `TEST_PLAN.md` (Ablauf, Abbruchkriterien, Auswertung, Tester-Texte), `TESTER_GUIDE.md` in Stufe A (Quick Check, verändert nichts) und Stufe B (Voll-Lauf) aufgeteilt, neues `Quick_Check.bat` → `quick_check_report.txt`.
* `tests/kernel_check.cpp`: Determinismus, Fehlerinjektion, Regressionsbeweis gegen v0.2, Durchsatz.
* `tests/run_sim.py`: Offline-9950X-Simulation (verdeckte Kern-Grenzen, stochastische Fehler, Light-Load-Sensitivität, Crash-Guard mit echtem Disk-Zustand). Ergebnis bei 25 Samples × 16 Kerne: Standard/Safest **0/400** unter der echten Grenze, Maximum 8/400 genau eine Stufe darunter.
* `Build_Windows.bat` (Verify → Engines → PyInstaller → Tester-ZIP + SHA256), `Build_Engines.bat` korrigiert, `verify.ps1`, `make_version_info.py`, `Start_Tuner.bat`.

## v1.0.0-alpha (2026-12-06)
* Erste vollständige App (UI, AutoTuner, SmartEngine, Stress-Pack) auf Basis des 5800X3D-Tuners. Nicht auf echter Hardware gelaufen.

## v0.2 Alpha Verify (2026-12-06)
* Reversibler Schreibtest auf echtem 9950X: CO-Writes CCD0/CCD1 isoliert (`0x06` + `0xD5`), PPT/TDC/EDC (`0x56/0x57/0x58`), Telemetrie, AVX-512-Engine – alles grün.

## v0.1 Hardware Probe (2026-12-06)
* Read-only-Probe: CPUID/Topologie, CPPC, CO-Maske `(ccd << 28) | (local << 20)` 16/16 bestätigt, PM-Table `0x00620205` entschlüsselt.
