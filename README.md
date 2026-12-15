
# Produktionsplanung bei unsicherer Solarleistung

Ein fiktiver Industriebetrieb plant am Vortag, wann und auf welcher Maschine seine Aufträge bearbeitet werden. Die PV-Anlage deckt einen Teil der Maschinenlast, der Rest kommt aus dem Stromnetz. Das Projekt untersucht, wie sich der Produktionsplan und seine im Rückblick berechneten Kosten verändern, wenn die Planung historische PV-Prognosefehler berücksichtigt.

Die Auftragsdaten kommen aus einer Excel-Tabelle, die fiktive Aufträge enthält. Für den historischen Vergleich dienen die bundesweiten Photovoltaik-Zeitreihen von SMARD als skalierte Referenzprofile für die fiktive Anlage. [SMARD-Marktdaten der Bundesnetzagentur](https://www.smard.de/home/downloadcenter/download-marktdaten/)

![Produktionspläne und Netzbezug am 23. Juni 2025](docs/plan_comparison_2025-06-29.png)
## Ergebnisse des Backtests

Auf **39 Testtagen vom 23. Juni bis 31. Juli 2025** senkte die Planung mit Day-ahead-Punktprognose die Netzstromkosten gegenüber der Liefertermin-Heuristik um **rund 75 %**. Beide Szenariovarianten sparten gegenüber der Punktprognose zusätzlich **0,21 €** über den gesamten Zeitraum.

| Verfahren | Netzbezug gesamt | Netzstromkosten gesamt | Höchste stündliche Netzleistung | Fristgerecht |
|---|---:|---:|---:|---:|
| Liefertermin-Heuristik | 1.171,48 kWh | 351,44 € | 17,85 kW | 312/312 |
| GGZ mit Day-ahead-Punktprognose | 291,84 kWh | 87,55 € | 10,18 kW | 312/312 |
| GGZ mit allen historischen Szenarien | 291,13 kWh | 87,34 € | 10,18 kW | 312/312 |
| GGZ mit acht ähnlichen Prognoseprofilen | 291,13 kWh | 87,34 € | 10,18 kW | 312/312 |

Damit sind alle 39 Tage direkt vergleichbar. Gegenüber der Punktprognose waren beide Szenariovarianten jeweils an vier Tagen günstiger, an einem Tag teurer und an 34 Tagen innerhalb eines halben Cents gleichauf. Die [Ergebnisdatei](results/backtest_daily.csv) enthält die 156 Tageswerte mit je einer Zeile pro Verfahren und Tag.

**Modellwahl für diesen Anwendungsfall.** Das GGZ-Modell mit Punktprognose ist der Standard. Der zusätzliche Kostenvorteil der Szenariomodelle beträgt in diesem Lauf rund 0,24 % gegenüber der Punktprognose. Beide Varianten erreichen dieselbe höchste Netzleistung. Die Ergebnisse beziehen sich auf acht fiktive Aufträge, einen konstanten Strompreis und ein skaliertes deutschlandweites PV-Profil. Der Backtest misst damit den Nutzen für diese Planungsinstanz und diesen Sommerzeitraum.

## Modelle

| Verfahren | Information für die Planung | Auswahl des Plans |
|---|---|---|
| Liefertermin-Heuristik | Aufträge und Maschinen | Aufträge mit frühem Liefertermin zuerst einplanen |
| Deterministisches MILP | Zusätzlich eine Day-ahead-Punktprognose der PV-Leistung | Netzstromkosten unter der Punktprognose minimieren |
| Stochastisches MILP mit allen historischen Szenarien | Punktprognose und Fehlerprofile aller zulässigen historischen Tage | Erwartete Netzstromkosten über die Szenarien minimieren |
| Stochastisches MILP mit ähnlichen Prognoseprofilen | Punktprognose und Fehlerprofile der acht Tage mit der ähnlichsten Day-ahead-Kurve | Erwartete Netzstromkosten über die ausgewählten Szenarien minimieren |

### Gemeinsames Planungsproblem

Der Planungshorizont besteht aus Slots $t=0,\ldots,T-1$ der Länge $\Delta$ in Stunden. Ein Auftrag wird ohne Unterbrechung auf einer geeigneten Maschine bearbeitet. Jede Maschine kann gleichzeitig höchstens einen Auftrag bearbeiten. Liefertermine sind harte Grenzen.

| Symbol | Bedeutung |
|---|---|
| $r_j$ | Frühester Start von Auftrag $j$ |
| $d_j$ | Späteste Fertigstellung von Auftrag $j$ |
| $M_j$ | Geeignete Maschinen für Auftrag $j$ |
| $p_{jm}$ | Bearbeitungsdauer von Auftrag $j$ auf Maschine $m$, in Slots |
| $q_{jm}$ | Konstante Leistungsaufnahme während dieser Bearbeitung, in kW |
| $c_t$ | Arbeitspreis für Netzstrom in Slot $t$, in €/kWh |

Startet der Auftrag zum Zeitpunkt $s$, belegt er die Slots $s$ bis $s+p_{jm}-1$. Er ist zum Zeitpunkt $s+p_{jm}$ fertig. Damit lautet die Menge zulässiger Maschinen-Startzeit-Paare:

$$
F_j= \lbrace (m,s):m\in M_j,\ s\in\lbrace0,\ldots,T-1
\rbrace,\
r_j\le s,\ s+p_{jm}\le \min(d_j,T) \rbrace.
$$

### Liefertermin-Heuristik

Die Reihenfolge folgt der *Earliest Due Date*-Regel (EDD). Die klassische Optimalitätsaussage betrifft die maximale Verspätung auf einer einzelnen Maschine bei gleichzeitig verfügbaren Aufträgen. Im vorliegenden Mehrmaschinen- und Energiekostenproblem dient die Regel als Heuristik. [Shakhlevich, *Due-Date Scheduling*, Abschnitt 1](https://www.stern.nyu.edu/om/faculty/pinedo/scheduling/shakhlevich/handout04.pdf#page=1)

1. Sortiere die Aufträge nach aufsteigendem Liefertermin und bei Gleichstand nach Auftrags-ID.
2. Prüfe für den nächsten Auftrag $j$ alle Paare $(m,s)\in F_j$. Ein Paar kommt infrage, wenn die Maschine während der gesamten Bearbeitungszeit frei ist.
3. Wähle das Paar mit der frühesten Fertigstellung $s+p_{jm}$. Löse Gleichstände über den früheren Start und danach über die Maschinen-ID auf.
4. Reserviere die Slots. Falls kein Paar verfügbar ist, markiere den Auftrag als ungeplant und fahre mit dem nächsten fort.

So lässt sich für jeden Testtag der Anteil aller Aufträge ausweisen, die die Heuristik fristgerecht einplant. Ein ungeplanter Auftrag kann auf eine frühere Belegungsentscheidung der Heuristik zurückgehen.

### Gemeinsame Nebenbedingungen der MILPs

Die zeitindizierte Variable $x_{jms}\in\lbrace0,1
 \rbrace $ gibt an, ob Auftrag $j$ auf Maschine $m$ in Slot $s$ startet. Variablen werden nur für $(m,s)\in F_j$ angelegt. Der zeitindizierte Ansatz folgt einer klassischen Formulierung für eine Maschine. Hier erhält die Startvariable zusätzlich einen Maschinenindex. [Sousa und Wolsey (1992), *Mathematical Programming*](https://link.springer.com/article/10.1007/BF01586059)

Jeder Auftrag startet genau einmal. In jedem Slot kann jede Maschine höchstens einen laufenden Auftrag bearbeiten.

$$
\begin{aligned}
\sum_{(m,s)\in F_j}x_{jms} &= 1 && \forall j,\\
\sum_j \sum_{s\in S_{jmt}}x_{jms} &\le 1 && \forall m,t.
\end{aligned}
$$

Die gesamte Maschinenlast in Slot $t$ in kW ist

```math
L_t(x)=\sum_j \sum_{(m,s)\in F_j,\; s\leq t\lt s+p_{jm}} q_{jm}\,x_{jms}.
```

### Deterministisches MILP mit Day-ahead-Punktprognose

Sei $\widehat v_t$ die Day-ahead-Punktprognose der verfügbaren PV-Leistung in kW. Das Modell verwendet kontinuierliche Variablen $g_t$ für den Netzbezug in kW. PV-Überschüsse haben im Modell keinen Erlös. Der Betrieb hat keinen Speicher. Bei positivem Strompreis gilt im Optimum $g_t=\max\lbrace0,L_t(x)-\widehat v_t
\rbrace$.

$$
\begin{aligned}
\min_{x,g}\quad &\Delta\sum_t c_t g_t\\
\text{unter den Bedingungen}\quad
&g_t\ge L_t(x)-\widehat v_t &&\forall t,\\
&g_t\ge 0 &&\forall t,
\end{aligned}
$$

zusammen mit den Produktionsbedingungen. In der ersten Version ist $c_t$ über den Tag konstant. Netzstromleistung mal Slotdauer ergibt die bezogene Energie in kWh.

### Stochastisches MILP mit PV-Szenarien

Die Szenarioerzeugung orientiert sich an der residualbasierten *Sample Average Approximation* von Kannan, Bayraksan und Luedtke. In unserer vereinfachten Anwendung verwenden wir die Day-ahead-Punktprognose von SMARD und addieren für jedes Szenario $\omega$ den beobachteten Fehlervektor eines historischen Tages $e^\omega=v^{\mathrm{Ist,\,hist}}-\widehat v^{\mathrm{hist}}$. Negative PV-Leistungen setzen wir auf null. Die $N$ Szenarien sind gleich gewichtet ($\pi_\omega=1/N$). [Kannan, Bayraksan und Luedtke (2025), *Data-Driven Sample Average Approximation with Covariate Information*, Operations Research, 73(6), 3245–3259](https://doi.org/10.1287/opre.2020.0533)

$$
v^\omega_t=\max\lbrace0,\widehat v_t+e^\omega_t
\rbrace.
$$

Für die Szenarien kommen nur historische Tage infrage, deren Prognosen und Istwerte zum Planungszeitpunkt bereits vorliegen. Wir übernehmen jeweils die Fehlerstunden eines Tages gemeinsam. Dadurch behalten sie ihre Zuordnung zu den Tageszeiten und den innerhalb dieses Tages beobachteten Verlauf. Die zweite Szenariovariante wählt die acht Tage mit dem kleinsten RMSE zwischen der damaligen und der aktuellen Day-ahead-Prognose über die Schichtstunden. Für die Modellierung von PV-Prognosefehlern als zeitlich zusammenhängende Verläufe siehe [Golestaneh, Pinson und Gooi (2016), *Applied Energy*](https://ideas.repec.org/a/eee/appene/v176y2016icp80-91.html).

In der ersten Stufe legt der Betrieb Maschinen und Startzeiten fest. Diese Variablen $x$ gelten für alle Szenarien. In der zweiten Stufe ergibt sich für jedes Szenario ein eigener Netzbezug $g_{t\omega}$. Die Zielfunktion sind die erwarteten Netzstromkosten. [Birge und Louveaux (2011), *Introduction to Stochastic Programming*, Kapitel 5](https://link.springer.com/book/10.1007/978-1-4614-0237-4)

$$
\begin{aligned}
\min_{x,g}\quad &\Delta\sum_\omega\pi_\omega\sum_t c_tg_{t\omega}\\
\text{unter den Bedingungen}\quad
&g_{t\omega}\ge L_t(x)-v^\omega_t &&\forall t,\omega,\\
&g_{t\omega}\ge0 &&\forall t,\omega,
\end{aligned}
$$

zusammen mit denselben Produktionsbedingungen. Ein einziges Szenario mit Gewicht eins und Profil $\widehat v$ ergibt das deterministische Modell.

### Handrechenfall

Zwei einstündige Aufträge sind ab 10 Uhr verfügbar und können nur auf M1 bearbeitet werden. Auftrag A benötigt 8 kW und muss bis 14 Uhr fertig sein. Auftrag B benötigt 4 kW und muss bis 13 Uhr fertig sein. Der angenommene Tarif beträgt 0,30 €/kWh.

| Slot | PV-Punktprognose (kW) | Wenig Sonne (kW) | Viel Sonne (kW) |
|---|---:|---:|---:|
| 10–11 Uhr | 1 | 1 | 1 |
| 11–12 Uhr | 7 | 7 | 7 |
| 12–13 Uhr | 8 | 2 | 14 |
| 13–14 Uhr | 5 | 5 | 5 |

Beide Szenarien haben Gewicht $1/2$. Ihr Mittel entspricht der Punktprognose.

| Verfahren | Start A | Start B | Kosten bei wenig Sonne | Kosten bei viel Sonne | Erwartete Kosten |
|---|---:|---:|---:|---:|---:|
| Liefertermin-Heuristik | 11 Uhr | 10 Uhr | 1,20 € | 1,20 € | 1,20 € |
| Deterministisches MILP | 12 Uhr | 11 Uhr | 1,80 € | 0,00 € | 0,90 € |
| Stochastisches MILP | 11 Uhr | 12 Uhr | 0,90 € | 0,30 € | 0,60 € |

Die Punktprognose legt den stromintensiven Auftrag A in den Slot mit der höchsten erwarteten PV-Leistung. Das Szenariomodell legt A in den Slot mit verlässlichen 7 kW und setzt den kleineren Auftrag B der unsicheren Mittagsleistung aus.

### Historische Auswertung

Der Auftragssatz ist an allen Testtagen gleich. Die beiden Maschinen stehen von 08:00 bis 17:00 Uhr zur Verfügung. Der angenommene Netzstromtarif beträgt 0,30 €/kWh. Die historischen Fehlerprofile stammen vom 1. Januar bis 22. Juni 2025. Der unmittelbare Vortag wird als zeitlicher Puffer ausgeschlossen. Damit sind am ersten Testtag 172 historische Profile zulässig, an den übrigen Tagen 173.

Die SMARD-Viertelstundenwerte werden zu Stundenwerten aggregiert. Prognosen und Istwerte werden mit demselben Faktor auf die fiktive Anlage skaliert. Die höchste prognostizierte Stundenleistung im historischen Zeitraum entspricht dabei einer Referenzleistung von 14 kW.

Für jeden Testtag wird zuerst mit den am Vortag verfügbaren Daten geplant. Anschließend wird die tatsächliche PV-Leistung $v_t^{\mathrm{Ist}}$ für den festgelegten Plan eingesetzt. Daraus ergeben sich die Netzleistung und die Kennzahlen:

$$
g_t^{\mathrm{Ist}}=\max\lbrace0,L_t(x)-v_t^{\mathrm{Ist}}
\rbrace,\qquad
K^{\mathrm{Ist}}=\Delta\sum_t c_tg_t^{\mathrm{Ist}},\qquad
P_{\max}^{\mathrm{Ist}}=\max_t g_t^{\mathrm{Ist}}.
$$

Berichtet werden Netzstromkosten, maximale Netzleistung pro Slot und der Anteil fristgerecht eingeplanter Aufträge. Die Planbarkeit aller Aufträge wird pro Verfahren ausgewiesen. Für den direkten Kostenvergleich zählen Tage, an denen alle Verfahren sämtliche Aufträge eingeplant haben. So gehen ausgelassene Aufträge bei der Heuristik nicht als Kostenvorteil in den Vergleich ein.

## Backtest ausführen

Führe die folgenden Befehle im Projektordner unter Windows PowerShell aus.

```powershell
python -m pip install openpyxl scipy matplotlib
python .\src\backtest_planning.py
```

Das Skript verwendet standardmäßig [den Tagesauftragssatz](data/orders/Auftraege_Tagesplanung.xlsx) und [das erweiterte PV-Profil](data/pv/pv_hourly_2025_jan_jul.csv). Es schreibt die Ergebnisse nach `results/backtest_daily.csv`. Die gemischt-ganzzahligen Modelle werden mit [SciPy, `scipy.optimize.milp`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.milp.html) gelöst.

## Quellen

- **PV-Daten.** Bundesnetzagentur | SMARD.de. *Marktdaten*, Kategorien „Prognostizierte Erzeugung Day-Ahead – Photovoltaik“ und „Realisierte Erzeugung – Photovoltaik“ für Deutschland. Lizenz CC BY 4.0. Projektbearbeitung umfasst Stundenaggregation und Skalierung. [Marktdaten](https://www.smard.de/home/downloadcenter/download-marktdaten/) · [Lizenz und Namensnennung](https://www.smard.de/home/datennutzung)
- **Liefertermin-Heuristik.** Shakhlevich, N. V. *Basic Scheduling Algorithms for Single Machine Problems: Due-Date Scheduling*, Abschnitt 1 zur Earliest-Due-Date-Regel. [Vorlesungsunterlagen](https://www.stern.nyu.edu/om/faculty/pinedo/scheduling/shakhlevich/handout04.pdf#page=1)
- **Zeitindizierte Startvariablen.** Sousa, J. P. & Wolsey, L. A. (1992). *A time indexed formulation of non-preemptive single machine scheduling problems*. Mathematical Programming, 54, 353–367. [DOI](https://doi.org/10.1007/BF01586059)
- **Residualbasierte Szenarien.** Kannan, R., Bayraksan, G. & Luedtke, J. R. (2025). *Data-Driven Sample Average Approximation with Covariate Information*. Operations Research, 73(6), 3245–3259. [DOI](https://doi.org/10.1287/opre.2020.0533)
- **PV-Prognosefehler als Trajektorien.** Golestaneh, F., Pinson, P. & Gooi, H. B. (2016). *Generation and evaluation of space–time trajectories of photovoltaic power*. Applied Energy, 176, 80–91. [DOI](https://doi.org/10.1016/j.apenergy.2016.05.025)
- **Zweistufige stochastische Optimierung.** Birge, J. R. & Louveaux, F. (2011). *Introduction to Stochastic Programming*, Kapitel 5, *Two-Stage Recourse Problems*. Springer. [DOI](https://doi.org/10.1007/978-1-4614-0237-4_5)


# solar-production-scheduling
Production Scheduling under Solar Uncertainty A day-ahead comparison of due-date heuristics, deterministic MILP, and scenario-based optimization.
