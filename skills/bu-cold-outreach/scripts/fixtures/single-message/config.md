# Fixture config

The LinkedIn half of a working folder's config.md, as the lint reads it (Zalo's LinkedIn plan
of 2026-10-06). The fixture batches are linted as of 2026-10-07, because the li_active dates in
prospects.csv are fixed and the active only rule reads them against the day linted.

```
linkedin_ramp_step_0: from 2026-10-05 | 5 a day | 35 in 7 days | gate none
linkedin_ramp_step_1: from 2026-10-13 | 10 a day | 50 in 7 days | gate none (Zalo's word, 2026-10-06)
linkedin_ramp_step_2: from 2026-10-27 | 15 a day | 75 in 7 days | gate 4 or more of the first 20 active invites accepted at 14 days
linkedin_ramp_step_3: from 2026-11-10 | 20 a day | 100 in 7 days | gate 6 or more of the latest 20 active invites aged 14 days accepted
linkedin_ramp_step_2_decision: pending
linkedin_ramp_step_3_decision: pending
linkedin_ramp_stop: none
```

Channel holds:

```
linkedin | invitations cap 10 | until the accept gate has a measured number, no date | fixture copy of the 2026-09-12 hold
```

Warning events:

```
```
