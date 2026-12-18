# M1 air concentration in Icescopy 2.7.0

This [INP Analysis figure](m1-mle-air-concentration.png) shows a fresh maximum likelihood estimate for the same untreated M1 example used in the earlier guide. INP-toolkit 0.4.6 combined five dilutions with water-blank correction. The combined curve has 43 finite values from −28.5 to −7.5 °C, expressed as ice-nucleating particles per liter of sampled air.

The [capture script](../2026-10-04-inp/capture.py) uses the original M1 session and recording as external inputs. It performs the calculation in memory, checks the method and reports the units, and captures the native window. To reproduce it from the repository root with the original data and the Icescopy development environment, run

```sh
python resources/readme/2026-10-04-inp/capture.py \
  --session /path/to/M1.icescopy \
  --toolkit /path/to/inptk \
  --destination /path/to/new-figures
```
