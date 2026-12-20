# Changelog – Ryzen 9000 Sweet-Spot Tuner

## v1.1.7-alpha (2026-12-20) – Feld-Refinement & Polish nach erstem fehlerfreiem v1.1.6-Komplettlauf (9950X)

Erster vollständiger 9950X-Feldlauf mit `v1.1.6-alpha` (PDX-Enigma, 2026-12-19) endete sauber mit **`COMPLETE`, `stable: true`, `+6,43 % GOPS`, `+263 MHz`, `-5,3 W`, `-4,4 °C`, `0` WHEA, `0 / 16` Phase-5-Backoffs** (über 67 min Validierung inkl. AVX-512 `sha3_keccak` und `y-cruncher N63`), C6-Floor-Freeze behoben und Hard-Locks von 11 auf 7 (0 auf CCD1) gesenkt. Alle 6 aus den realen Feld-Dateien abgeleiteten Refinements & Bugfixes sind hier umgesetzt. App `1.1.7-alpha`, SmartEngine `1.1.6`, Stress-Engine `2.3.0`, Bridge `1.2.1`.

### Kritischer Kaltstart-Bugfix & Quick-Check-Fix
* **`apply_sweetspot.ps1` Kaltstart-Firmware-Guard gehärtet (`autotuner.py`):** Behebt einen realen Kaltstart-Edge-Case (entdeckt durch `quick_check_report.txt`): Wenn PawnIO direkt nach dem Boot noch startet, liefert `zen5_smu_bridge.exe --info` `"ok":true, "pawnio_ready":false, "smu_version":"0x00000000", "pm_version":"0x000000"`. Schritt 0 wiederholt `--info` jetzt bis zu 3× (5 s Pause) bis `pawnio_ready == true`, ignoriert `0x00000000`/`0x000000` und pausiert Auto-Apply bei nicht bereitem Treiber **nie mehr dauerhaft** als vermeintliches BIOS-Update (nur Warn-Log + Skip für diesen Boot). Verifiziert durch 2 neue echte Windows-PowerShell-5.1-End-to-End-Tests (**6/6 PS1-Tests grün**).
* **`Quick_Check.bat` korrigiert & um `sha3_keccak` erweitert:** Meldete zuvor `RESULT: all checks ok`, obwohl `pawnio_ready` `false` war (`RyzenSMU.bin` fehlte). Prüft jetzt explizit `"pawnio_ready":false` und `"is_supported":false` mit klarem Hinweis und testet zusätzlich `[5/6] sha3_keccak` (5 s AVX-512 auf CCD0 Kern 0).
* **Standalone-Stabilitätscheck (`run_check()` in `autotuner.py`) gehärtet:** Loggt jetzt nach jeder Stufe sowie am Ende ein klares Ergebnis (`=== CHECK PASS / FAIL / STOPPED ===`) in `tuner_debug.log` (fehlte zuvor komplett), meldet bei fehlendem PawnIO ehrlich „active BIOS/hardware state as-is“ statt irreführend `CO [0, 0, ...] | 230W/160A/225A`, schreibt bei `mode="current"` nicht unnötig in die SMU und lehnt `stock`/`tuned`/`custom` ohne PawnIO klar ab.

### SmartEngine `1.1.6` – Phase-4-Knie, Log-Transparenz & Laufzeit
* **Phase 4 (`_power_optimizer_body`) – Echte Knie-Eingrenzung & Rausch-Tie-Breaker:** Im v1.1.6-Feldlauf schlug ungebremstes `260 W` (`210,2 W` Draw, `2351,5 GOPS`) `230 W` (`210,6 W`, `2352,9 GOPS`) nur wegen `0,4 W` Messrauschen, woraufhin Stage 4B nutzlos `250 W` prüfte und das echte Effizienz-Knie (`210–220 W`) verpasste. Neu: 0,8 %-Rauschband bevorzugt bei gleichem EDP das engere PPT-Limit; bei ungebremstem Sieger (`avg_w < bp - 12 W`) grenzt Stage 4B gezielt das echte Knie zwischen dem letzten unzulässigen Punkt (`205 W`) und `avg_w + 10 W` (`220 W`) ein. Replay-Unit-Test auf PDX-Enigmas Originaldaten grün (`210–220 W` statt `260 W`).
* **Transparente `zen5_stress`-Pass-Logs (`deep_edge` & Phase 5):** Loggt jetzt je Kern eine kompakte 1-Zeilen-Zusammenfassung der nativen Engine-Stufen inkl. `sha3`- und `ai`-GOPS (z. B. `[zen5_stress C1] PASS (boost ..., sha3 ..., trans ..., full ..., ai ..., 0 errors)`), statt 41–127 s stumm zu laufen.
* **Schnellerer sicherer Start bei tiefer BIOS-CO (CCD1):** Kerne mit eigener BIOS-CO `<= -22` und entsprechend tiefem CCD-Vorhersagewert starten bei `max(-24, bios_co + 6)` statt `-15` (weiterhin mind. +6 sicherer als die eigene BIOS-CO; spart ~10–15 min auf CCD1 bei 0 Zusatzrisiko).
* **Kumulative aktive Laufzeit über Reboots (`elapsed_min` + `session_min`):** Trackt aktive Tuning-Minuten über Crashes/Resumes hinweg (ohne Mehrstunden-Abwesenheit zwischen Sessions) und weist im Abschluss-Log beide Zeiten aus.
* **MSVC-Build & SpawnItems-Icon für deutlich weniger AV-Fehlalarme (`Build_Engines.bat`, `Build_Windows.bat`, `zen5_smu_bridge.cpp`, `zen5_stress.cpp`, `assets/`):** Beide C++-Engines werden jetzt standardmäßig mit **MSVC (`cl.exe /O2 /MT`, sauber eingebettetes Manifest, kein `-s`-Strip, kein `.rsrc merge failure`)** statt statischem MinGW-w64 gebaut (`zen5_smu_bridge.exe` schrumpft von 3,0 MB auf ~383 KB). Alle drei EXEs (`Ryzen9000_SweetSpot_Tuner.exe`, `zen5_smu_bridge.exe`, `zen5_stress.exe`) tragen nun das eigene **SpawnItems-Icon** (`assets/spawnitems.ico`) sowie vollständige Windows-PE-Metadaten (identisch zu den Geschwister-Tunern 5800X3D & RDNA 4).
* **Tests:** `tests/test_engine.py` **72/72** (inkl. 6 echter PowerShell-5.1-Tests, Phase-4-Replay & `run_check()`), `test_i18n.py` **9/9 (228/228)**, `test_stress_pack.py` **12/12**, `test_release_oneclick.py` **20/20**.

## v1.1.6-alpha (2026-12-13) – State-of-the-Art Hardening: SHA-3 Keccak-f1600, y-cruncher N63, WHEA 46, PS1-Windows-Test & Floor-Guard

Umfassendes SOTA-Audit & Hardening auf Basis aktueller Zen-5-Stabilitätsmethodik (CoreCycler 0.11, y-cruncher 0.8.7 `24-ZN5 ~ Komari`, AIDA64 SHA-3 / Keccak-f1600, PawnIO) sowie echter Windows-Feldtests. App `1.1.6-alpha`, SmartEngine `1.1.5`, Stress-Engine `2.3.0`, Bridge `1.2.1`.

### Stress-Engine `zen5_stress.exe` 2.3.0 & externe Tests
* **Neu: NIST `sha3_keccak` (Keccak-f[1600]) Kernel:** Der anerkannt empfindlichste Curve-Optimizer-Fehlerfänger auf Zen 4/5. Auf Zen 5 führt der AVX-512-Pfad **8 unabhängige 1600-Bit-Sponges parallel** in 25 ZMM-Registern per nativem `vprolq` + `vpternlogq` (`0x96` / `0xD2`) bei nahezu maximalem Single-Core-Boost aus (64-Bit-Scalar-Fallback lokal testbar). Aktiv in `quick`, `full`, `deep_edge`, Phase-5-Validierung und Standalone-Stabilitätsprüfung (`run_check`).
* **Fehlerinjektion & Compiler:** Alle Kernel inkl. `sha3_keccak`, `bigmul_int`, `vt3_stream` **100,0 % (45/45)** Fehlererkennung; alle 5 `-Wunused-but-set-variable`-Compilerwarnungen beseitigt (**0 C++-Warnungen** unter `-Wall -Wextra`).
* **`y-cruncher N63` (Classic NTT v2 AVX-512 Integer) ergänzt (`stress_pack.py`, `smart_engine.py`):** In `y-cruncher 0.8.7` reaktivierter Top-Zen-5-Test jetzt Teil der Standard-Suite (`BKT/BBP/SFTv4/N63/VT3`) sowie der Langproben-Zone (`BKT/VT3/SFTv4/N63`).

### SmartEngine 1.1.5 – Floor-Schutz aus dem kompletten v1.1.3-Lauf
* **`floor_base_reserve` erhöht (Standard `2 → 4`, Safest `4 → 5`, Maximum `1 → 2`):** Behebt den C6-Fall aus PDX-Enigmas v1.1.3-Lauf (C6 bestand `-50` in der Suche, landete bei `-48` und fror in der Validierung). Kerne am `-50`-Boden behalten jetzt mindestens `+4` Reserve (`-46` Bronze bis `-43` Gold) statt riskanter `-48`.
* **`sha3_keccak` in `deep_edge` (10/15 s) und Phase-5-Validierung (20/30 s)** vor Prime95 integriert (Gesamtlaufzeit bleibt stabil im ~2 h 30 min-Ziel).

### Bridge 1.2.1, PowerShell-Applier & Windows-Hardening
* **WHEA Event ID `46` ergänzt (`zen5_smu_bridge.cpp`):** Neben WHEA `18` und `19` werden jetzt auch Zen-5-L3-/Memory-WHEA-46-Events nativ über `wevtapi` erfasst.
* **SMU-Mailbox-Robustheit:** `GlobalPciLock` gibt den Mutex nur frei, wenn er wirklich erworben wurde (kein `ReleaseMutex` nach Timeout); `send_rsmu` wiederholt bei transientem Mailbox-Konflikt (z. B. HWiNFO64/FanControl) einmalig nach 15 ms.
* **`zen5_pm_compat.h` verschärft:** Prüft zusätzlich `VSoC` (`f[53]`) und `FCLK` (`f[71]`) auf physikalische Plausibilität (`0 / 100 000` Zufallstabellen akzeptiert). Veraltete `"v1.0.0"`-Fehlermeldung aktualisiert.
* **`apply_sweetspot.ps1` gehärtet & erstmals unter echtem Windows PowerShell 5.1 Ende-zu-Ende getestet:**
  * Kaltstart-Retry (bis zu 3× mit 5 s Pause), falls der PawnIO-Dienst 5 s nach Windows-Login noch startet.
  * Locale-sicheres ISO-8601-Parsing (`InvariantCulture` + `RoundtripKind`) und mehrzeilenfestes `Out-String | ConvertFrom-Json`.
  * **4 echte PowerShell-5.1-End-to-End-Tests** in `tests/test_engine.py`: BIOS-Update-Schutz, Crash-Canary, WHEA-Self-Heal auf Einzelkern und Kaltstart-Retry — alle grün!
* **Non-English Windows Encoding-Fix (`autotuner.py`, `preflight.py`, `stress_pack.py`, `app_ui.py`):** Alle `subprocess.run`/`Popen`-Aufrufe nutzen `errors="replace"` — beseitigt `UnicodeDecodeError`-Thread-Exceptions durch CP850/OEM-Ausgaben von `schtasks`, `tasklist`, `curl` und PowerShell auf deutschem/internationalem Windows.
* **`run_check()` & `keep_checked_values()` respektieren `limits_writable`:** Kein unnötiges `set_limits` mehr im CO-only-Modus; `run_check()` nutzt jetzt `boost_trap` + `sha3_keccak` + `full`.
* **`preflight.py` aktualisiert:** Erkennt jetzt auch `24-ZN5 ~ Komari` (Substring-Match für Zen-4/5-y-cruncher), `CoreCycler`, `ryzen-smu-cli`, `FanControl`, `HWiNFO64`, `AIDA64`, `Linpack`, `iCUE`, `LGHUB`, `NZXT CAM`.
* **`tests/test_stress_pack.py`:** Die 8 TLS-Fallback-Prüfungen und 4 Parser-Checks laufen jetzt auch direkt unter Windows (`12/12` grün).

## v1.1.5-alpha (2026-12-09) – „BIOS-sicher“ als Standard, BIOS-Update-Schutz, alle Sprachen

Stufe 2, Teil 3 des Release-Plans (Bewertung 45/100 → Ziel „100“; Patriks Wahl: „BIOS-sicher“ als Standard, Kantensuche auf Wunsch). App `1.1.5-alpha`, SmartEngine `1.1.4` unverändert, Bridge `1.2.0`.

* **„BIOS-sicher“ ist vorausgewählt.** Sicherste/Standard/Maximum (Kantensuche) fragen einmal pro App-Start nach („Kantensuche aktivieren?“ mit ehrlichem Freeze-Hinweis, Dialog im Tuner-Stil). Beim Auto-Fortsetzen wird nicht gefragt. Steht die BIOS-CO überall auf 0, weist ein Dialog vor dem Start darauf hin, dass „BIOS-sicher“ dann nichts bringt.
* **BIOS-Update-Schutz:** Ergebnis und `sweetspot_values.json` merken sich SMU- und PM-Tabellen-Version. Die Login-Aufgabe (`apply_sweetspot.ps1`) prüft vor dem Anwenden per `--info`: neue SMU/PM-Version oder geänderte BIOS-CO → **nichts anwenden**, Alltagswerte pausieren. Die App erklärt beim Start den Grund (auch bei der bisherigen Pause nach 3 Feld-Korrekturen) und bietet „BIOS-sicher wählen“ an. PowerShell-Teil noch nicht unter Windows getestet.
* **Bridge 1.2.0 – neue BIOS-Versionen:** Eine noch nicht verifizierte PM-Tabelle wird im Kompatibilitätsmodus gelesen (nur Telemetrie: Temperatur, Leistung, Takt), wenn alle Werte an den bekannten Offsets plausibel und widerspruchsfrei sind (`zen5_pm_compat.h`). Power-Limits werden weiterhin nur auf verifizierten Layouts geschrieben. Test `tests/pm_compat_check.cpp` (verschobene Layouts und 100 000 Zufallstabellen werden abgelehnt) läuft in `Build_Engines.bat`. **Bridge muss neu gebaut werden** (g++).
* **`--test-resume`** (bereits im veröffentlichten v1.1.4-Build enthalten, hier dokumentiert): Trockentest von Login-Aufgabe und Countdown auf jedem PC (auch ohne Ryzen 9000), es wird nichts getunt. „Zurück zu Werkseinstellungen“ entfernt jetzt auch die Fortsetzen-Aufgabe.
* **Übersetzungen vollständig:** alle 9 Sprachen 228/228 UI-Texte (vorher ES/FR/PT/UK/ZH/JA/HI/AR je 106/208). Neuer Build-Gate-Test `tests/test_i18n.py` (Abdeckung + identische Platzhalter).
* **Vertrauen & Verbreitung vorbereitet:** `CODE_SIGNING_POLICY.md` und `PRIVACY.md` (keine Telemetrie), `.gitlab-ci.yml` (Windows-Build auf GitLab, nur manuell; SignPath-Block auskommentiert), `Publish_GitLab.bat` lädt die neuen Dateien hoch und pusht optional auf einen GitHub-Spiegel (`GITHUB_MIRROR`, nie Force-Push). Schritte: `docs/release/SIGNATUR_UND_SPIEGEL.md`.
* **Veröffentlichung per Ein-Klick (nur Maintainer):** v1.1.5-alpha wurde am 09.12. über `Release_OneClick.bat` veröffentlicht (`tools/release_oneclick.py`, in allen drei Tunern identisch; Einstellungen in `tools/release_project.json`): Schlüsselprüfung, Tests (`test_engine.py`, `test_i18n.py`, `test_stress_pack.py`), Build, Upload über `Publish_GitLab.bat` (nie Force-Push), VirusTotal-Scan von ZIP und `zen5_smu_bridge.exe`, ZIP + `SHA256SUMS_<Version>.txt` in die GitLab-Package-Registry und das Release mit ausgefüllten Release Notes. Eine schon veröffentlichte Version wird verweigert. Kein Reddit-Post für die CPU-Tuner.
* README und TESTER_GUIDE neu (Standardmodus, Auto-Fortsetzen-Check als Schritt 0, BIOS-Update-Schutz, Vergleich mit CoreCycler).
* Tests: `tests/test_engine.py` 59 Prüfungen (neu: Firmware-Merkmal, Schutzreihenfolge im Applier, Pausen-Status, Standard-Preset), Smoke-Tests unter Xvfb für Opt-in-Dialog, BIOS-Update-Dialog und `--test-resume` (Vorbereiten + Bestehen). Simulation unverändert grün (Feldmodell 10,25 Hard-Locks/Lauf bei 8 Seeds, 0 unsichere Kerne). Bridge + Test cross-kompiliert ohne Warnung.

### Veröffentlichung (2026-12-09 21:49)
* Gebaut und veröffentlicht mit `Release_OneClick.bat` (`tools/release_oneclick.py`: Tests → Build → Quellcode-Upload ohne Force-Push → VirusTotal → GitLab-Release mit Download, Prüfsummen und Beschreibung). Schlüssel liegen verschlüsselt außerhalb des Projektordners.
* Bridge `1.2.0` ist im Build enthalten (neu mit g++ gebaut).
* VirusTotal: ZIP 2/66, `zen5_smu_bridge.exe` 1/69 (heuristische Treffer, als Fehlalarm gemeldet). Weiterhin unsigniert.
* SHA-256 ZIP: `6a40589924a9201183b02a88bf535ba42a8c732c475c241479f596625e302c56`.

### Nachtrag Feldbefund: v1.1.3-Lauf abgeschlossen (PDX-Enigma, 9950X, bis 2026-12-09 07:07)
* Erster Lauf bis `COMPLETE`: **+3,6 % Leistung, −15,2 W, −6,9 °C** bei `220 W / 158 A / 230 A`. CO `[-20,-15,-16,-37,-41,-16,-42,-38 | -46,-45,-45,-47,-41,-44,-47,-44]`.
* **11 harte Reboots** im Gesamtlauf, Crash Guard zählte 10. Die Differenz ist der bekannte Verlust aus Log 29 (behoben in v1.1.4); ab Log 30 passte der Zähler zu jedem Abbruch.
* C6 bestand `-50` in der Suche und fror bei `-48` in der Validierung (Proben zu optimistisch, in v1.1.4 durch Schritt 2, 20-s-`y-cruncher` und `[EDGE-REFINE]` adressiert). Letzter Absturz im All-Core-Test 5C → alle Kerne +1, wie vorgesehen.
* CCD1 endet 9–15 Punkte unter der BIOS-CO des Testers, 7 von 8 Kanten am Suchboden `-50`. Alltag wird über `apply_log.txt` beobachtet.
* Zählt nicht als Gate-Lauf für „stabil“ (v1.1.3). Protokoll: `docs/testers/PDX-Enigma/2026-12-09_07_field_run_v1.1.3_complete.md` (intern).

## v1.1.4-alpha (2026-12-09) – Feld-Forensik v1.1.3 (Logs 28–35, 9950X): Crash Guard, Resume, feinere Probe

**Befund aus dem v1.1.3-Lauf von PDX-Enigma (9950X, PBO +200 MHz / 5950 MHz, 2026-12-08 17:56–19:19):**
* `Quick_Check.bat` 100 % grün (`zen5_stress 2.2.0`, `165,7 / 165,2 GOPS`, Bridge `1.1.1`, `co_readback_ok`).
* Alle 8 Logs enden mitten im Test: **8 Hard-Locks in 1 h 23 min**, nur **7 von 16 Kernen** fertig (CCD1 nie erreicht). Crash Guard zählte nur 7 davon.
* Ergebnis CCD0 (Kante → Safe-CO): `C1 -19/-16`, `C2 -20/-17`, `C4 -45/-42`, `C5 -20/-17`, `C0 -24/-21`, `C3 -41/-38`, `C6 -50/-48`, C7 offen (WALL `-49`, FAIL `-48`, Hard-Lock bei `-47`).
* **Die Annahme von v1.1.3 hielt nicht:** Die 12-s-`y-cruncher`-Probe fing Wände nur 5-mal sauber ab, 8-mal fror der Kern beim ersten instabilen Wert hart ein (teils 0–4 Punkte hinter der Kante). Die Simulation hatte Ø 2,6 Hard-Locks pro Lauf vorhergesagt.
* **3 Code-Ursachen nachgewiesen:**
  1. **Crash Guard verlor einen Absturz (Log 29, C2 @ -25):** Der `in_flight`-Marker wurde über `atomic_write_json` (tmp-Datei + `os.replace`) geschrieben. Die Datei war gefsynct, das Umbenennen nicht. Wahrscheinlich lag die Umbenennung beim Hard-Reset noch im NTFS-Cache.
  2. **Resume vergaß WALL/Bisect-Ergebnisse:** `resume["edges"]` wurde erst nach der kompletten Suche eines Kerns gespeichert. Nach dem verlorenen Absturz probte C2 in Log 30 wieder `-26` (in Log 29 schon WALL) → vermeidbarer Hard-Lock.
  3. **EDGE-BACKOFF sprang nach sofortigem `y-cruncher`-Absturz fest um +5:** C1 `-24 → -19`, `-20..-23` wurden nie getestet.

### Fixes (`SmartEngine 1.1.4`)
* **Dauerhafter Crash-Marker `cpu_inflight.json`:** Fester 512-Byte-Inhalt, wird **an Ort und Stelle überschrieben und gefsynct** (keine Umbenennung), bevor der CO die SMU erreicht. `cpu_profile.json` behält die Kopie als Rückfallebene. Auch der UI-Hinweis „Letzter Lauf unterbrochen“ liest den neuen Marker (`load_profile`).
* **Such-Zwischenstand im Resume:** `resume["search"][Kern] = [letzter PASS, letzter FAIL]` nach jedem Probe-, Bisect-, Confirm- und Deep-Schritt, zusätzlich im Crash-Marker. Nach einem Reboot geht die Suche direkt mit Bisektion weiter (`[RESUME] Cx: search state …`). Werte jenseits der Crash-Guard-Grenze werden verworfen.
* **Backoff-Verfeinerung (`[EDGE-REFINE]`):** Nach dem +5-Sprung wird zwischen Fehlwert und neuem PASS mit Deep-Tests bisected, **aber nie bei Fehlwert +1** (wahrscheinliche Hänger-Zone). Beispiel C1: `-24` FAIL → `-19` PASS → `-22` → `-20`. Maximal 2 zusätzliche Deep-Tests.
* **Feinere Probe jenseits der bewiesenen Werte:** Ab `-20` **und** tiefer als die eigene BIOS-CO des Kerns laufen Probe und Bisect mit Schritt **2** (statt 3–5) und `y-cruncher` **20 s** (Safest 30 s, statt 12/15 s). CCD1 mit BIOS `-30` probt bis `-30` weiter schnell.
* App-Version `1.1.4-alpha`, Engines unverändert (`zen5_stress 2.2.0`, Bridge `1.1.1`).

### Verifikation (nur Cloud/Simulation, kein Zen 5)
* `tests/run_sim.py` neu kalibriert: **Feld-Hängermodell** nach PDX-Logs (Hänger schon ab 1 Punkt hinter der Kante, CCD0-Kanten aus diesem Lauf, 1/7 verlorene Umbenennungen). Das Modell reproduziert v1.1.3 mit Ø 13,9 Hard-Locks bei 16 Kernen (Feld: 8 bei 7 Kernen).
* Ergebnis Standard, 30 Siliziumproben: Hard-Locks **v1.1.3 13,9 → v1.1.4 9,9 (−29 %)**, wiederholte Wände nach Reboot **14 → 0**, **0 unsichere Kerne**; Laufzeit inkl. Reboots `212 → 240 min`. Altes Modell: `2,8 → 0,7`.
* Schrittweite ist der stärkste Hebel (Feldmodell, 40 Proben): Schritt 3 −6 %, Schritt 2 −19 %, Schritt 1 −35 % Hard-Locks bei +50 min. Gewählt: Schritt 2.
* Neue Prüfungen: verlorene Umbenennung wird über `cpu_inflight.json` gelernt (C2 @ -25 → Grenze -20), C1-Replay der Backoff-Verfeinerung (Deep-Tests `-24, -19, -22, -20` → Kante `-20`, `-23` nie getestet).
* Alle 3 Presets 0/480 unsicher, UI-Laufzeitschätzung im Toleranzband. `tests/test_stress_pack.py` grün.
* **Nicht in der Cloud prüfbar:** ob das In-Place-Überschreiben unter Windows/NTFS einen Hard-Reset wirklich übersteht. Das zeigt erst der nächste Tester-Lauf (Guard-Zähler = Anzahl abgebrochener Logs).
* **Aufräumen + Härten (Stufe 1 des Release-Plans, ohne Verhaltensänderung):**
  * Neu `tests/test_engine.py` (27 Prüfungen, < 5 s): Crash-Marker, Crash Guard `+5/+8`, verlorene Umbenennung, All-Core-Hänger, Resume-Signatur und 48-h-Alter, Such-Zwischenstand, Kanten-Verfeinerung, Langprobe-Zone. Läuft jetzt in `Build_Windows.bat` vor der Simulation; ein Fehler stoppt den Build.
  * Tote Stellen entfernt (`_HwStub`, `_last_phase`, `F_TITLE`, `Led.HALO`, `PAWNIO_URL`), 2 f-Strings ohne Platzhalter; pyflakes sauber.
  * UI-Hinweis nach Absturz nennt jetzt korrekt „mindestens 5 Stufen“ (EN + DE, vorher „3“).
  * y-cruncher-Log zählt Durchläufe ehrlich: `PASS (5 test runs of BKT/BBP/SFTv4/VT3 …)` statt „5 tests passed“ bei 4 Testnamen.
* **Stufe 2 (Release-Plan), Teil 1 – Bedienung nach einem Freeze:**
  * **Auto-Fortsetzen:** Beim Start eines Laufs legt die App eine Login-Aufgabe `SpawnItems_Ryzen9000_SweetSpot_Resume` an (Admin ohne UAC-Abfrage, ohne Zeitlimit) und merkt sich die Einstellungen (`resume_request.json`, 48 h gültig, nur gleiche App-Version). Nach einem Reboot öffnet sich die App selbst, zeigt den letzten Test und zählt **30 s** herunter („Jetzt fortsetzen“ / „Abbrechen“). Am Ende jedes Laufs (stabil, gestoppt, Fehler) werden Aufgabe und Datei entfernt. Ein Freeze braucht weiterhin den Reset-Knopf.
  * **Log-Archiv:** `tuner_debug.log` wird beim Start nicht mehr überschrieben, sondern nach `logs\tuner_debug_<Zeit>.log` verschoben (nichts wird gelöscht). Jeder Lauf endet mit `=== RUN END: <Status> ===`.
  * **Guard-Konsistenzcheck:** Der Crash-Marker trägt jetzt auch „Suche läuft“. Hängt der PC zwischen zwei Testschritten, wird das als Unterbrechung gezählt (`[GUARD] N interruption(s) outside a test step`), ohne einen Kern zu beschuldigen. Abgebrochene Logs werden mit Guard-Sperren + Unterbrechungen abgeglichen.
  * **„Bericht exportieren“** (neben „Log-Datei öffnen“): eine ZIP mit allen Logs, Ergebnis, Profil, Marker, `apply_log.txt`, Quick-Check-Report und `summary.txt` inklusive Konsistenzurteil.
  * Tests: `tests/test_engine.py` jetzt 49 Prüfungen (Resume-Anfrage, Aufgaben-XML, Unterbrechung, Log-Archiv, Konsistenz, Export). UI-Smoke-Test des Countdown-Dialogs unter Xvfb (Ablauf und Abbrechen) grün. Windows-Aufgabenplanung selbst nur auf Windows prüfbar.
* **Stufe 2, Teil 2 – Modus „BIOS-sicher“ (neues Preset `safe`, Patriks Wahl „genau bis zur BIOS-CO“):** Keine Kantensuche. Ziel pro Kern = eigene BIOS-CO (begrenzt durch Crash-Guard-Grenzen), validiert mit der Standard-Sequenz, bei Fehlern +1 gelockert – nie tiefer als BIOS. Power-Limits bleiben unverändert (`power_mode = keep`). Steht die BIOS-CO überall auf 0, sagt das Log, dass der Modus nur prüft. Laufzeit ~65 min (UI-Schätzung 85 min). Simulation 0/480 unsicher; Unit-Tests: Endwert = BIOS-CO, keine Probe/Bisect/Deep-Schritte, Limits unberührt, instabiler BIOS-Kern wird gelockert.
* **Countdown-Dialog im App-Stil:** Logo-Kopf mit Versions-Pille wie der Startbildschirm, Bahnschrift-Titel, Hinweisbox mit gelber LED für den letzten Test, Fortschritts-Pille für die 30 s, runde App-Knöpfe („Jetzt fortsetzen“ primär, „Abbrechen“), Enter/Esc, mittig über dem Hauptfenster.
* **Grenze der Methode:** Im Feldmodell kostet jeder Kern im Schnitt ~0,6 Hard-Locks, weil die Kantensuche den ersten instabilen Wert treffen muss. Deutlich weniger geht nur mit einer Tiefengrenze oder einem anderen Fehlersignal vor dem Hänger.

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
