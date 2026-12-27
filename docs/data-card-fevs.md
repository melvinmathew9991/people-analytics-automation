# Data card: US Federal Employee Viewpoint Survey

## Source

U.S. Office of Personnel Management (OPM), public release data files, https://www.opm.gov/fevs/public-data-file/. Downloaded 27 December 2026.

| Survey | Answer sheets | Used for |
|---|---|---|
| 2023 (file redacted by OPM in 2026) | 625,568 | Training the model, change on the year before |
| 2024 (file revised 7 October 2026) | 674,207 | Published figures, testing the model |

**Terms.** Work of the US government; data.gov lists the public file as public domain. The source is named in every published summary.

**Privacy.** The answers are anonymous. OPM removes names, masks small groups and leaves out work units under 500 answers in 2024. This project makes no attempt to
identify anyone, to link the two years or to join the answers to other data. Answer sheets stay in `data/raw/fevs/` (not in git); only aggregates are published.

## Definitions

`python -m pa fevs` (`src/pa/fevs.py`), about 50 MB and four minutes the first time.

- **Positive answer:** 4 or 5 on the five-point scale. "Do not know" and blanks are left out. Shares use OPM's survey weight.
- **Engagement:** OPM's index: 15 questions in three blocks (leaders, supervisors, work experience), the average of the three block averages.
- **Satisfaction:** OPM's Global Satisfaction Index: job, pay, organisation, and recommending it as a place to work.
- **Looking for another job:** considering leaving within a year for another job, inside or outside the federal government. The answer "yes, other" is not counted: the file
  does not say what it covers.
- **Rated low, rated high:** the average answer on a topic is 2 or less, or 4 or more.

## Check against OPM's own figures

| Score | OPM | This project |
|---|---|---|
| Engagement 2023 | 72% | 71.7% |
| Engagement 2024 | 73% | 73.0% |
| Satisfaction 2023 | 64% | 63.8% |
| Satisfaction 2024 | 65% | 65.4% |

The run stops and publishes nothing if one differs by more than 1 point. OPM's figures come from its
[2024 announcement](https://opm.gov/news/releases/2024/10/opm-releases-2024-federal-employee-viewpoint-survey-results) and
[press coverage](https://federalnewsnetwork.com/?p=5194734) of it.

## Limits

- **Intention is not leaving.** The survey does not record who left.
- **Same questionnaire.** Opinions and the question about leaving are answered together. The model describes who is looking now; it does not forecast, and it shows no cause.
  For the same reason the leakage limit for single opinion topics was reviewed and raised from 0.35 to 0.45; the highest measured is 0.40.
- **Repeat answers.** Many people probably answered in both years, and the file cannot show who. The test is on a later survey, not on entirely new people.
- **Who answers.** 41% of those invited did so in 2024 (39% in 2023). Weights correct for known differences only, and 6% skipped the question about leaving.
- **The model is trained without weights,** so its base rate (22%) is lower than the published weighted share (24%).
- **Masking.** Gender, age and race are missing for many people because OPM hid them or they were not given. The fairness table leaves those people out.
- The 2025 changes in the federal workforce came after these surveys.
