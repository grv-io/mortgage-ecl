# Model Validation Memo

**Model:** Mortgage expected credit loss and stress-testing engine (PD, LGD, EAD, lifetime projection)
**Date:** 4 December 2026, version 2 (after remediation) · **Structure follows:** Federal Reserve SR 11-7, Guidance on Model Risk Management

> **Independence.** SR 11-7 asks for validation by someone who did not build the model. Here the builder and the validator are the same, so this memo is a self-assessment. It follows the same three questions a validator asks: is the design sound, do the results match reality, and how does it compare with an alternative?

---

## 1. Verdict

**The engine is sound in design and direction. Its headline numbers should be read as a range, not a point.**

- It is fit for comparing scenarios, ranking segments by risk, and explaining what drives loss.
- It is **not** fit for setting an actual loss reserve. Two findings remain open (Section 6).
- Baseline lifetime loss is **0.05%** of balance, supported range about **0.04% to 0.20%**. Stressed loss is **0.32%**, supported range about **0.27% to 0.57%**.

**What changed since version 1 of this memo.** Version 1 reviewed the first build (0.15% baseline, 0.57% stressed) and raised three high-severity findings. Two were remediated and the PD model was re-estimated to include recent years. Section 7 describes each change and its measured effect.

## 2. What was reviewed

| Component | Method | Trained on |
|---|---|---|
| PD, 12-month | Logistic regression, 16 inputs including state unemployment (level and change) and state house price growth | Development: December cohorts 2005 to 2015. Final: all cohorts except COVID (2019, 2020) |
| LGD | Chance of liquidation (logistic) × share lost (linear), with an extra low-LTV term | Default episodes starting 2005 to 2011 |
| EAD | 99.2% of current balance | Measured on 51,028 defaults |
| Projection | Year by year to maturity, Fed 2026 Baseline and Severely Adverse | December 2025 book, 106,337 loans, $13.33 billion |

## 3. Conceptual soundness

**Sound**

- Default at 90 days past due with a 12-month cure rule matches regulatory practice.
- PD and LGD share one default definition, so their product is consistent.
- Every loan-level input is known at the snapshot date. No information from after the outcome is used.
- All PD coefficients have the expected direction. The significant ones are stable between the development and final fits.
- Testing is out-of-time on the development model, and standard errors are clustered by year.

**Questions**

- The macro inputs describe the outcome year. That is correct for a stress test and means the model cannot forecast on its own.
- Unemployment is state-level in training, but the Fed scenario is national, so every state receives the same change in the projection.
- Among defaulted loans, a higher credit score raises the chance of liquidation. This is observed in the data and not explained.
- The cure period, the long-run averages and the prepayment table are judgement calls.

## 4. Outcomes analysis

| Test | Result | Reading |
|---|---|---|
| PD on unseen years, ranking | AUC 0.850, Gini 0.70 | Good. 0.75 for loans paying on time |
| PD on unseen years, level (development model) | Predicted 0.43%, actual 0.55% | About 20% low |
| PD on the same years, final model | Predicted 0.51%, actual 0.55% | Good, but these years are now in the fit |
| PD by year, training years | Within about 15% every year | Good. The first version missed 2010 by 23% |
| LGD on unseen years | Predicted 18.6%, actual 16.7% | About 2 points high, the cautious side |
| LGD on unseen years, LTV 40 or below | Predicted 4.6%, actual 5.1% | Good. The first version predicted 10.7% |
| Engine back-test, 3-year loss from Dec 2007 | Model 2.28%, actual 2.62% | Good, but inside the training years |
| Engine back-test from Dec 2010 | Model 0.52%, actual 0.98% | Poor: about half the actual loss |
| Engine back-test from Dec 2013 | Model 0.30%, actual 0.21% | Fair |
| Engine back-test from Dec 2016 (unseen) | Model 0.10%, actual 0.06% | Fair in absolute terms, 75% high in relative terms |

## 5. Benchmarking against a challenger

A gradient-boosted tree model (XGBoost) was trained on the same data and inputs as the development PD model.

| | Logistic (the model) | XGBoost (challenger) |
|---|---|---|
| AUC on unseen years | 0.850 | 0.866 |
| AUC, loans paying on time | 0.754 | 0.781 |
| Predicted vs actual 0.55% | 0.43% | 0.51% |
| Average error in yearly default rate, unseen years | 0.16 points | 0.06 points |
| Year-1 PD of today's book, baseline | 0.40% | 0.72% |
| Year-1 PD, unemployment +3.0 points | 1.57% | 0.98% |
| Year-1 PD, unemployment +4.5 points (Fed stress) | 2.08% | 1.04% |

- **The challenger is better in normal times.** It ranks loans better by about 1.5 AUC points and tracks the yearly default rate much more closely.
- **Both models agree on what matters.** The rank correlation of input importance is 0.93. Both put current LTV, credit score and loan age in the top three.
- **The challenger cannot do a stress test.** Its PD barely moves (0.98% to 1.04%) when the unemployment shock grows from 3.0 to 4.5 points, because a tree model cannot go beyond the largest values it was trained on.

**Conclusion:** keeping the logistic model is justified for stress testing. The price is about 1.5 AUC points and weaker calibration in recent years, which the final re-estimation addresses in level only.

## 6. Findings and status

| # | Finding | Evidence | Severity | Status |
|---|---|---|---|---|
| 1 | **Today's book is unlike the training data.** | Population stability index for current LTV, training vs book: 5.8 (above 0.25 means a different population). 24% of the book has an LTV below the lowest 1% of training. Average loan age 125 months against 29. | **High** | Open. Cannot be fixed with this data |
| 2 | **LGD for low-LTV loans rests on few defaults.** | Only 828 past defaults had an LTV of 40 or below; 85% of the book is there. Model LGD on the book averages about 2%. If LGD is floored at 5%, baseline loss is 0.20% in place of 0.05%. | **High** | Bias remediated (Section 7). Thin data remains |
| 3 | **The unemployment effect rested on three years.** | Version 1: without the 2007 to 2009 cohorts the coefficient was −0.06 (p = 0.70) and the model predicted 1.84% against an actual 3.11%. | Medium (was High) | Remediated in part: now 2.25%, both unemployment terms significant |
| 4 | **The stress scenario is outside the training range.** | National unemployment +4.5 points in a year against a maximum of 3.0 in training. A further 10-point fall in house prices raises stressed loss by 81%. | Medium | Open |
| 5 | **The development model under-predicts recent years.** | 2023 to 2025 default rates are about a third above the development model. | Medium | Final model re-estimated on those years. No unseen-data test of the final model |
| 6 | **Engine back-test errors** outside the crisis start. | Section 4. | Medium | Improved from about 2× to about 1.5× |
| 7 | **Cured loans are under-predicted** and mostly COVID cures. | Final model 2.9%, actual 3.4% (development model 2.2%). | Low | Improved |
| 8 | **Prepayment and long-run assumptions.** | Halving prepayment raises baseline loss 22%. Long-run house price growth of 3% in place of 5.5% raises it 29%. | Low | Open |
| 9 | **No independent validation, no discounting, cures booked at zero loss.** | Design. | Low | Open |

### Sensitivity of lifetime expected loss (% of balance)

| Change | Baseline | Severely Adverse |
|---|---|---|
| **As built** | **0.054%** | **0.32%** |
| House prices fall 10 points more in 2026 | 0.054% | 0.57% |
| Unemployment rises 1 point more in 2026 | 0.054% | 0.36% |
| Long-run house price growth 3% | 0.070% | 0.36% |
| Prepayment halved | 0.066% | 0.34% |
| Prepayment 50% higher | 0.046% | 0.30% |
| PD odds 25% higher | 0.066% | 0.38% |
| PD model from 2005 to 2015 only | 0.042% | 0.27% |
| LGD never below 5% | 0.196% | 0.51% |
| LGD 50% higher | 0.081% | 0.47% |
| LGD 10% lower (removes the test bias) | 0.048% | 0.28% |

## 7. Remediation carried out

**A. Unemployment evidence (finding 3).** State unemployment rates were added from the BLS.

| Unemployment measure | Trained on | Change effect | Level effect | Predicts for 2007 to 2009 (actual 3.11%) |
|---|---|---|---|---|
| National change (version 1) | 2005 to 2015 | 0.160 | n/a | 2.89% |
| National change (version 1) | without 2007 to 2009 | −0.058 (p = 0.70) | n/a | 1.84% |
| State change + state level (current) | 2005 to 2015 | 0.214 | 0.107 | 2.94% |
| State change + state level (current) | without 2007 to 2009 | 0.111 (p = 0.008) | 0.082 (p = 0.004) | 2.25% |

- State change alone was tested first and did **not** help (p = 0.48 without the crisis). State and national changes correlate 0.92.
- With the level added, the effect holds without the crisis and the model captures 72% of an unseen crisis in place of 59%.
- Residual: the effect is about half as large without the crisis, and 28% of crisis defaults are still missed.
- Side effect: the development model became lower on recent years (0.43% against 0.54% before, actual 0.55%), which led to change C.

**B. LGD at low LTV (finding 2).** One extra term lets loss fall faster below 80 LTV. LTV is not allowed below 20, where there are almost no past defaults.

| Current LTV at default, unseen years | Actual LGD | Version 1 | Current |
|---|---|---|---|
| 40 or below | 5.1% | 10.7% | 4.6% |
| 40 to 60 | 7.7% | 13.1% | 9.1% |
| 60 to 80 | 14.8% | 17.6% | 17.7% |
| All | 16.7% | 19.2% | 18.6% |

**C. Recent years (finding 5).** The final PD models are re-estimated on all cohorts except COVID. The development models are kept for every out-of-time test and for the back-tests.

**Effect on the headline.** Baseline 0.15% to 0.05%, stressed 0.57% to 0.32%. Almost all of the fall comes from B: average LGD on the book's defaults went from 5.4% to 1.9%. Expected three-year defaults in the baseline are 1.5% in both versions.

## 8. Recommended next steps

1. **Obtain more low-LTV loss evidence**, for example the full Freddie Mac dataset in place of the 50,000-a-year sample, and until then report the LGD-floor case alongside the headline.
2. **Test the final PD model on new data** as 2026 outcomes arrive.
3. **Add a lag** between the economy and losses to address the 2010 back-test.
4. **Monitor** the population stability index and predicted-against-actual default rate each year, and re-estimate when either drifts.
5. **Independent review.**

## 9. Tests run

All code is in `src/ecl/validation.py`; results are in `outputs/val_*.csv`. Eleven automated tests on hand-built loans cover the default rule, the cure rule, the modelling datasets and the projection arithmetic.
