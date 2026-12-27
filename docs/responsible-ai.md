# Responsible AI

Covers the six-month attrition model and the pay-equity and promotion analyses. Evaluation detail is in the [model card](model-card.md).

## 1. Permitted and prohibited use

| Permitted | Prohibited |
|---|---|
| Deciding which teams to talk to first, and about what | Any decision about a named person: pay, promotion, performance, redundancy |
| Checking pay categories for a possible joint assessment | Treating a flag as proof of discrimination, or no flag as proof of fairness |
| Planning hiring at business-unit level | Scoring or ranking individuals or candidates |

The code supports this: individual scores exist only in memory, and no output, report or endpoint contains them.

## 2. Fairness

- Gender and age are never model inputs. A test enforces it. They are joined after scoring, for the audit only.
- Every run reports flag rate, recall and calibration by gender and age band, with intervals for the gaps.
- **Age.** Of the people who leave, those under 30 are flagged far more often than those over 45 (30.5% against 10.6% on seed 42; a gap
  of 20 to 27 points on the 3 of 17 seeds where the groups are large enough to show it). The cause is tenure and career stage, which are real drivers of exits. Teams with many young staff will look riskier.
- **Gender.** Women who leave are flagged somewhat more often than men who leave: by 3 points on average over 17 seeds, clearly so on 6
  of them. See the [written review](reviews/sprint-16.md#gender-recall-gap-written-review). On real Marin County records, women who
  left were flagged more often than men who left (32% against 13%).
- **Proxies.** The model's features predict gender only weakly (AUC 0.57, where 0.5 is chance).
- **Limits of the audit.** Gender is binary in the simulation. Disability, ethnicity and caring responsibilities are not covered in the main pipeline.

## 3. Explainability

- The shipped model is a logistic regression, so each feature's contribution to a team's risk is exact, not approximated.
- Teams are shown up to three drivers, chosen only from factors a manager can act on.
- Drivers are associations. They do not show that changing one would prevent an exit.

## 4. Known limitations

- Ranking is modest: among the 10% rated most at risk, about 13% leave.
- High bands overstate risk by about 15% on average.
- Simulated results show recovery of planted effects, not real-world accuracy.

## 5. Human oversight

| Point | Who | Check |
|---|---|---|
| Before a run is shared | HRIS data owner | Quality report passed; changes from last month explained |
| Before acting on a band | HR business partner | Reads the drivers and the team's context, and records why action was or was not taken |
| Before acting on a pay flag | Compensation lead | Reads the interval; confirms with a proper job evaluation |
| Every quarter | Model owner | Reviews fairness gaps, calibration and drift; decides whether to retrain or stop |

Stop using the model if calibration leaves the range 0.8 to 1.25 for two quarters, or if anyone is found using it for individual decisions.
Every run checks the calibration rule and raises a high alert when it is met.

## 6. EU AI Act

Systems used to make or support decisions about workers can be high-risk under Annex III. Team-level output for planning lowers the risk to
individuals but does not settle the classification. The design already has parts such a system would need: data checks, documentation, fairness
testing and human oversight. **A lawyer must confirm** the classification, the roles of provider and deployer, worker information duties, and logging and registration requirements.
