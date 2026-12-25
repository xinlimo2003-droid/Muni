# muniQuant Qualifiers – Trainingsdaten

Komplett synthetische Daten (kein echter Markt; die Kalenderdaten ab 2021-12-16 dienen nur der Zeitachse).

- `prices_hourly.csv`: 12 Stundenbars pro Handelstag (Mo–Fr), `timestamp` = Beginn des Bars (08:00 … 19:00),
  `bar_end` = Ende. Tagesschluss 20:00. Der 08:00-Bar enthält die Bewegung über Nacht; sein `open` ist der Vortagesschluss.
- `prices_daily.csv`: dieselben Daten als Tagesbars.
- `news.csv`: alle News mit exaktem Veröffentlichungszeitpunkt (`timestamp`), Fenster (`pre_open` 00:00–07:59,
  `intraday`, `after_close` 20:00–23:59), Kategorie, Sentiment, Stärke. `tradable_from_bar` = der erste Stundenbar,
  ab dem man auf die News reagieren kann (Open dieses Bars).
- Live wird im identischen Format gehandelt.

Zeitraum: 2021-12-16 bis 2026-12-16 (1305 Handelstage, 15660 Stundenbars, 11982 News). Daten nur für die eigene Teilnahme.

## Formeln (wie in der Chart-Ansicht der Plattform)

Für Schlusskurse C_t einer Zeitreihe (Stunden- oder Tagesbars), t = 1, 2, …:

- Rendite: r_t = C_t / C_(t−1) − 1.
- Einfacher gleitender Durchschnitt, Länge n: SMA_t = (C_t + C_(t−1) + … + C_(t−n+1)) / n.
- Exponentieller gleitender Durchschnitt, Länge n: a = 2 / (n + 1), EMA_t = a · C_t + (1 − a) · EMA_(t−1),
  Start EMA_1 = C_1.
- Bollinger-Bänder, Länge n, Faktor k: SMA_t ± k · Standardabweichung (Grundgesamtheit) von C_t … C_(t−n+1).
- RSI nach Wilder, Länge n: Änderung D_t = C_t − C_(t−1), Gewinn U_t = max(D_t, 0), Verlust V_t = max(−D_t, 0).
  Start: AU = Mittel der ersten n Gewinne, AV = Mittel der ersten n Verluste; danach
  AU_t = ((n − 1) · AU_(t−1) + U_t) / n und AV_t = ((n − 1) · AV_(t−1) + V_t) / n.
  RSI_t = 100 − 100 / (1 + AU_t / AV_t), bei AV_t = 0 ist RSI_t = 100. Nach einigen Dutzend Werten hängt der RSI
  praktisch nicht mehr vom Startpunkt ab.

## Stand dieses Downloads

Zeitraum 2021-12-16 bis 2026-12-16, 15660 Stundenbars. Live-Session 1 beginnt mit dem nächsten Handelstag.
