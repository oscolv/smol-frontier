# Ten years of water hyacinth on the Endhó reservoir, Mexico: an auditable Sentinel-2 and Sentinel-1 record and the growth of the 2024 outbreak

> **Draft, not submitted.** Target: *Environmental Monitoring and Assessment*.
> `[PENDING Pn]` marks what the repository cannot supply; the list is in
> [`pending.md`](pending.md). The source of every number is in
> [`sources.md`](sources.md).

Oscar Olvera Neria¹ `[PENDING P5: co-authors, ORCID, corresponding address]`

¹ Universidad Autónoma Metropolitana, Unidad Azcapotzalco, Mexico City, Mexico

## Abstract

The Endhó reservoir (Hidalgo, Mexico) receives wastewater from Mexico City and
carries large floating mats of water hyacinth (*Eichhornia crassipes*). We
describe an open, deterministic method that maps the mats from Sentinel-2 with
a two-stage Gaussian mixture model. It uses the daily reservoir level to remove
vegetation that grows on the exposed bed in the dry season. The Sentinel-2
record used here has 468 scenes (February 2017 to November 2026). A separate
Sentinel-1 record has 460 descending passes (February 2017 to December 2026).
The annual median of the Sentinel-1 area stayed below 10 ha from 2017 to 2021
and reached 542 ha in 2025 and 631 ha in 2026, half of the reservoir polygon
(1261.75 ha). On 178 Sentinel-2 scenes where the bed correction cannot act, the
largest mat was 889 ha (21 December 2025). A logistic model of the 2024
outbreak gives an intrinsic growth rate of 0.044 d⁻¹ (95 % CI 0.036–0.054), a
doubling time of 15.7 days (12.9–19.0). The rate stayed between 0.040 and
0.044 d⁻¹ in every specification, whereas the plateau is weakly identified
(650–947 ha). On one dry-season scene the bed correction reduced 434 ha to 16 ha,
so uncorrected maps can report an outbreak that is not there. The mapped areas
have no design-based accuracy estimate yet: `[PENDING P1: accuracy and
adjusted area]`.

**Keywords:** water hyacinth; *Eichhornia crassipes*; Sentinel-2; Sentinel-1;
reservoir; logistic growth

## 1 Introduction

Water hyacinth is among the most invasive aquatic plants. Its mats can reduce
water clarity, phytoplankton production and dissolved oxygen, and their social
and economic effects depend on the extent of the invasion, the use of the water
body and the control method (Villamagna & Murphy, 2010). Extent is therefore
the first quantity that a manager needs, and it has to be measured often,
because the plant grows fast: field work in Rawapening Lake, Indonesia, reports
relative growth rates of 6.4–7.3 % per day and doubling times of 9.6–10.8 days
(Prasetyo et al., 2021).

Satellites measure extent repeatedly. Sentinel-2 offers 10 m multispectral
images (Drusch et al., 2012), and Sentinel-1 radar has been shown to detect
water hyacinth when an infestation exceeds about a quarter of a hectare
(Simpson et al., 2022). `[PENDING P4: two or three more studies of
Sentinel-2 hyacinth mapping, prior work on Endhó, and the references for OPERA
RTC-S1, the Lee filter and NDRE]`

A reservoir with a strong annual drawdown adds a difficulty. As the level falls,
the bed is exposed and is colonised by vegetation that is spectrally close to a
floating mat. An uncorrected map counts it as hyacinth, and the error is largest
in the dry season, when public concern is often high. A second difficulty is
auditability: areas quoted for the same reservoir and month are hard to compare
when the method, the date and the treatment of clouds are not stated.

We address both. The objectives are (1) to describe a reproducible method that
maps hyacinth on the Endhó reservoir and corrects it for exposed bed; (2) to
report how the mat changed from 2017 to 2026 with two sensors;
(3) to estimate the growth rate of the 2024 outbreak with its uncertainty; and
(4) to assess the accuracy of the maps with a preregistered sample
`[PENDING P1]`.

## 2 Study area

The Endhó reservoir lies on the Tula River between Tula de Allende and
Tepetitlán, in the state of Hidalgo, near 20.14° N, 99.37° W. It was built
between 1947 and 1952, and it has received wastewater from Mexico City since the
early 1970s; recent monitoring describes it as severely contaminated and
eutrophic (Pedrozo-Acuña et al., 2026).

The spillway crest is at 2018.00 m above sea level, for a volume of 182.0 hm³
(SRH, n.d.). We use a fixed reservoir polygon of 1261.75 ha, drawn from the
pixels with at least 25 % water occurrence in the JRC Global Surface Water data
(Pekel et al., 2016) (Fig. 1). The level follows an annual cycle: from 2019 to
2024 its yearly minimum was between 2004.16 and 2007.31 m, more than 10 m below
the crest. The year 2026 is an exception, with a level of at least 2017.08 m on
every recorded day up to 24 November.

![Fig. 1](figures/fig1_study_area.png)

**Fig. 1** Endhó reservoir. Line: the reservoir polygon (1261.75 ha). Colour:
flood stage, the lowest level at which each 10 m pixel is under water. Pixels
with a high flood stage are the first to be exposed in the dry season.

## 3 Data

**Sentinel-2.** Level-2A surface reflectance, tile 14QMH, bands B02, B03, B04,
B05, B08, B8A and B11 with the scene classification layer (SCL). The analysis
uses the reference series v2026-11-19: 468 scenes from 6 February 2017 to
8 November 2026, one per date.

**Sentinel-1.** OPERA RTC-S1 radiometrically terrain-corrected backscatter (VV
and VH, 30 m), produced by NASA/JPL from Copernicus data and distributed by the
Alaska Satellite Facility. The reference series v2026-12-17 has 911 passes from
4 January 2017 to 14 December 2026. Only the 460 descending passes (relative
orbit 41, 06:33 local time), which run from 18 February 2017 to 11 December
2026, are used for area.

**Reservoir level.** Daily level and stored volume from the National Hydrometric
Information System (SIH, CONAGUA), station ENDHD, from 1951 to 24 November 2026.

**Surface water occurrence.** JRC Global Surface Water v1.4 (Pekel et al., 2016).

The planned end of the study period is 26 December 2026. `[PENDING P2: the
committed series end before that date; replace them with the frozen run and
regenerate the tables and figures]`

## 4 Methods

### 4.1 Status of each analysis

Preregistered, preset and exploratory results are kept apart (Table 1). Only
the accuracy assessment is preregistered. The identity gates have pass criteria
fixed in the code, but they test whether two implementations agree, not whether
the maps are right. Everything else was specified after seeing the data and is
exploratory.

**Table 1** Status of the analyses

| Analysis | Status | Section |
|---|---|---|
| Map accuracy and adjusted area, 940 points | Preregistered, result pending `[PENDING P1]` | 4.7, 5.5 |
| Sentinel-2 to PlanetScope agreement | Status to be confirmed, result pending `[PENDING P3]` | 5.5 |
| Identity gates, Sentinel-2 and Sentinel-1 | Preset criterion | 4.6, 5.1 |
| Exposed-bed example, threshold sensitivity | Exploratory | 5.1, 5.2 |
| Series, 2017–2026 | Exploratory (descriptive) | 5.3 |
| Same-day comparison of Sentinel-1 and Sentinel-2 | Exploratory | 5.3 |
| Logistic growth of the 2024 outbreak | Exploratory | 5.4 |

### 4.2 Sentinel-2 classification

Digital numbers become reflectance as DN/10 000 plus an offset of −0.1 for
products of processing baseline 04.00 or later that still need it. The 20 m
bands are resampled to the 10 m grid. A pixel is valid when it lies in the
polygon, its SCL class is not no-data, saturated, cloud, cirrus or cloud
shadow, and it does not meet a spectral cloud test (B02 > 0.07, B11 > 0.10 and
B02 > 0.85 B04). The spectral test catches haze that the SCL misses.

The classifier uses NDVI, the red-edge index NDRE (B8A, B05), MNDWI (Xu, 2006),
a bare soil index, the difference NSD = B08 − B11, and the floating algae index
FAI (Hu, 2009). It works in this order:

1. *Pre-masks.* Bare soil is identified in a 150 m strip along the shore by
   joint limits on five indices. Pixels with B08 < 0.12 and NSD < 0.15 are
   water.
2. *Water or mat.* A two-component Gaussian mixture on FAI and NDVI is fitted to
   the remaining pixels of each scene. A pixel is water when its posterior
   probability is at least 0.80.
3. *Dense or interface.* A second two-component mixture on NDVI and NDRE splits
   the mat into dense hyacinth (posterior ≥ 0.55) and interface, which is mat
   edge or sparse cover.
4. *Rescue.* Water pixels with NDVI > 0.30 and B08 > 0.15 become interface,
   since turbid water does not produce both.
5. *Substrate.* Mat pixels with NSD < 0.10 within about 50 m of bare sediment
   are vegetation on sediment and become soil.
6. *Haze.* Vegetation seen through thin haze (NDVI > 0.5, valid SCL, flagged only
   by the spectral test) and inside the day's water surface is classified with
   the models already fitted, so no other pixel changes.
7. *Dark soil.* Soil pixels at or below the day's level that are dark in B08 and
   B11 become water.

Total hyacinth is dense plus interface. The models are fitted to each scene with
a fixed random seed, so a given input always gives the same map. The seventh step
moves area only from soil to water, never hyacinth.

### 4.3 Scene quality

A scene is GOOD when at least 85 % of the reservoir is valid, at most 10 % is
cloud and the water and mat components are separated (separability ≥ 1.5). Scenes
with less than 80 % valid area are rejected. Cloud hides hyacinth, so area on a
partly clouded scene is a lower bound. We therefore use only FULL scenes: GOOD,
with at least 95 % valid area.

### 4.4 Exposed-bed correction

The stage–area curve comes from the SIH level–volume pairs (12 226 pairs up to
20 September 2026), with 0.10 m median bins, three official points of the dam as
anchors, isotonic regression and a smoothing spline, whose derivative is the
area. Each pixel of the polygon receives a flood stage by ranking pixels by water
occurrence and matching the cumulative area to the curve.

On each date, hyacinth on pixels whose flood stage is above the level plus a
margin is removed. The margin adds to the level the uncertainty of the curve
(the larger of its model error, 25–66 ha, and its bootstrap half-width), so that
a mat along the shore is not removed because of an error in the curve. The class
map is not changed.

The committed Sentinel-2 series holds raw areas, not corrected ones. For the
multi-year analysis we therefore separate the scenes on which the correction
*cannot act*: those whose level plus margin reaches the highest flood stage of
the reservoir (2017.41 m). On those scenes no pixel can be removed, and raw and
corrected areas are equal by construction. We call them bed-free scenes.
`[PENDING P2: with the corrected series, all FULL scenes can be used]`

### 4.5 Sentinel-1 classification

VV and VH are filtered with a 3 × 3 Lee filter at 30 m and classified on the
10 m grid of the flood-stage map; the effective resolution remains 30 m. A pixel
is hyacinth when VH exceeds a threshold that depends on the regime of the
descending pass: −18.0 dB when the expected exposed bed is above 50 ha, −15.5 dB
otherwise, and −16.0 dB when no level is available. Patches under 0.25 ha are
dropped (Simpson et al., 2022), and the correction of section 4.4 is applied.
Ascending passes are not used, because they underestimate and displace large
mats. The thresholds were chosen against PlanetScope and Sentinel-2 areas, so
the two series are not independent in calibration, although they are independent
in measurement.

Same-day pairs are compared on FULL, bed-free Sentinel-2 dates with a descending
pass. We report Pearson's r, the median and mean difference and the root mean
square difference, for all pairs and for mats below and above 100 ha.

### 4.6 Reproducibility

The method is a re-implementation, without shared code, of the first author's
earlier research software. An identity gate compares both on every scene; it
passes when the median absolute difference in total hyacinth is at most 10 ha
and the 95th percentile at most 25 ha, with no failed scene. For Sentinel-1 the
gate requires the same raw area on every pass.

### 4.7 Accuracy assessment (preregistered)

`[PENDING P1]` The design in the project's specification follows Olofsson et al.
(2014) and Stehman (2014): a stratified random sample of points, with the
published map classes as strata, labelled by human interpreters on same-day
PlanetScope images at 3 m without sight of the map, and area estimated from the
reference labels with its confidence interval. The preregistered protocol, its
sample of about 940 points, its date and its deviations must be copied here from
the companion project, not reconstructed from this summary.

### 4.8 Growth model

The 2024 outbreak is described by a logistic curve,

A(t) = K / (1 + ((K − A₀)/A₀) e^(−rt)),

where r is the intrinsic growth rate, K the plateau and A₀ the area at t = 0,
all free. It is fitted by least squares on the logarithm of area, because the
areas span more than an order of magnitude. The window runs from 29 July 2024,
the first scene after the reservoir refilled, to 15 January 2025, the last scene
before a sharp drop. The 17 FULL scenes in it are fitted on corrected area.

The 95 % intervals are profile-likelihood intervals with an F-based cut-off
(Bates & Watts, 1988). Alternatives are compared by AICc on a common scale:
additive errors, and K fixed at the highest scene of the episode (866.42 ha) and
at that of a later season (889.34 ha). Robustness is checked with Huber and
Cauchy losses and without the scene of 11 December 2024, a one-day dip. A forward
check fits the scenes up to 21 November 2024 and predicts the eight later ones.
The window and the alternatives were chosen after seeing the series.

## 5 Results

### 5.1 Reproducibility and sensitivity

*Preset criterion.* The Sentinel-2 gate passes: over 468 scenes the median
absolute difference is 0.01 ha, the 95th percentile 0.11 ha and the maximum
0.43 ha, with the same quality class on all of them. The regime label agrees on
435 of 468 scenes; the 33 differences follow from step 7 of section 4.2, which
the reference lacks, and do not affect hyacinth. The Sentinel-1 gate reproduces
the raw area on 911 of 911 passes.

*Exploratory.* Moving the water threshold between 0.60 and 0.90 changes total
hyacinth by 0.00 ha in the median and by 6.78 ha at most, over the 465 scenes of
the earlier reference. At the extreme value of 0.99 the largest change is
22.68 ha. The dense threshold does not change the total at all but moves up to
124.54 ha between dense and interface, so we interpret only the total.

### 5.2 Effect of the exposed-bed correction

*Exploratory.* On 9 June 2024 the level was 2004.60 m. The scene is cloud-free
enough to be GOOD, and the raw map shows 434.35 ha of hyacinth. The correction
removes 418.69 ha and leaves 15.66 ha, a factor of 28. The seasonal peaks of raw
area in Fig. 2a (triangles) coincide with the annual minimum of the level
(Fig. 2c), and are much smaller in the corrected Sentinel-1 series
(Fig. 2b).

### 5.3 The mat from 2017 to 2026

*Exploratory.* Of the 468 Sentinel-2 scenes, 378 are FULL and 178 of these are
bed-free. Both sensors show two periods (Fig. 2, Table 2). From 2017 to 2021 the
annual median of Sentinel-1 was between 1.13 and 9.69 ha, and no bed-free
Sentinel-2 scene exceeded 62.39 ha. The Sentinel-1 median then rose every year, and since
late 2024 the mat has covered hundreds of hectares. The median went from
81.97 ha in 2024 to 542.28 ha in 2025 and 631.10 ha in 2026, or 50.02 % of the
polygon. The largest area on a bed-free Sentinel-2 scene is 889.34 ha, on
21 December 2025.

![Fig. 2](figures/fig2_series.png)

**Fig. 2** Water hyacinth and reservoir level. **a** Raw Sentinel-2 area on FULL
scenes; circles, bed-free scenes; triangles, scenes where the raw area may
include exposed bed. **b** Bed-corrected Sentinel-1 area on descending passes.
**c** Daily level (SIH). Dotted line: area of the reservoir polygon.

**Table 2** Hyacinth area by year (ha). Bed-free scenes fall unevenly over the
year, so their annual medians are not a trend estimate. The 2026 values cover
scenes up to 8 November (Sentinel-2) and 11 December (Sentinel-1)

| Year | S2 scenes | FULL | Bed-free | S2 bed-free median | S2 bed-free max | S1 passes | S1 median (25th–75th pct) | S1 max |
|---|---|---|---|---|---|---|---|---|
| 2017 | 14 | 9 | 6 | 7.09 | 11.83 | 34 | 1.21 (0.38–9.59) | 58.94 |
| 2018 | 44 | 35 | 20 | 9.37 | 35.39 | 59 | 1.13 (0.53–3.82) | 80.70 |
| 2019 | 56 | 45 | 23 | 19.64 | 62.39 | 60 | 9.69 (4.74–25.56) | 84.15 |
| 2020 | 54 | 48 | 14 | 19.70 | 41.05 | 61 | 8.33 (1.99–23.34) | 105.00 |
| 2021 | 53 | 40 | 19 | 5.95 | 13.75 | 59 | 3.16 (0.78–8.93) | 99.20 |
| 2022 | 45 | 35 | 16 | 70.61 | 244.80 | 29 | 15.26 (2.64–40.55) | 179.65 |
| 2023 | 52 | 41 | 3 | 203.14 | 242.48 | 27 | 47.16 (22.02–92.86) | 232.48 |
| 2024 | 51 | 42 | 19 | 428.95 | 866.42 | 24 | 81.97 (16.68–350.28) | 771.76 |
| 2025 | 52 | 47 | 22 | 656.99 | 889.34 | 49 | 542.28 (462.48–622.07) | 820.69 |
| 2026 | 47 | 36 | 36 | 602.45 | 862.29 | 58 | 631.10 (535.16–724.56) | 1041.93 |

The area changes within days. Sentinel-2 gives 525.51 ha on 3 November 2025 and
807.75 ha three days later, and 678.28 and 327.08 ha on 19 and 24 June 2026, all
on FULL scenes. Growth cannot produce such changes; compaction and spreading of
the mat by wind is a likely cause that these data do not test.

On 30 same-day pairs the sensors agree in rank and magnitude (r = 0.989), and
Sentinel-1 is lower, with a median difference of −11.13 ha and a root mean square
difference of 50.64 ha (Fig. 3, Table 3). The high r comes largely from the
range. Among the 17 pairs above 100 ha the difference runs from −96.35 to
+109.74 ha. Below 100 ha Sentinel-1 reads less than Sentinel-2 on all 13 pairs.

![Fig. 3](figures/fig3_sensor_pairs.png)

**Fig. 3** Same-day hyacinth area from Sentinel-1 and Sentinel-2 on bed-free FULL
scenes (n = 30). Dashed line: equality.

**Table 3** Same-day difference, Sentinel-1 minus Sentinel-2 (ha)

| Pairs | n | r | Median | Mean | RMS difference | Range |
|---|---|---|---|---|---|---|
| All | 30 | 0.989 | −11.13 | −12.23 | 50.64 | −96.35 to 109.74 |
| Sentinel-2 below 100 ha | 13 | 0.732 | −9.40 | −11.21 | 15.76 | −46.34 to −1.50 |
| Sentinel-2 from 100 ha | 17 | 0.929 | −22.01 | −13.00 | 65.85 | −96.35 to 109.74 |

### 5.4 Growth of the 2024 outbreak

*Exploratory.* Corrected area rose from 23.05 ha on 29 July to 866.42 ha on
16 December 2024. The logistic fit (Fig. 4) gives r = 0.04412 d⁻¹ (95 % CI
0.03641–0.05382), a doubling time of 15.71 days (12.88–19.04) in the exponential
phase, and K = 766.48 ha (650.24–946.54). The root mean square error is 92.46 ha,
R² on hectares is 0.891 and the leave-one-out error is 105.6 ha.

![Fig. 4](figures/fig4_growth_fit.png)

**Fig. 4** Logistic fit of the 2024 outbreak on a linear (**a**) and a logarithmic
(**b**) axis. Filled circles inside the shaded window are fitted.

The rate is stable. It lies between 0.03968 and 0.04412 d⁻¹ in all seven
specifications (Fig. 5, Table 4). Log errors are preferred to additive errors by
an AICc difference of about 15 (16.02 against 1.47, both relative to the best
model). AICc does not separate the models with K free and K fixed (all within 2),
so K is weakly identified. In the forward check the main model underestimates the
eight later scenes by 44.9 ± 47.3 ha (mean ± standard error), with a root mean
square error of 133.0 ha: the early rise foresees the order of the plateau, not
its value. The Durbin–Watson statistic is 2.66, on the side of
negative autocorrelation. Residuals depart from normality (Shapiro–Wilk p = 0.041) only because of the scene of
11 December 2024; without it p = 0.623.

![Fig. 5](figures/fig5_growth_robustness.png)

**Fig. 5** Growth rate in every specification, with 95 % profile intervals. Shaded:
interval of the main fit.

**Table 4** Growth models. The intervals of the Huber and Cauchy cases are
approximate; those with K fixed are conditional on K

| Specification | r (d⁻¹) | 95 % CI | Doubling time (d) | K (ha) |
|---|---|---|---|---|
| K free, log error (main) | 0.04412 | 0.03641–0.05382 | 15.71 | 766.48 |
| K free, additive error | 0.04303 | 0.02270–0.08648 | 16.11 | 792.88 |
| K fixed, 866.42 ha | 0.04040 | 0.03545–0.04642 | 17.16 | 866.42 |
| K fixed, 889.34 ha | 0.03968 | 0.03478–0.04559 | 17.47 | 889.34 |
| Huber loss | 0.04203 | 0.03584–0.05236 | 16.49 | 826.04 |
| Cauchy loss | 0.04121 | 0.03573–0.05221 | 16.82 | 847.13 |
| Without 11 December 2024 | 0.04304 | 0.03799–0.04898 | 16.10 | 825.42 |

### 5.5 Accuracy and agreement with PlanetScope

`[PENDING P1: preregistered. Error matrix in area proportions, user's and
producer's accuracy of hyacinth, adjusted area with 95 % CI, agreement between
readers.]`

`[PENDING P3: agreement between Sentinel-2 and PlanetScope from the frozen
run of the companion project.]`

No accuracy figure is reported in this draft.

## 6 Discussion

**A change of state.** The two sensors differ in physics and in resolution, and
both place the change in the same years: small mats until 2021, growth in 2022
and 2023, and hundreds of hectares since late 2024. The mat has not returned to
its former size since. These data do not identify the cause. In 2026 the level
never fell below 2017.08 m, so the usual drawdown did not take place; whether that
helped the mat persist, by leaving no plants stranded, is a hypothesis for
further work.

**Why the bed correction matters.** Without it, 9 June 2024 would be reported as
an outbreak of 434 ha, seven weeks before the real one began from 23 ha. Any
estimate for this reservoir at low water, by any sensor, should state how the
exposed bed was treated. The same applies to other reservoirs with a large
drawdown and a level record.

**Growth rate.** A doubling time of 15.7 days is slower than the 9.6–10.8 days
measured on plants in Rawapening Lake (Prasetyo et al., 2021). The quantities
differ. Ours is the net growth of the mapped area of a whole reservoir: it
includes losses, compaction and any removal, and it ignores growth in biomass per
unit area. In practice, from the start of the 2024 outbreak the area doubled
about every two weeks, so an outbreak seen at tens of hectares leaves weeks, not
months, before it covers hundreds. The plateau should not be used as a forecast,
since its interval spans almost 300 ha.

**Reading a single date.** Area can change by hundreds of hectares in days.
Changes over a season, or the effect of a removal programme, should therefore be
judged from many scenes. As an example, the press reported official figures of
900 ha in October 2025 and 443 ha in June 2026 (Na'a, 2026). In our series, FULL
scenes of June 2026 range from 327.08 to 678.28 ha, so 443 ha lies within the
range of a single month and one date per period cannot establish a halving. We
have no information on the method or date behind those figures. `[PENDING P6:
the author decides whether this comparison stays]`

**Two sensors.** Sentinel-1 sees through cloud, but it reads less than
Sentinel-2 on small mats, as expected from its 30 m resolution, and scatters by
up to about 110 ha on large ones. We use it to confirm the course of the series,
not to correct Sentinel-2.

## 7 Limitations

1. **No accuracy estimate yet.** The areas are pixel counts and carry the bias of
   the classifier. The identity gates show that the computation is reproducible,
   not that the maps are correct. `[PENDING P1]`
2. **Mixed pixels.** A 10 m pixel on a mat edge counts whole. The size of the
   resulting bias is `[PENDING P3]`.
3. **Raw optical series.** The committed Sentinel-2 series is not bed-corrected.
   The bed-free subset avoids the problem but has few scenes in some years (3 in
   2023) and few dry-season dates before 2026. `[PENDING P2]`
4. **Bed correction.** It relies on one stage–area curve, the water occurrence of
   a product that ends in 2021, and the assumption that pixels flood in the order
   of their occurrence. Sedimentation is not modelled. It has no field check here.
5. **Other vegetation.** The classes are defined by spectra, not by species. Some
   vegetation beside falsely identified soil is labelled soil (3.00 ha on
   16 December 2026), and its nature is not verified.
6. **Calibration of Sentinel-1.** Its thresholds were chosen with PlanetScope and
   Sentinel-2 data that partly overlap this period, so section 5.3 measures
   consistency, not validation.
7. **Growth model.** One outbreak, 17 scenes, and a window chosen after seeing the
   data. The profile intervals cover the error of the fit, not the choice of
   window or the bias of the maps.
8. **Period.** The committed series end on 8 November (Sentinel-2) and
   14 December 2026 (Sentinel-1), before the planned end of the study.

## 8 Conclusions

An open and deterministic method gives a ten-year record of water hyacinth on the
Endhó reservoir. The mat went from an annual median of a few hectares in 2017–2021 to about half of
the reservoir in 2026. The 2024 outbreak doubled about every 16 days. Correcting
for the exposed bed is essential here: on one dry-season date it removed 96 % of
the mapped area. The accuracy of the maps remains to be reported before the areas
are used as absolute values. `[PENDING P1]`

## Declarations

- **Funding:** `[PENDING P5]`
- **Competing interests:** `[PENDING P5]`
- **Author contributions:** `[PENDING P5]`
- **Use of AI tools:** this draft was prepared with Claude (Anthropic) from the
  repository's committed data and documents. `[PENDING P5: the author reviews it
  and adapts this statement to the journal's policy]`
- **Data and code availability:** code (MIT) and reference series (CC BY 4.0) at
  <https://github.com/oscolv/smol-frontier>. Tables 2–4 and Figs. 1–3 are
  regenerated by `experiments/article_series.py`; Figs. 4–5 come from `smolf
  analysis logistic`. `[PENDING P2: archived release with DOI]`

## References

Bates, D. M., & Watts, D. G. (1988). *Nonlinear regression analysis and its
applications*. Wiley.

Drusch, M., Del Bello, U., Carlier, S., Colin, O., Fernandez, V., Gascon, F.,
Hoersch, B., Isola, C., Laberinti, P., Martimort, P., Meygret, A., Spoto, F.,
Sy, O., Marchese, F., & Bargellini, P. (2012). Sentinel-2: ESA's optical
high-resolution mission for GMES operational services. *Remote Sensing of
Environment*, *120*, 25–36. <https://doi.org/10.1016/j.rse.2011.11.026>

Hu, C. (2009). A novel ocean color index to detect floating algae in the global
oceans. *Remote Sensing of Environment*, *113*(10), 2118–2129.
<https://doi.org/10.1016/j.rse.2009.05.012>

Na'a, J. (2026, June 30). Reducen a la mitad el lirio acuático en la Presa Endhó
tras ocho meses de trabajo. *Excélsior*.
<https://www.excelsior.com.mx/nacional/reducen-mitad-lirio-acuatico-presa-endho-tras-ocho-meses-trabajo>

Olofsson, P., Foody, G. M., Herold, M., Stehman, S. V., Woodcock, C. E., &
Wulder, M. A. (2014). Good practices for estimating area and assessing accuracy
of land change. *Remote Sensing of Environment*, *148*, 42–57.
<https://doi.org/10.1016/j.rse.2014.02.015>

Pedrozo-Acuña, A., Ramírez-Salinas, N., López-López, M. R., Bustos-Montes, J. C.,
& Mendoza-Cázares, E. Y. (2026). Surface and groundwater quality in the Tula
Valley, Mexico. *Water*, *18*(10), 1209. <https://doi.org/10.3390/w18101209>

Pekel, J.-F., Cottam, A., Gorelick, N., & Belward, A. S. (2016). High-resolution
mapping of global surface water and its long-term changes. *Nature*, *540*,
418–422. <https://doi.org/10.1038/nature20584>

Prasetyo, S., Anggoro, S., & Soeprobowati, T. R. (2021). The growth rate of water
hyacinth (*Eichhornia crassipes* (Mart.) Solms) in Rawapening Lake, Central Java.
*Journal of Ecological Engineering*, *22*(6), 222–231.
<https://doi.org/10.12911/22998993/137678>

Simpson, M. D., Akbari, V., Marino, A., Prabhu, G. N., Bhowmik, D., Rupavatharam,
S., Datta, A., Kleczkowski, A., Sujeetha, J. A. R. P., Anantrao, G. G., Poduvattil,
V. K., Kumar, S., Maharaj, S., & Hunter, P. D. (2022). Detecting water hyacinth
infestation in Kuttanad, India, using dual-pol Sentinel-1 SAR imagery. *Remote
Sensing*, *14*(12), 2845. <https://doi.org/10.3390/rs14122845>

SRH (n.d.). *Memoria descriptiva de la presa Endó (Endhó)*, ID 1583. Secretaría de
Recursos Hidráulicos, Mexico.

Stehman, S. V. (2014). Estimating area and map accuracy for stratified random
sampling when the strata are different from the map classes. *International
Journal of Remote Sensing*, *35*(13), 4923–4939.
<https://doi.org/10.1080/01431161.2014.930207>

Villamagna, A. M., & Murphy, B. R. (2010). Ecological and socio-economic impacts
of invasive water hyacinth (*Eichhornia crassipes*): a review. *Freshwater
Biology*, *55*(2), 282–298. <https://doi.org/10.1111/j.1365-2427.2009.02294.x>

Xu, H. (2006). Modification of normalised difference water index (NDWI) to enhance
open water features in remotely sensed imagery. *International Journal of Remote
Sensing*, *27*(14), 3025–3033. <https://doi.org/10.1080/01431160600589179>
