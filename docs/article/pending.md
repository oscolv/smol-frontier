# What only the author can supply

| Id | Missing | Where it goes |
|---|---|---|
| P1 | Preregistered accuracy: protocol and its date, the sample (about 940 points), human labels, repeat and second-interpreter readings, declared deviations, and the resulting report. Issue #135 advises against kappa; confirm what the protocol says. | 4.7, 5.5, abstract, conclusions |
| P2 | The frozen Sentinel-2 `series.csv` with bed-corrected areas, and the Sentinel-1 series, up to 26 December 2026, with the run id, its sha256 and the SIH level record that covers them. Then an archived release with a DOI. | 3, 4.4, 5.3, Tables 2–3, Figs. 2–3 |
| P3 | The official Sentinel-2 to PlanetScope agreement from the companion project, and whether that comparison was preregistered. Summary figures only: no reflectance, UDM2, chips or band GeoTIFFs. | 5.5, 7 |
| P4 | Literature: closest Sentinel-2 studies, prior work on Endhó, references for OPERA RTC-S1, the Lee filter and NDRE. | 1, 4 |
| P5 | Co-authors, affiliations, ORCID, funding, competing interests, contributions, AI-use statement, and the choice of journal. | Title page, declarations |
| P6 | Whether to keep the comparison with the official figures reported by the press. The original CONAGUA document would be a better source. | 6 |

Not in the draft, on purpose:

- Sentinel-2 to PlanetScope figures quoted in issues or on endho.mx, and the
  PlanetScope value for 11 December 2024. Their data are not in this repository.
- Wet biomass. `docs/decisions.md` 20 keeps it out of the contract until the
  field method is published. It can be added if the author wants to report the
  2025 field work.
