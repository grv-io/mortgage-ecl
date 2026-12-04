# Mortgage Expected Credit Loss and Stress-Testing Engine

**Project deep dive** · last updated 4 December 2026 · covers all six stages (built) and the validation fixes

> **How to read this.** Every number in this document was produced by the code in the repo on the real data. Sections marked *Planned* describe work that is not built yet and contain no results. When a stage is finished, its section is filled in and the change log at the end is updated.

---

## 1. The project in 60 seconds

A bank that lends money for houses needs to know how much of that money it will not get back. This project answers that question for 750,000 real US mortgages.

It estimates three things for each loan and multiplies them:

- **PD**, probability of default: how likely the borrower is to stop paying.
- **LGD**, loss given default: if they stop, what share of the balance the bank loses after selling the house.
- **EAD**, exposure at default: how much is still owed at that point.

**Expected loss = PD × LGD × EAD.**

Then it asks: what if the economy gets much worse? It reruns the numbers under the US Federal Reserve's 2026 "Severely Adverse" scenario, in which unemployment reaches 10% and house prices fall about 30%. This is what large US banks do every year in the Fed's stress test.

**Say it in an interview like this:** "I built an expected credit loss model on 750,000 Freddie Mac mortgages. I defined default, built a 12-month default probability model that responds to unemployment and house prices, validated it on years it had never seen, built a loss model from 14,000 real foreclosure outcomes, and projected lifetime losses under the Federal Reserve's 2026 stress scenarios. Then I validated it, found three serious weaknesses, and fixed two of them. Expected loss on the current book goes from 0.05% of balance in the baseline to 0.32% in the severely adverse case, about six times."

---

## 2. Blueprint

<div class="flow">
<div class="box"><b>1. Raw data</b><br>Freddie Mac loan files (30 text files, 5.3 GB)<br>Fed scenarios, FHFA house prices, BLS state unemployment</div>
<div class="arrow">→</div>
<div class="box"><b>2. Clean and store</b><br>SQL in DuckDB<br>750,000 loans, 48.8M monthly records</div>
<div class="arrow">→</div>
<div class="box"><b>3. Define default and cure</b><br>90+ days late, repossessed, or sold at a loss; healthy again after 12 clean months</div>
</div>
<div class="flow">
<div class="box done"><b>4. PD model</b><br>Logistic regression<br>loan features + economy<br><i>built</i></div>
<div class="arrow">+</div>
<div class="box done"><b>5. LGD model</b><br>chance of liquidation × share lost<br><i>built</i></div>
<div class="arrow">+</div>
<div class="box done"><b>6. EAD</b><br>99.2% of current balance<br><i>built</i></div>
</div>
<div class="flow">
<div class="box done"><b>7. Expected loss</b><br>PD × LGD × EAD, year by year to maturity<br><i>built</i></div>
<div class="arrow">→</div>
<div class="box done"><b>8. Stress test</b><br>Baseline vs Severely Adverse<br><i>built</i></div>
<div class="arrow">→</div>
<div class="box done"><b>9. Validation memo</b><br>challenger, hold-out, sensitivity<br><i>built</i>; dashboard <i>built</i></div>
</div>

| Stage | What it produces | State |
|---|---|---|
| 1 | Clean tables, default flags, vintage curves, data-quality report | **Built, run on real data** |
| 2 | 12-month PD model, validated out-of-time | **Built, run on real data** |
| 3 | Two-part LGD model and EAD rule | **Built, run on real data** |
| 4 | Lifetime expected loss under two Fed scenarios, with back-tests | **Built, run on real data** |
| 5 | Validation memo, challenger model, sensitivity tests | **Built, run on real data** |
| 6 | Interactive dashboard | **Built** |

### Folder map

| Path | What is in it |
|---|---|
| `sql/01_clean.sql` | Turns raw text into typed tables |
| `sql/02_default.sql` | The default definition and loan outcomes |
| `sql/02b_cure_episodes.sql` | The cure rule: default episodes and who is back in the healthy book |
| `sql/03_vintage_curves.sql` | Cumulative default rate by origination year |
| `sql/04_pd_panel.sql` | The modelling dataset for PD |
| `src/ecl/schema.py` | Column names of the Freddie Mac files |
| `src/ecl/ingest.py` | Runs the SQL and prints the data-quality report |
| `src/ecl/macro.py` | Loads the Fed scenarios, state house prices and state unemployment |
| `src/ecl/fetch_state_unemployment.py` | Downloads state unemployment rates from the BLS |
| `sql/05_lgd_sample.sql` | One row per default episode, plus the EAD check |
| `src/ecl/pd_model.py` | Fits and validates the PD model |
| `src/ecl/lgd_model.py` | Fits and validates the LGD model |
| `src/ecl/ecl_engine.py` | Projects expected loss year by year and back-tests the engine |
| `src/ecl/validation.py` | Challenger model, crisis hold-out, stability and sensitivity tests |
| `dashboard/app.py` | The interactive dashboard |
| `docs/Validation_Memo.pdf` | The validation memo (4 pages) |
| `tests/test_ingest.py` | 11 automated checks on hand-built loans |
| `outputs/` | Result tables (CSV) and the saved model |
| `data/` | Raw and processed data (loan data is never uploaded to GitHub) |

---

## 3. Words you must know

| Term | Plain meaning |
|---|---|
| **Default** | The borrower has seriously stopped paying. Here: 90 or more days late, or the house was repossessed or sold at a loss. |
| **Default episode** | One spell of default, from the month it starts until the loan cures or leaves. A loan can have more than one. |
| **PD** | Probability of default over a stated period (here, the next 12 months). |
| **LGD** | Loss given default. Loss ÷ balance at default. 30% means the bank loses 30 paise per rupee owed. |
| **EAD** | Exposure at default. The balance still owed when default happens. |
| **ECL** | Expected credit loss = PD × LGD × EAD. |
| **CECL** | The US accounting rule that makes banks set aside money for losses expected over the whole life of a loan. JPMorgan adopted it in 2020. |
| **IFRS 9** | The rule used in most other countries (Ind AS 109 in India). It uses 12-month losses for healthy loans and lifetime losses for loans whose risk has risen. |
| **Stress test** | Recomputing losses under a deliberately bad economy. |
| **CCAR / DFAST** | The Fed's yearly stress test of large US banks. |
| **Vintage** | The year a loan was made. "2007 vintage" = loans made in 2007. |
| **UPB** | Unpaid principal balance: what is still owed. |
| **LTV** | Loan-to-value: loan ÷ house value. 80 means the borrower put 20% down. Above 100 means the borrower owes more than the house is worth ("underwater"). |
| **DTI** | Debt-to-income: monthly debt payments ÷ monthly income. |
| **FICO / credit score** | US credit score, roughly 300 to 850. Higher is safer. |
| **REO** | Real estate owned: the lender has repossessed the house. |
| **Short sale** | The house is sold for less than the loan, with the lender's permission. |
| **Cohort** | A group of loans observed on the same date. Here, every loan alive in a given December. |
| **Out-of-time validation** | Testing a model on later years than it was trained on. |
| **AUC, Gini, KS** | Scores for how well a model separates defaulters from non-defaulters. Gini = 2 × AUC − 1. All run from 0 (useless) to 1 (perfect). |
| **Calibration** | Whether predicted probabilities match reality. If the model says 2%, about 2 in 100 should default. |
| **Prepayment** | The borrower pays the whole loan off early, usually by refinancing or selling the house. |
| **Back-test** | Run the model from a past date and compare its answer with what really happened. |
| **Liquidation** | The loan ends with the house (or the loan itself) being sold and the lender taking a loss. |
| **Cure** | A defaulted borrower catches up. Here: 12 months in a row paid on time. The loan then counts as healthy again. |
| **Severity** | The share of the balance lost, counted only on loans that were liquidated. |
| **Mortgage insurance (MI)** | Insurance the borrower pays for when the down payment is small. It pays the lender part of the loss. |
| **Judicial state** | A US state where a foreclosure must go through a court, which takes longer. |
| **Challenger model** | A different model built on the same data, to see what the main model is missing. |
| **SHAP** | A way to split a model's prediction into how much each input pushed it up or down. |
| **PSI** | Population stability index. Measures how far a group of loans has drifted from the group the model was trained on. Below 0.1 is stable, above 0.25 is a different population. |
| **SR 11-7** | The Fed's guidance on checking models before a bank relies on them. |

---

## 4. Data

| Source | What | Why it is used | Cost |
|---|---|---|---|
| **Freddie Mac Single-Family Loan-Level Dataset**, sample files 2005 to 2019 | 50,000 loans per origination year: details at origination plus a record for every month of the loan's life, including final loss figures | Real loans with real outcomes and real losses | Free, registration needed |
| **Federal Reserve 2026 supervisory scenarios** (final) | Quarterly paths for unemployment, house prices and 14 other variables: history from 1976, plus Baseline and Severely Adverse for 2026 Q1 to 2029 Q1 | The stress scenarios, and national history for the model | Free, public |
| **BLS state unemployment rates** | Monthly unemployment rate for 50 states, DC and Puerto Rico, 2004 to 2026 | So each loan sees the job market in its own state | Free, public |
| **FHFA house price index by state** | Quarterly index for 50 states and DC, 1975 to 2026 Q3 | To estimate what each house is worth today | Free, public |

**Who is Freddie Mac?** A US government-backed company that buys mortgages from banks. It publishes this data so investors and researchers can study loan performance.

**What loaded**

- 750,000 loans, 15 origination years, 48,845,504 monthly records, January 2005 to June 2026.
- 48,920 loans defaulted (6.5%).
- 15,237 loans went all the way to a final loss.

**Licence.** The loan data may not be redistributed. The repo ignores the data folder, so only code goes to GitHub. Anyone rerunning the project registers and downloads their own copy.

**Scenario headline numbers.** Severely Adverse: unemployment peaks at 10.0%, the house price index falls from 323 to 227. Baseline: unemployment peaks at 4.6%.

---

## 5. Tech stack and why each tool

| Tool | Used for | Why this one |
|---|---|---|
| **Python 3.13** | Everything that is not SQL | Standard in bank risk teams |
| **SQL on DuckDB** | Cleaning, default flags, vintage curves, building the PD dataset | 48.8M rows is too big for Excel and slow in pandas. DuckDB is a database that runs inside Python with no server, and reads the 5.3 GB of text in about 4 minutes |
| **pandas, NumPy** | Feature preparation and result tables | Standard |
| **statsmodels** | The logistic regression | Gives standard errors, p-values and clustered errors, which scikit-learn does not |
| **scikit-learn** | AUC and KS only | Reliable metric functions |
| **pytest** | 11 automated tests | Proves the default logic on loans whose right answer is known |
| **Git and GitHub** | Version control | Code only, never the data |
| **XGBoost** | Challenger model in Stage 5, with its built-in SHAP contributions | To check the simple model is not missing much |
| **Streamlit, Altair** | Dashboard in Stage 6 (Altair draws the charts) | Quick interactive pages in Python |

**Why SQL for the data work?** Risk reporting teams work in SQL daily, and the logic is easier for a reviewer to read than pandas code.

---

## 6. Stage 1: data foundation

### 6.1 Cleaning

- The files are plain text separated by `|` with no header row, so column names come from `schema.py`.
- Freddie Mac writes "not available" as 9999, 999 or 99. These become empty values, otherwise a missing credit score would be read as a score of 9999.
- The loader counts columns before loading and stops if the count is wrong. Checked on the real files: 31 columns at origination, 35 in the monthly file.

### 6.2 Default definition

A loan is in default from the **first month** any of these is true:

1. It is 90 or more days past due (three missed payments).
2. It is in REO (repossessed).
3. It left the pool through a third-party sale, short sale or charge-off, or REO sale.

*Why 90 days?* It is the standard regulatory backstop (Basel rules), so the result is comparable with how banks report.

### 6.3 Cure rule

**A defaulted loan returns to the healthy book after 12 months in a row paid on time.** If it later goes 90 days late again, that is a new default episode.

- 48,920 loans had 52,965 default episodes. 4,045 of them are second or later episodes; the most for one loan is 4.
- 22,560 episodes ended in a cure. The median time from default to cure was 21 months, which includes the 12 clean months.
- The vintage curves below still count each loan's **first** default only, so one loan is never counted twice there.

*Why have a cure rule?* The first version of this project never let a defaulted loan back. That removed 9,845 loans from today's book, most of them COVID payment-holiday cases now paying normally. A bank does not treat a loan as defaulted for ever, and regulators require a clean period before a loan is called healthy again.

*Why 12 months?* It is a common probation length, and it is long enough that a single catch-up payment does not count as recovery. It is a choice. A shorter period would return more loans.

*How is it built?* In SQL with window functions: mark bad months and clean months, count unbroken runs of clean months, and start a new episode at a bad month only if a 12-month clean run lies between it and the previous bad month.

### 6.4 Balance at default (EAD)

The balance in the month default is first seen. In the month a loan is removed the file shows a balance of zero, so the code falls back to the "balance at removal" field, then to the previous month's balance. All 48,920 defaults have a balance.

### 6.5 Data-quality checks

| Check | Result |
|---|---|
| Duplicate loans | 0 |
| Duplicate loan-months | 0 |
| Monthly records with no matching loan | 0 |
| Loans with no monthly records | 0 |
| Unreadable delinquency codes | 0 |
| Defaults with no balance | 0 |
| Missing credit score | 0.03% of loans |
| Missing debt-to-income | 11.8% of loans |
| Loss-resolved loans with no loss figure | 1,084 of 15,237 |

**Loss reconciliation.** For every one of the 14,153 loans where it can be tested, the reported loss equals

`balance at removal + unpaid interest + expenses − sale proceeds − recoveries`

to within $1. This proves the loss columns are read correctly. In the files, losses and expenses are positive and proceeds and recoveries are negative.

### 6.6 Finding: vintage curves

Share of loans that defaulted (for the first time) within five years of origination:

| Origination year | Defaulted within 5 years |
|---|---|
| 2005 | 6.8% |
| 2006 | 10.9% |
| 2007 | 13.8% |
| 2008 | 7.9% |
| 2009 to 2014 | 1.5% to 2.0% |
| 2015 | 2.7% |
| 2016 to 2019 | 4.3% to 5.4% |

A 2007 loan was about nine times as likely to default within five years as a 2012 loan. Loans made just before the 2008 crisis were made with loose standards at peak prices, then house prices fell and unemployment rose.

### 6.7 Finding: the COVID trap

The 2016 to 2019 vintages look risky, but:

| Vintage group | Loans that ever defaulted | First seen April 2020 to December 2021 | Ended in an actual loss |
|---|---|---|---|
| 2005 to 2008 | 25,670 | 2% | 50% |
| 2009 to 2015 | 12,433 | 38% | 18% |
| 2016 to 2019 | 10,817 | 75% | 2% |

During COVID, US borrowers were allowed to pause payments (forbearance). They show up as 90 days late, but almost none lost their homes. These are "defaults" by the rule and not by the economics. The PD model handles this explicitly (Section 7.4), and the same thing appears after the 2017 hurricanes (Section 8.4).

---

## 7. Stage 2: the PD model

### 7.1 Design

**Question the model answers:** for a loan that is alive and in the healthy book on 31 December, what is the chance it defaults in the next 12 months?

- **Healthy book** means the loan has never defaulted, or it defaulted and has since cured (Section 6.3).
- **Cohort approach.** Take a snapshot every December from 2005 to 2024. A loan appears once per year while it is alive and healthy.
- **Size.** 3,790,688 loan-year rows, of which 70,851 are cured loans. 1,230 rows were dropped for a missing credit score or LTV.
- **Target.** 1 if a new default episode starts in the following 12 months.
- **Loans that pay off early** during the 12 months count as "did not default".

### 7.2 Inputs

Everything about the loan is as known **on the snapshot date**, never later.

| Input | Meaning | Effect on the odds of default |
|---|---|---|
| Credit score (per 100 points) | Score at origination | × 0.45 (higher score, much safer) |
| Current LTV (per 10 points) | Balance ÷ today's estimated house value | × 1.35 |
| Underwater flag | Current LTV above 100 | × 0.99 (not significant) |
| DTI (per 10 points) | Debt-to-income at origination | × 1.22 |
| DTI missing flag | DTI not reported | × 1.02 (not significant) |
| Loan age (log of months) | How old the loan is | × 1.36 |
| 30 days late now | One missed payment at snapshot | × 17.2 |
| 60 days late now | Two missed payments at snapshot | × 133 |
| **Defaulted before** | Cured after an earlier default | × 1.70 |
| Modified | Loan terms were changed earlier | × 1.05 (not significant) |
| Investor property | Not the borrower's home | × 1.12 |
| Cash-out refinance | Borrower took equity out | × 1.34 |
| Single borrower | One name on the loan | × 1.60 |
| **Unemployment level** (per 1 point) | Unemployment rate in the loan's state at the snapshot | × 1.11 |
| **Unemployment change** (per 1 point over the 12 months) | In the loan's state | × 1.24 |
| **House price growth** (per 1% over the 12 months) | In the loan's state | × 0.95 |

Every effect has the direction common sense expects.

**Current LTV** is not in the data for most years, so it is calculated: house value at origination (loan ÷ original LTV) is grown by the state house price index up to the snapshot date. For 0.27% of rows with no state index, the national index is used.

**Missing DTI** is filled with the training median (34) and a separate flag marks that it was missing.

**Unemployment enters twice, both for the loan's own state.** The *level* at the snapshot says how weak the job market already is. The *change* over the next 12 months says whether it is getting worse. The first version of the model used only the national change. Section 10.2 explains why that was replaced. For 0.04% of rows with no state figure, the national rate is used.

**The unemployment change and house price growth describe the outcome year**, which is deliberate. The model gives a PD *for a given economy*. In a stress test, the Fed scenario supplies those numbers.

### 7.3 Method

- **Logistic regression** (statsmodels). It outputs a probability, every coefficient can be read and challenged, and regulators accept it. It is the industry default for PD.
- **Train:** cohorts 2005 to 2015 (1,857,162 rows, 29,275 defaults). This includes the whole 2008 crisis, which is needed for the model to learn how the economy drives defaults. This is the **development model**: the one that is tested on unseen years.
- **Test (out-of-time):** cohorts 2016 to 2018 and 2021 to 2024 (1,396,035 rows, 7,650 defaults). The model never saw these years.
- **Held aside:** cohorts 2019 and 2020 (the COVID years).
- **Final model:** after testing, the same model is re-estimated on every year except COVID, so it has seen recent behaviour. This version is used for today's book (Section 9). Fit on the test years first, then refit on everything: that is standard practice.
- **Clustered standard errors by year.** All loans in one year share one economy, so they are not independent observations. Without clustering, the macro effects would look far more certain than 11 years of data allow.

### 7.4 Results

**Separating power**

| Sample | Loans | Defaults | AUC | Gini | KS |
|---|---|---|---|---|---|
| Train 2005 to 2015 | 1,857,162 | 29,275 | 0.898 | 0.797 | 0.62 |
| **Test, out-of-time** | 1,396,035 | 7,650 | **0.850** | **0.699** | **0.53** |
| Test, only loans paying on time | 1,381,913 | 4,527 | 0.754 | 0.508 | n/a |
| COVID 2019 to 2020 | 536,261 | 14,081 | 0.808 | 0.615 | 0.46 |

**Read this honestly.** Much of the 0.850 comes from knowing a loan is already 30 or 60 days late. In the test years, loans 60 days late defaulted 57% of the time, loans 30 days late 15%, and loans paying on time 0.33%. For on-time loans alone, which are 99% of the book and 59% of the defaults, AUC is 0.75. Quote both numbers.

**Calibration (do predicted rates match actual?)**

- **Development model on the test years: predicted 0.43%, actual 0.55%.** It is about 20% too low. Trained on 2005 to 2015, it has not seen how loans behave after 2020.
- **Final model (re-estimated on all years except COVID): 0.51% against 0.55%** on the same years. This is no longer an unseen-data test, because those years are now in the fit.
- By risk decile on the test sample, predicted and actual rise together in every decile. Riskiest 10%: predicted 2.40%, actual 3.35%.
- Cured loans in the test years defaulted 3.4% of the time against 0.46% for loans that never defaulted. The development model predicted 2.2% for them and the final model 2.9%.

**Does the economy matter?** Predicted vs actual default rate by year (development model):

| Cohort (outcome year) | Actual | Model | Model without macro inputs |
|---|---|---|---|
| 2005 (2006) | 0.44% | 0.43% | 1.01% |
| 2007 (2008) | 1.88% | 2.13% | 1.53% |
| 2008 (2009) | 4.01% | 3.72% | 2.19% |
| 2009 (2010) | 3.16% | 2.80% | 2.53% |
| 2012 (2013) | 1.18% | 1.22% | 1.62% |
| 2015 (2016) | 0.55% | 0.63% | 0.91% |
| 2017 (2018), test | 0.50% | 0.53% | 0.85% |
| 2021 (2022), test | 0.56% | 0.24% | 0.49% |
| 2024 (2025), test | 0.56% | 0.37% | 0.42% |

Without the macro inputs the model predicts 2.2% for the worst year against an actual 4.0%. With them it predicts 3.7%. That gap is the reason the macro inputs are in the model.

**Where it misses**

- Inside the training years it is now within about 15% every year. The unemployment *level* fixed the old problem of being early in 2008 and late in 2010: defaults stay high while unemployment is high, even after it stops rising.
- It under-predicts 2022 by more than half. House prices rose 10.5% that year, far above anything in training, and the model extrapolated that into very low risk.
- It under-predicts 2023 to 2025 by about a third. This is why the final model is re-estimated with those years included.

**COVID sensitivity**

| Coefficient | Trained 2005 to 2015 | All years except COVID (final) | All years including COVID |
|---|---|---|---|
| Unemployment change | 0.214 | 0.228 | 0.445 |
| Unemployment level | 0.107 | 0.108 | 0.122 |
| House price growth | −0.047 | −0.038 | +0.026 |
| Defaulted before | 0.53 | 0.85 | 0.63 |

Leaving the COVID years in doubles the unemployment-change effect and flips the house price effect to the wrong sign, because in 2020 unemployment spiked while house prices rose and payment holidays created paper defaults. On the 2019 cohort the model predicted 0.8% against a recorded 3.9%. That gap is the payment holidays, which no economic variable explains. The macro coefficients barely move between the first two columns, which is reassuring. The "defaulted before" effect is the exception: it is larger when later years are added.

### 7.5 Limitations (say these before the interviewer does)

1. **The crisis is in the training data.** The hold-out test in Section 10.2 shows the model still under-predicts a crisis it has not seen, by about a quarter.
2. **One snapshot a year.** A loan that goes bad and recovers between Decembers is missed.
3. **State unemployment in training, national in the scenario.** The Fed publishes only a national path, so in the projection every state gets the same change on top of its own starting level.
4. **Credit score is from origination** and may be many years old.
5. **House values are estimated** from a state-wide index, not the actual house.
6. **Early payoff is treated as non-default.** A fuller model would treat prepayment as a competing outcome.
7. **Extrapolation.** House price growth above about 6% a year is outside the training range.
8. **Weak inputs.** The underwater flag, the DTI-missing flag and the modified flag are not significant. They are candidates to drop.
9. **Cured loans are under-predicted** (2.9% against 3.4% even in the final model), and their coefficient is not stable across samples.
10. **The development model is about 20% low on recent years.** The final model corrects the level by including those years, but that correction has not been tested on unseen data.

---

## 8. Stage 3: LGD and EAD

### 8.1 What happens after a default

Default is not the same as loss. Of the 19,836 default episodes that started in 2005 to 2011:

| How the episode ended | Share | Loss |
|---|---|---|
| Liquidated (house or loan sold at a loss) | 53.0% | Reported loss |
| Cured (12 clean months) | 34.7% | Zero |
| Paid off before completing a cure | 6.6% | Zero |
| Bought back by the original seller | 4.6% | Left out of the model |
| Sold as a re-performing loan before completing a cure | 1.0% | Not reported, treated as zero |
| Still in default in 2026 | 0.1% | Treated as zero |

So the model has **two parts**, multiplied together:

**LGD = chance the episode ends in liquidation × share of the balance lost if it does**

*Why two parts?* Realised LGD has a big spike at exactly zero (the cures) and a spread of losses for the rest. One regression cannot fit both shapes. Splitting also keeps PD and LGD consistent: PD counts every default episode including those that cure, so LGD must count those cures as zero loss.

### 8.2 Sample

- **One row per default episode**, described as of the month it started.
- **Development sample:** episodes that started in 2005 to 2017. They have had at least 8.5 years to work out. Later ones are unfinished, and 2020 to 2021 are payment holidays.
- 32,364 episodes, minus 1,057 bought back by the seller, minus 1,129 liquidated with no loss figure, minus 11 with missing inputs = **30,167**.
- **Train:** episodes starting 2005 to 2011 (17,916). **Test, out-of-time:** 2012 to 2017 (12,251).
- **Severity** = reported loss ÷ balance at default. It includes unpaid interest and foreclosure costs, so it can exceed 100%. It is limited to between 0 and 150%: 2.2% of liquidations showed a small gain and 0.7% were above 150%.
- "Liquidated" covers four exit codes: third-party sale, short sale, repossession sale, and whole-loan sale. The last one was added because the data showed Freddie Mac reports a loss for it.

### 8.3 Inputs (all as of the default date)

| Input | Effect on chance of liquidation | Effect on share lost |
|---|---|---|
| Current LTV (per 10 points) | odds × 1.21 | +2.7 points |
| **Extra effect below 80 LTV** (per 10 points below 80) | odds × 0.81 | −4.9 points |
| House price growth over the next 2 years (per 1%) | odds × 0.98 | −0.6 points |
| Has mortgage insurance | no clear effect | **−23 points** |
| Loan size (per 1 unit of log balance, about 2.7× bigger) | odds × 0.65 | −20 points |
| Judicial state | odds × 0.90 | **+12 points** |
| Investor property | odds × 2.36 | +14 points |
| Condo | odds × 1.67 | −1 point |
| Credit score (per 100 points) | odds × 1.40 | −5 points |

How to explain each:

- **LTV.** The less equity in the house, the less reason the borrower has to save it and the less the sale covers.
- **The extra effect below 80** was added after validation (Section 10.4). A borrower with real equity can sell the house and repay in full, so loss falls faster at low LTV than a straight line allows. LTV is not allowed to go below 20 in this model, because 99.5% of past defaults were above that.
- **House prices after default** matter because the house is sold one to two years later. This is the input a stress scenario moves.
- **Mortgage insurance** pays the lender part of the loss, so severity is 23 points lower.
- **Loan size.** Legal and maintenance costs are roughly fixed, so they are a bigger share of a small loan.
- **Judicial states** are slower. In the data, liquidation took a median 24 months there against 14 elsewhere, and average severity was 59% against 46%.
- **Investors** walk away more readily than people living in the home.
- **Credit score has a surprising sign** for liquidation: among loans that have already defaulted, higher-score borrowers were *more* likely to end in liquidation. The data shows this; the project does not prove why. Say so if asked.

### 8.4 Results

| | Train (episodes 2005 to 2011) | Test (episodes 2012 to 2017) |
|---|---|---|
| Episodes | 17,916 | 12,251 |
| Liquidated: actual | 53.1% | 38.7% |
| Liquidated: predicted | 53.1% | 40.4% |
| Liquidation model AUC | 0.668 | 0.723 |
| Severity: actual | 55.4% | 43.3% |
| Severity: predicted | 55.4% | 47.1% |
| Severity R² | 0.28 | 0.30 |
| Severity average error | 20 points | 21 points |
| **LGD: actual** | **29.4%** | **16.7%** |
| **LGD: predicted** | 29.4% | **18.6%** |
| LGD weighted by balance: actual / predicted | 26.9% / 26.7% | 13.7% / 16.0% |

**Read this honestly.**

- On the unseen years the model predicts an LGD of 18.6% against an actual 16.7%. It is too high by about 2 points, which is the cautious direction for a bank.
- The model correctly follows the fall from 29% in the crisis to 17% afterwards, driven by rising house prices and lower LTVs. A flat average from the crisis years would have predicted 29%.
- Loan by loan it is rough: R² is about 0.3 and the average error on severity is 21 points. That is normal for LGD. It is reliable for a portfolio average and not for a single loan.

**By current LTV at default, on the unseen years (episodes 2012 to 2017):**

| Current LTV | Episodes | Liquidated: actual | LGD: actual | LGD: first version | LGD: current model |
|---|---|---|---|---|---|
| 40 or below | 601 | 14.1% | 5.1% | 10.7% | 4.6% |
| 40 to 60 | 1,923 | 18.4% | 7.7% | 13.1% | 9.1% |
| 60 to 80 | 4,205 | 32.1% | 14.8% | 17.6% | 17.7% |
| 80 to 100 | 3,659 | 48.3% | 20.9% | 20.9% | 22.8% |
| 100 to 120 | 1,266 | 60.8% | 24.1% | 24.9% | 24.5% |
| Above 120 | 597 | 68.7% | 30.0% | 36.2% | 32.1% |

LGD rises steadily with LTV, as it should. The first version predicted about twice the actual loss for loans at 40 LTV or below. That matters because 85% of today's book is in that band. The extra low-LTV term fixes it: 4.6% against an actual 5.1%.

**Where it misses: 2017.** Predicted liquidation 31%, actual 18%. In November and December 2017 there were 841 defaults against a usual 120 or so a month, and 593 of them were in Texas, Florida and Puerto Rico. That is three months after hurricanes Harvey, Irma and Maria. Only 7.5% of 2017 defaults in the hurricane states ended in liquidation, against 25% elsewhere. This fits disaster payment relief: loans that are 90 days late by the rule and then recover. It is the same pattern as COVID, on a smaller scale.

### 8.5 EAD

For a mortgage the balance can only go down, so exposure at default is close to the current balance.

Measured on the 51,028 defaults in the PD dataset: **balance at default ÷ balance at the snapshot = 0.992**. The balance was higher at default in only 0.5% of cases.

**Rule: EAD over a 12-month horizon = 99.2% of the current balance.** For longer horizons the scheduled repayment of the loan is used (Stage 4).

### 8.6 Limitations

1. **Cures are treated as zero loss.** Many cures come from changing the loan's terms, which costs the lender something. LGD is understated by that amount.
2. **Seller buy-backs are left out** (4.6% of crisis-era episodes). A bank holding its own loans has no such exit.
3. **1,129 liquidated loans have no loss figure** and are dropped.
4. **Trained on the crisis, tested on the recovery.** There is no test on an unseen downturn.
5. **Loss is not discounted.** Cash recovered two years later is worth less than cash today. Accounting LGD would discount it.
6. **Disaster and policy relief** (hurricanes, COVID) create defaults that rarely become losses. The model does not know about them.
7. **The list of judicial states** is the commonly cited one and was not checked against each state's law.
8. **The credit score effect on liquidation** is observed, not explained.

---

## 9. Stage 4: lifetime expected loss and the stress test

### 9.1 The book

Every loan that was on the books and in the healthy book in **December 2025**: never defaulted, or cured, and less than 90 days late.

| | |
|---|---|
| Loans | 106,337 |
| Balance | $13.33 billion |
| of which cured after an earlier default | 7,929 loans, $1.41 billion |
| Average credit score | 747 |
| Average current LTV | 25% |
| Average interest rate | 4.18% |
| Average age | 10.5 years |

Left out: 1,915 loans ($325 million) that are in default today and have not cured.

This is a very safe book. These are loans made in 2005 to 2019 that are still alive. Their balances have been paid down for a decade while house prices roughly doubled, so borrowers have about 75% equity on average.

### 9.2 How the engine works

For each loan, one year at a time, until the loan matures:

1. **PD for the year** from the Stage 2 model, using the loan's current LTV, the unemployment rate in its state, and the scenario's unemployment change and house price growth. The state rate starts at its December 2025 value and then moves by the national change in the scenario.
2. **EAD** = 99.2% of the balance at the start of the year.
3. **LGD** from the Stage 3 model, using LTV at default and the scenario's house prices over the following two years.
4. **Expected loss for the year = chance the loan is still alive × PD × LGD × EAD.**
5. **Roll forward:** reduce the chance of being alive by default and by prepayment, pay the balance down on schedule, move the house value with the scenario.

Lifetime expected loss is the sum over all years. Nothing is simulated with random numbers. It is a probability-weighted calculation.

**Three supporting pieces**

- **A second PD model for years 2 onwards.** The Stage 2 model knows whether a loan is 30 or 60 days late today. Nobody knows that for 2028, so later years use the same model refitted without those two inputs. Out-of-time AUC 0.778, predicted 0.45% against actual 0.55% (development version; the final version is re-estimated on all years except COVID, like the main model).
- **Prepayment** is measured from history: the share of healthy loans paid off within a year, by how far the loan's rate is above the market rate.

| Loan rate minus market rate | Paid off within a year |
|---|---|
| Below the market rate | about 9% |
| 0 to 1 point above | 15.6% |
| 1 to 2 points above | 23.7% |
| More than 2 points above | 22.4% |

When a loan's rate is above the market, the borrower can refinance cheaper, so more of them leave.

- **After 2028 the scenario ends.** Later years use long-run averages: unemployment at 6.0% nationally and not changing, and house prices growing 5.5% a year (both are 1977 to 2025 averages). CECL calls this reverting to historical experience after the forecast period.

### 9.3 The two scenarios

| Year | Baseline: unemployment change | Baseline: house prices | Severely Adverse: unemployment change | Severely Adverse: house prices |
|---|---|---|---|---|
| 2026 | 0.0 | +1.0% | **+4.5 points** | **−18.7%** |
| 2027 | −0.2 | +0.3% | +0.8 | −13.6% |
| 2028 | 0.0 | +0.5% | −1.4 | +6.5% |
| 2029 onwards | 0.0 | +5.5% | 0.0 | +5.5% |

Both scenarios are published by the Federal Reserve. The house price path is national and is applied to every state.

### 9.4 Results

| | Baseline | Severely Adverse |
|---|---|---|
| **Lifetime expected loss** | **$7.2 million (0.05% of balance)** | **$42.0 million (0.32%)** |
| Loss in the first 12 months | 0.015% | 0.17% |
| Loss in the three scenario years | 0.03% | 0.28% |
| Loans expected to default in three years | 1.5% | 5.2% |
| Average LGD on those defaults | 1.9% | 4.8% |
| Worst year | 2026 | 2026 |

**Lifetime loss is 5.9 times higher under stress. First-year loss is about 11 times higher.**

Both drivers move: about three and a half times as many loans default, and each default loses about two and a half times as much because the house is worth less.

**Why these numbers are lower than the first version.** Before the validation fixes the result was 0.15% and 0.57%. Almost all of the fall comes from the LGD fix. The first LGD model predicted about twice the actual loss for low-LTV loans, and nearly the whole book is low-LTV. Average LGD on the book's defaults fell from 5.4% to 1.9%. The number of expected defaults barely changed (1.5% in three years in both versions).

**Year by year**

| Year | Baseline: loss | Baseline: PD | Baseline: LGD | Severely Adverse: loss | Severely Adverse: PD | Severely Adverse: LGD |
|---|---|---|---|---|---|---|
| 2026 | $2.0m | 0.54% | 2.4% | $22.3m | 2.50% | 6.0% |
| 2027 | $1.4m | 0.56% | 1.8% | $11.7m | 2.30% | 3.9% |
| 2028 | $0.9m | 0.57% | 1.3% | $3.0m | 0.84% | 3.2% |
| 2029 | $0.6m | 0.56% | 1.1% | $1.6m | 0.69% | 2.5% |

53% of the stressed lifetime loss lands in 2026, because the Fed scenario puts the shock at the start. Defaults stay high in 2027 (2.3%) even though unemployment rises much less that year: the unemployment *level* is still high.

**By group**

| Group | Loans | Baseline | Severely Adverse |
|---|---|---|---|
| Never defaulted | 98,408 | 0.04% | 0.24% |
| Cured after an earlier default | 7,929 | 0.15% | 0.95% |
| Paying on time | 105,098 | 0.05% | 0.28% |
| 30 days late | 1,035 | 0.33% | 2.55% |
| 60 days late | 204 | 1.29% | 5.12% |
| Current LTV 40 or below | 90,223 | 0.05% | 0.21% |
| Current LTV 40 to 60 | 15,778 | 0.07% | 0.60% |
| Current LTV above 60 | 336 | 0.8% | 4.4% |
| Made in 2005 to 2008 | 4,583 | 0.13% | 0.60% |
| Made in 2009 to 2015 | 51,404 | 0.05% | 0.23% |
| Made in 2016 to 2019 | 50,350 | 0.05% | 0.36% |

Risk is concentrated in the few loans already late, with little equity, or with a default in their past. Cured loans carry about four times the loss rate of loans that never defaulted.

### 9.5 Does the engine work? Back-test

The whole engine was started from four past Decembers, given what the economy actually did, and run for three years. Then its answer was compared with what happened.

| Start | Loans | Defaulted in 3 years: actual | Model | Loss in 3 years: actual | Model |
|---|---|---|---|---|---|
| Dec 2007 | 126,433 | 8.9% | 8.7% | 2.62% | 2.28% |
| Dec 2010 | 181,319 | 4.7% | 3.6% | 0.98% | 0.52% |
| Dec 2013 | 205,850 | 1.9% | 2.0% | 0.21% | 0.30% |
| Dec 2016 | 265,361 | 1.5% | 1.3% | 0.06% | 0.10% |

The back-tests use the development models (trained on 2005 to 2015), so the 2016 start is a true unseen-data test.

**Read this honestly.**

- **Into the crisis (2007):** close. Defaults 8.7% against 8.9%, loss 2.28% against 2.62%. This is the case that matters most for a stress test.
- **Late in the crisis (2010):** loss is still under-predicted by about half. Defaults are closer than before (3.6% against 4.7%; the first version said 3.2%), so most of the remaining gap is LGD.
- **Calm years (2013, 2016):** loss is over-predicted by about half to three-quarters, on small amounts (0.10% against 0.06%). The first version was about twice too high.
- The 2007 start is inside the training years, so it is not a clean out-of-time test. The 2016 start is.
- Three-year prepayment was within about 8 points in every case (for example 43.0% against 40.7% from 2007).

### 9.6 Limitations

1. **The stress goes beyond the training data.** Unemployment rises 4.5 points in one year in the scenario. The most the model has seen is 3.0.
2. **The book is safer than anything the models were trained on.** Average LTV is 25%. Only 5% of training rows were below 28%. Only 828 past defaults had an LTV of 40 or below, so the LGD for most of the book rests on thin evidence.
3. **The back-test shows real errors**: about half the loss from 2010, and about 50% to 75% too much in calm years.
4. **Cured loans rest on thin evidence.** About 5,650 of the 7,930 cured loans in today's book cured from a COVID payment holiday. The model learned how risky cured loans are from crisis-era cures, which may be a different kind of borrower. It also under-predicted cured loans in the test years.
5. **Inside the projection a default is final.** A loan that defaults in 2027, cures, and defaults again in 2030 is counted once. Cures are reflected only through LGD.
6. **The 12-month cure period is a choice.** A different length changes the size of the book.
7. **National scenario for every state.** House prices and the unemployment change are national paths applied everywhere. In a real downturn some states fall much further.
8. **Prepayment is a simple lookup table** that ignores how stress itself changes refinancing.
9. **Losses are not discounted.**
10. **After 2028, house prices are assumed to grow 5.5% a year for ever.** A lower figure would raise the later-year losses.
11. **Remaining term is original term minus age**, which is wrong for loans whose term was extended.
12. **Annual steps**, so the timing inside a year is approximate.

---

## 10. Stage 5: validation, and what was fixed

A model is not finished when it runs. Someone has to try to break it. The full write-up is `docs/Validation_Memo.pdf`. This section is what you need to be able to say.

**The story in four lines**

1. The first version gave 0.15% baseline loss and 0.57% stressed loss.
2. Validation found three serious weaknesses.
3. Two were fixed (unemployment evidence, LGD at low LTV) and the PD model was re-estimated to include recent years. One cannot be fixed with this data (the book is unlike the training data).
4. The current result is **0.05% baseline, 0.32% stressed**. Supported range: about 0.04% to 0.20% baseline, about 0.27% to 0.57% stressed.

### 10.1 Challenger model

An XGBoost model (boosted decision trees) was trained on the same data and the same inputs.

| | Logistic (my model) | XGBoost (challenger) |
|---|---|---|
| AUC on unseen years | 0.850 | 0.866 |
| AUC, loans paying on time | 0.754 | 0.781 |
| Predicted default rate on unseen years (actual 0.55%) | 0.43% | 0.51% |
| Average error in yearly default rate, unseen years | 0.16 points | 0.06 points |
| Year-1 PD of today's book, baseline | 0.40% | 0.72% |
| Year-1 PD if unemployment rises 3.0 points | 1.57% | 0.98% |
| Year-1 PD if unemployment rises 4.5 points (Fed stress) | 2.08% | 1.04% |

Both models here are the versions trained on 2005 to 2015, so the comparison is fair.

- **The challenger is better in normal times**, by about 1.5 AUC points, and it tracks recent years much more closely.
- **Both agree on what matters.** Their rankings of the inputs correlate 0.93. Both put current LTV, credit score and loan age in the top three.
- **The challenger cannot do a stress test.** Going from a 3.0-point to a 4.5-point rise in unemployment moves its PD from 0.98% to only 1.04%. A tree model cannot go past the largest values it has seen. The logistic model goes from 1.57% to 2.08%.

That last point is the answer to "why not XGBoost?". It is shown with numbers here, not just argued.

### 10.2 Crisis hold-out, and the unemployment fix

**Question:** would the model have predicted the crisis if it had never seen one?

The PD model was refitted with the 2007 to 2009 cohorts removed, then asked to predict them.

**First version (national unemployment change only).** Without the crisis in training, the unemployment effect disappeared (coefficient −0.06, p = 0.70) and the model predicted 1.84% default against an actual 3.11%. Everything it knew about unemployment came from three years.

**What I tried.** I downloaded unemployment rates for every state from the BLS, hoping 50 states would give more evidence than one national series.

- *State change alone did not work.* The effect still vanished without the crisis (p = 0.48). States move together: the state and national changes correlate 0.92.
- *State change plus state level worked.* Adding the unemployment rate at the snapshot gave an effect that survives without the crisis.

| Unemployment measure | Trained on | Change effect | Level effect | Predicts for the crisis (actual 3.11%) |
|---|---|---|---|---|
| National change (first version) | all of 2005 to 2015 | 0.160 | n/a | 2.89% |
| National change (first version) | without 2007 to 2009 | −0.058 (p = 0.70) | n/a | 1.84% |
| State change + level (current) | all of 2005 to 2015 | 0.214 | 0.107 | 2.94% |
| State change + level (current) | without 2007 to 2009 | 0.111 (p = 0.008) | 0.082 (p = 0.004) | 2.25% |

| Cohort | Actual | Current model, trained with the crisis | Current model, trained without it |
|---|---|---|---|
| 2007 | 1.88% | 2.13% | 1.58% |
| 2008 | 4.01% | 3.72% | 2.57% |
| 2009 | 3.16% | 2.80% | 2.43% |
| All three | 3.11% | 2.94% | 2.25% |

**What this means.** The unemployment effect is now supported by calm years too, and the model catches 72% of an unseen crisis in place of 59%. It is better, not solved: the effect is about half as large without the crisis, and 28% of the defaults are still missed.

**The cost.** The new development model is lower on recent years (0.43% predicted against 0.55% actual; the first version said 0.54%). That is why the final model is re-estimated with recent years included.

### 10.3 Has the book drifted from the training data?

| | Training | Unseen years | Book in December 2025 | PSI, training vs book |
|---|---|---|---|---|
| Average current LTV | 68 | 47 | 25 | 5.8 |
| Average loan age (months) | 29 | 65 | 125 | 7.2 |
| Average credit score | 742 | 748 | 747 | 0.01 |

A PSI above 0.25 means a different population. LTV and age are far beyond that. 24% of today's book has an LTV below the lowest 1% of the training data. Credit score is stable.

**This one cannot be fixed with this data.** There are simply few past examples of loans this old and this well covered by the house.

### 10.4 The LGD fix

The first LGD model predicted 10.7% for defaults at 40 LTV or below on unseen years, against an actual 5.1%. 85% of today's book is in that band.

**Fix:** one extra term that lets loss fall faster below 80 LTV. Result on unseen years: 4.6% against 5.1% for 40 or below, and 9.1% against 7.7% for 40 to 60 (was 13.1%). See the table in Section 8.4.

**What remains.** Only 828 past defaults had an LTV of 40 or below, and the model predicts an average LGD near 2% for today's book because house prices are still rising in the baseline. If LGD is never allowed below 5% (the average actually seen for that band), baseline loss is 0.20% in place of 0.05%. That is the top of the range.

### 10.5 Sensitivity

Lifetime expected loss as a share of balance when one assumption is changed:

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

**Baseline loss is most sensitive to how low LGD can go. Stressed loss is most sensitive to the house price path.**

### 10.6 Findings, ranked, and their status

| # | Finding | Severity | Status |
|---|---|---|---|
| 1 | Today's book is very different from the training data | High | Open, cannot be fixed with this data |
| 2 | LGD for low-LTV loans rests on few defaults | High | Bias fixed (was 2× too high). Thin data remains |
| 3 | The unemployment effect rested on three crisis years | Medium (was High) | Improved: now holds without the crisis, catches 72% of it |
| 4 | The stress scenario is outside the training range | Medium | Open |
| 5 | Recent years are under-predicted by the 2005 to 2015 model | Medium | Final model re-estimated on recent years. Not tested on unseen data |
| 6 | Back-test errors of about 50% outside the crisis start | Medium | Improved from about 2× |
| 7 | Cured loans are under-predicted | Low | Smaller in the final model (2.9% against 3.4%) |
| 8 | Prepayment and long-run assumptions are judgement calls | Low | Open |

**One honest caveat:** real validation is done by someone who did not build the model. This is a self-assessment that follows the same questions.

---

## 11. Stage 6: dashboard

A risk number is only useful if a manager can read it. The dashboard puts the whole project on one page.

**Run it:** `streamlit run dashboard/app.py`, then open the address it prints (usually `localhost:8501`).

![Dashboard](dashboard.png)

**Top of the page.** Five headline numbers: the book ($13.33 bn), lifetime loss in Baseline ($7.2 m) and Severely Adverse ($42.0 m), the stress multiple (5.9×), and defaults within three years. Under them is the range from validation, so nobody reads the headline as exact.

| Tab | What it shows | The question it answers |
|---|---|---|
| **Stress test** | Expected loss by year for both scenarios, and the Fed's unemployment and house price paths | How much do we lose, and when? |
| **Where the risk sits** | Loss by group (default history, payment status, LTV, loan year) and default curves by loan year | Which loans carry the risk? |
| **Does the model work?** | Back-test of the engine from four past dates, and actual against predicted default rate by year | Can I trust it? |
| **Validation** | Sensitivity chart, logistic against XGBoost under stress, crisis hold-out table | What could make the answer wrong? |

**Design choices worth knowing**

- **It reads only summary tables** from `outputs/`. No loan-level data is loaded or shown, so the page can be shared without breaking the Freddie Mac licence.
- **It does not re-run the models.** Each run of the engine takes minutes, so the dashboard shows saved results. The scenario switch changes which saved result is shown.
- **Every chart has a table view** under it, and a tooltip on hover.
- **The weaknesses are on the page.** The validation range sits directly under the headline numbers, and one whole tab is about what could be wrong.
- **Colours are checked** for colour-blind readers in both light and dark mode. Blue is always Baseline and orange is always Severely Adverse.

---

## 12. Interview questions and answers

**About the project**

**Q. Why this project?**
Expected loss under stress is what large banks compute every year for the Fed. I wanted to do the real thing on real loans and not a tutorial dataset.

**Q. Why mortgages and why Freddie Mac?**
It is one of the few free datasets with monthly performance and actual loss amounts, so LGD can be measured and not assumed. It also covers the 2008 crisis, which a stress model needs.

**Q. What was the hardest part?**
The definition of default. The COVID payment holidays made healthy recent loans look like defaults. I only saw it because 75% of the 2016 to 2019 defaults fell in a 21-month window and only 2% ended in a loss. It then forced a second fix: a cure rule, so those loans return to the healthy book.

**Q. What would you do with more time?**
Move to quarterly snapshots, model prepayment as a competing outcome, and get more low-LTV default data for LGD. I already did the first thing on my list, which was state unemployment.

**About the data**

**Q. How big is the data and how did you handle it?**
750,000 loans and 48.8 million monthly rows, 5.3 GB of text. I used SQL in DuckDB, which loads it in about four minutes on a laptop.

**Q. How do you know the data loaded correctly?**
Three ways. The loader rejects a file with the wrong column count. A data-quality report checks duplicates, orphans and missing values, all zero. And the reported loss reconciles to its components within $1 for all 14,153 testable loans.

**Q. How did you treat missing values?**
Sentinel codes like 9999 became empty. Rows with no credit score or LTV were dropped (1,230 of 3.8 million). Missing DTI (11.8% of loans) was filled with the median and flagged, so the model can learn whether "missing" itself carries information.

**Q. Why can't you share the data?**
The licence forbids redistribution. The repo has code only.

**About default**

**Q. How did you define default?**
The first month a loan is 90+ days past due, repossessed, or removed through a loss sale. 90 days is the regulatory standard.

**Q. What happens when a defaulted loan starts paying again?**
After 12 months in a row paid on time it returns to the healthy book. If it goes bad again, that is a new default episode. 22,560 of 52,965 episodes ended in a cure.

**Q. Why did you add a cure rule?**
My first version never let a defaulted loan back. That removed 9,845 loans from today's book, most of them COVID payment-holiday cases paying normally. Fixing it added 7,929 loans and $1.4 billion to the book.

**Q. Why 12 months?**
It is a common probation length and long enough that one catch-up payment does not count. It is a choice, and I list it as a limitation.

**Q. Are cured loans as safe as the others?**
No. In the test years they defaulted 3.4% of the time against 0.46% for loans that never defaulted. The model has a "defaulted before" input, and it still under-predicts them at 2.9%.

**Q. Some loans cure. Isn't a cured default over-counted?**
A cured episode counts as a default in PD and as zero loss in LGD. The product is right as long as both use the same definition, which they do.

**Q. How did you build the cure rule?**
In SQL with window functions on 48.8 million rows: flag bad and clean months, count unbroken runs of clean months, and start a new episode only when a 12-month clean run separates two bad months.

**About the model**

**Q. Why logistic regression and not XGBoost?**
I built XGBoost as a challenger. It ranks better by about 1.5 AUC points. But when the unemployment rise goes from 3.0 to 4.5 points, its PD moves only from 0.98% to 1.04%, because a tree cannot go past what it has seen. For a stress test the model has to extrapolate, and each coefficient has to be explainable to a validator.

**Q. What is a cohort approach?**
Take a snapshot of all healthy loans on a date and watch which default in the next 12 months. It matches how a bank would actually use the model.

**Q. Your Gini is 0.69. Is that leakage?**
No. It is a behavioural model, so it knows whether a loan is already 30 or 60 days late, and that is very predictive. For loans paying on time, Gini is 0.49. Every input is as of the snapshot date. The post-default fields are never used.

**Q. But the macro inputs are from the future.**
Yes, by design. The model gives PD for a stated economy. In a stress test the scenario supplies unemployment and house prices. For a plain forecast you would feed it a forecast economy.

**Q. Why out-of-time and not a random split?**
The model will be used on future loans in a future economy. A random split mixes years and overstates performance.

**Q. Why clustered standard errors?**
Loans in the same year share the same economy, so they are not independent. Treating 1.9 million rows as independent would make the macro effects look nearly certain when they rest on 11 years.

**Q. Interpret the unemployment coefficient.**
There are two. Change: 0.214, so if unemployment in the loan's state rises one point over the year, the odds of default are multiplied by e^0.214, about 1.24. Level: 0.107, so each point of unemployment already there multiplies the odds by about 1.11.

**Q. What is the difference between AUC and calibration?**
AUC is about ranking: are risky loans scored above safe ones? Calibration is about level: when the model says 2%, do 2% default? A model can rank perfectly and still be wrong on level. For provisions, level matters more.

**Q. What is KS?**
The largest gap between the cumulative share of defaulters and non-defaulters as you move down the score. Mine is 0.53 out-of-time.

**Q. Where does your model fail?**
It under-predicted 2022 by more than half because house prices rose faster than anything in training. The version trained on 2005 to 2015 is about 20% low on recent years. And it cannot see payment holidays.

**Q. Why did you exclude the COVID years?**
Including them flips the house price coefficient to the wrong sign and doubles the unemployment effect. The recorded defaults were policy-driven payment holidays, with only 2% ending in a loss.

**Q. Isn't dropping data cherry-picking?**
I report it both ways. The table with and without COVID is in the outputs, and the loan-level coefficients barely change. Only the macro ones break.

**About LGD and EAD**

**Q. How did you model LGD?**
In two parts. A logistic regression for the chance a defaulted loan ends in liquidation, and a linear regression for the share lost when it does. LGD is the product.

**Q. Why two parts and not one regression?**
Over 40% of default episodes end with zero loss because the borrower cures or pays off. That spike at zero plus a spread of real losses cannot be fitted by one regression.

**Q. How is loss measured?**
Freddie Mac reports it: balance plus unpaid interest plus costs, minus sale proceeds and insurance and other recoveries. I divide by the balance at default. I checked that identity holds to within $1 on every testable loan.

**Q. Can LGD be above 100%?**
Yes. Unpaid interest and foreclosure costs are added on top of the balance. I cap it at 150%, which affects 0.7% of liquidations.

**Q. How good is the LGD model?**
On unseen years it predicts 18.6% against an actual 16.7%, so it is about 2 points cautious. Loan by loan it is rough, with R² about 0.3, which is typical for LGD. It is meant for portfolio averages.

**Q. What drives LGD most?**
Current loan-to-value and what house prices do after default. Mortgage insurance cuts severity by 23 points. Judicial states add 12 points because foreclosure takes 24 months there against 14.

**Q. How does stress enter LGD?**
Through house prices. Falling prices raise current LTV at default and lower the sale price afterwards. Both are inputs, so the Fed scenario moves LGD as well as PD.

**Q. Why are PD and LGD modelled separately?**
They answer different questions with different drivers and different data: PD uses all loans, LGD uses only defaulted ones. They must share one default definition, which is why a cured episode counts as a default in PD and zero loss in LGD.

**Q. Your default sample: why stop at 2017?**
A foreclosure can take years. For loans that defaulted in 2008 and 2009, the slowest 10% took more than five years. Later defaults are not finished, so their losses are not known yet. Using them would understate LGD.

**Q. What went wrong in 2017?**
The model predicted 33% liquidation and the actual was 18%. Defaults jumped in Texas, Florida and Puerto Rico three months after the hurricanes, and only 7.5% of those ended in liquidation. It looks like disaster payment relief. My default rule cannot tell that from real distress.

**Q. How did you get EAD?**
I measured it. For loans that defaulted within a year, the balance at default was 99.2% of the balance at the start of the year. A mortgage has no undrawn limit, so there is nothing more to draw.

**About the expected loss and stress test**

**Q. Walk me through how you get lifetime expected loss.**
For each loan, each year: chance it is still alive, times PD, times LGD, times balance. Then I reduce the chance of being alive by default and prepayment, pay the balance down, move the house value with the scenario, and repeat until maturity. Lifetime loss is the sum.

**Q. What is your headline result?**
On a $13.3 billion book, lifetime expected loss is $7.2 million (0.05%) in the baseline and $42.0 million (0.32%) under the Fed's severely adverse scenario, about six times.

**Q. Why is the loss so small?**
The book is very seasoned. Average loan-to-value is 25% and average credit score is 747. Borrowers have about 75% equity, so few default and little is lost when they do.

**Q. Why is the stress multiple six times and not more?**
Same reason. With that much equity, even a 30% fall in house prices leaves most loans well covered. A book of new loans at 80% LTV would react far more.

**Q. Which matters more under stress, PD or LGD?**
Both move. Three-year defaults go from 1.5% to 5.2%, about three and a half times. Average LGD goes from 1.9% to 4.8%, about two and a half times.

**Q. Why do you need prepayment?**
A loan that has been paid off cannot default. Without prepayment, lifetime loss would be overstated. About 9% to 24% of loans leave each year depending on rates.

**Q. Why a second PD model for later years?**
The main model uses whether the loan is late today. That is not knowable for future years, so years 2 onwards use a version without it.

**Q. What happens after the scenario ends in 2028?**
I revert to long-run averages: unemployment at its 6.0% average and 5.5% house price growth. Under CECL a bank forecasts only as far as it reasonably can and then reverts to historical experience.

**Q. How do you know the engine is right?**
I back-tested it. Starting in December 2007 with the actual economy, it predicted a 2.28% three-year loss against an actual 2.62%. It is less accurate elsewhere: about half the actual loss from 2010, and 50% to 75% too high in calm years.

**Q. What is the biggest weakness?**
The stress result is an extrapolation on a book safer than the training data, and the back-test shows the loss can be off by a factor of two outside a crisis. Second, most cured loans in today's book cured from a COVID payment holiday, and the model learned their risk from crisis-era cures.

**Q. Is the stress result reliable?**
It is an extrapolation. The scenario raises unemployment 4.5 points in a year and the national rate has only risen 3.0 in the training data. I would present it as an estimate with that caveat, not as a precise number.

**Q. Is this a 12-month or a lifetime number?**
Both are reported. Twelve-month loss is 0.015% baseline and 0.17% stressed. Lifetime is 0.05% and 0.32%. CECL uses lifetime. IFRS 9 uses 12-month for healthy loans.

**About validation**

**Q. How did you validate the model?**
Four tests. A challenger model, a hold-out of the crisis years, a population stability check, and a sensitivity table on the final loss. I wrote them up as a memo in the structure of SR 11-7.

**Q. What did the challenger show?**
XGBoost reaches AUC 0.866 against 0.850 and tracks recent years better. Both models rank the inputs almost the same way, correlation 0.93. But XGBoost cannot extrapolate, so it fails as a stress model.

**Q. What is the most serious finding?**
When I removed 2007 to 2009 from training, the unemployment effect vanished and the model predicted 1.84% default for those years against an actual 3.11%. So everything it knew about unemployment came from three years.

**Q. How would you fix that?**
I downloaded state unemployment from the BLS. The state change alone did not help, because states move together. Adding the state's unemployment level did: the effect now holds without the crisis (p below 0.01) and the model catches 72% of the unseen crisis in place of 59%. It is better, not solved.

**Q. How confident are you in the 0.05%?**
I would give a range of about 0.04% to 0.20%. The top of the range is what you get if LGD is never allowed below 5%. Only 828 past defaults had an LTV of 40 or below, and that is where nearly the whole book sits.

**Q. What is PSI and what did it show?**
Population stability index. It compares the spread of a variable in two groups. For current LTV between the training data and today's book it is 5.8, where anything above 0.25 means a different population. The model is being used well outside where it was built.

**Q. Would you use this model to set a real reserve?**
Not yet. It is good for comparing scenarios and ranking segments. For a reserve I would want more low-LTV loss data, a test of the final model on new data, and someone independent to validate it.

**Q. Your headline number changed from 0.15% to 0.05%. Why should I trust either?**
The change is explained. Validation showed the LGD model predicted twice the actual loss for low-LTV loans, which is most of the book. Fixing that cut average LGD from 5.4% to 1.9%. Expected defaults barely moved. I report the range and the reason, and I kept the old results to compare.

**Q. You fitted the final model on the test years. Is that not cheating?**
No, as long as the two are kept apart. The model trained on 2005 to 2015 is the one I report test results for. After that, re-estimating on all the data is standard, because the newest years are the most relevant. I say clearly that the final version has no unseen-data test.

**Q. Tell me about something that did not work.**
State unemployment. I expected the state-level change to fix the weak unemployment evidence. It did not, because states move together. I only found the fix by also testing the level.

**Q. What is the difference between validation and testing?**
Testing checks the code does what I meant. Validation asks whether what I meant is right: the design, whether results match reality, and how it compares with an alternative.

**Q. What does SR 11-7 ask for?**
Three things: evaluation of conceptual soundness, ongoing monitoring, and outcomes analysis including back-testing, all by someone independent of the developer.

**About the dashboard**

**Q. Who is the dashboard for?**
A risk manager who will not read code. In one minute they should see the loss in both scenarios, where it sits, and how far to trust it.

**Q. Why Streamlit and not Tableau or Power BI?**
The whole project is Python, so the dashboard reads the same result files with no export step. In a bank I would expect the same tables to feed Tableau or Power BI.

**Q. Does the dashboard run the model live?**
No. The engine takes minutes on 106,000 loans, so the dashboard reads saved results. A live what-if would need the engine to be faster or run on a sample.

**Q. Why does the dashboard not show individual loans?**
The Freddie Mac licence does not allow redistributing loan-level data. Summary tables are enough for every view on the page.

**About risk concepts**

**Q. What is expected loss?**
PD × LGD × EAD. It is the average loss a bank should plan for, and it is covered by provisions.

**Q. Expected vs unexpected loss?**
Expected loss is the average. Unexpected loss is how much worse than average it can get, and it is covered by capital.

**Q. CECL vs IFRS 9?**
CECL (US) books lifetime expected loss on every loan from day one. IFRS 9 books 12 months of loss for healthy loans and lifetime loss only when risk has risen significantly.

**Q. How would EAD differ for a credit card?**
A mortgage balance only goes down on a schedule. A card holder can draw more before defaulting, so you estimate how much of the unused limit gets drawn (a credit conversion factor).

**Q. What is a stress test for?**
To check the bank has enough capital to keep lending through a severe recession.

**Q. What is model risk?**
The risk of loss from a model that is wrong or used wrongly. Banks manage it with independent validation: checking the logic, testing on new data, comparing with a challenger and listing limitations.

---

## 13. Numbers to remember

| | |
|---|---|
| Loans | 750,000 |
| Monthly records | 48.8 million |
| Origination years | 2005 to 2019 |
| Performance window | January 2005 to June 2026 |
| Defaults | 48,920 (6.5%) |
| Loans with a final loss | 15,237 |
| Worst vintage | 2007: 13.8% defaulted within 5 years |
| Default episodes | 52,965 on 48,920 loans; 22,560 cured |
| Cure rule | 12 months in a row paid on time |
| PD dataset | 3.79 million loan-years |
| Out-of-time AUC / Gini / KS | 0.850 / 0.699 / 0.53 |
| Out-of-time AUC, on-time loans only | 0.754 |
| Out-of-time predicted vs actual | 0.43% vs 0.55% (final model 0.51%) |
| Share of crisis-era default episodes that were liquidated | 53% |
| LGD, episodes 2005 to 2011 | 29.4% |
| LGD on unseen years: predicted vs actual | 18.6% vs 16.7% |
| Severity when liquidated: crisis years / later years | 55% / 43% |
| Mortgage insurance | severity −23 points |
| Judicial states | 24 months to liquidate vs 14; severity +12 points |
| EAD | 99.2% of current balance |
| Book in December 2025 | 106,337 loans, $13.33 billion, average LTV 25% |
| Lifetime expected loss, baseline | $7.2 million, 0.05% |
| Lifetime expected loss, severely adverse | $42.0 million, 0.32% (5.9 times) |
| First-year loss, baseline vs stress | 0.04% vs 0.34% |
| Three-year default rate, baseline vs stress | 1.5% vs 4.7% |
| Back-test from Dec 2007, 3-year loss | model 2.28% vs actual 2.62% |
| Cured loans in the book | 7,929 loans, $1.41 billion |
| Left out of the book | 1,915 loans in default today, $325 million |
| Challenger (XGBoost) AUC on unseen years | 0.866 vs my 0.850 |
| Challenger under stress | PD 0.98% then 1.04% for unemployment +3.0 and +4.5 (mine: 1.57% then 2.08%) |
| Crisis hold-out | predicts 2.25% vs actual 3.11% (first version 1.84%) |
| PSI of current LTV, training vs today's book | 5.8 |
| Supported range, baseline loss | about 0.04% to 0.20% |
| LGD for LTV 40 or below, unseen years | 4.6% vs actual 5.1% (first version 10.7%) |
| First version of the result, before the fixes | 0.15% baseline, 0.57% stressed |
| Unemployment in the loan's state | +1 point change: odds × 1.24. +1 point level: odds × 1.11 |
| House prices +1% | default odds × 0.95 |
| Severely Adverse scenario | unemployment 10.0%, house prices about −30% (−18.7% in 2026, −13.6% in 2027) |

---

## 14. Resume bullets

Every number below is measured in this project. Use three or four, and be ready to explain each one.

**Title:** Mortgage Expected Credit Loss and Stress-Testing Engine (Python, SQL, DuckDB, statsmodels, XGBoost, Streamlit)

- Built an expected credit loss engine (PD × LGD × EAD) in Python and SQL on 750,000 Freddie Mac mortgages (48.8 million monthly records), and projected lifetime loss on a $13.3 billion book under the Federal Reserve's 2026 scenarios: 0.05% baseline against 0.32% severely adverse (5.9×).
- Developed a 12-month default model (logistic regression with state unemployment and house prices) reaching AUC 0.85 and Gini 0.70 on 1.4 million unseen loan-years, and a two-part loss model on 30,000 default episodes within 2 points of actual loss on unseen years.
- Wrote an SR 11-7 style validation memo with an XGBoost challenger, a crisis hold-out, stability and sensitivity tests; found the loss model was 2× too high for low loan-to-value loans and fixed it, and raised capture of an unseen crisis from 59% to 72%.
- Verified the data with 11 automated tests and a loss reconciliation that matches within $1 on all 14,153 testable loans; presented results in a four-tab Streamlit dashboard.

**For a reporting or controls role**, lead with the fourth bullet and the dashboard, then the first.

**Shorter, two-line version**

- Built a PD × LGD × EAD credit loss and stress-testing engine on 750,000 Freddie Mac mortgages in Python and SQL; default model AUC 0.85 on unseen years; lifetime loss 0.05% baseline against 0.32% under the Fed's 2026 severely adverse scenario.
- Validated it SR 11-7 style (XGBoost challenger, crisis hold-out, sensitivity), fixed a 2× loss over-prediction it exposed, and built a Streamlit dashboard for the results.

---

## 15. Change log

| Date | Change |
|---|---|
| 4 Dec 2026 | Stage 1 built and run on real data. Stage 2 PD model built and validated. First version of this document. |
| 4 Dec 2026 | Stage 3 added: two-part LGD model, EAD rule, 2017 hurricane finding, 11 new interview questions. |
| 4 Dec 2026 | Stage 4 added: lifetime expected loss under both Fed scenarios, engine back-test from four start dates, 12 new interview questions. |
| 4 Dec 2026 | Cure rule added: a defaulted loan returns to the healthy book after 12 clean months. PD, LGD and expected loss were all rerun, so every number in Sections 7 to 9 changed. 7,929 loans returned to the book. |
| 4 Dec 2026 | Stage 5 added: challenger model, crisis hold-out, population stability, sensitivity table, validation memo, 9 new interview questions. |
| 4 Dec 2026 | Stage 6 added: Streamlit dashboard with four tabs, 4 new interview questions. All six stages are now built. |
| 4 Dec 2026 | Validation fixes: state unemployment (level and change) in the PD model, extra low-LTV term in the LGD model, final PD model re-estimated on all years except COVID. Every number in Sections 7 to 10 changed. Headline moved from 0.15% / 0.57% to 0.05% / 0.32%. Resume bullets added. |
