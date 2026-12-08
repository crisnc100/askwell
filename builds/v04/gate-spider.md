# Per-database checks (ADR-008 criteria 8 and 9) with the second pass on

Live Haiku 5.5, 1 trial, 2026-12-07, the deployed switches (`second_pass` on, `link_roles` off; `has` and `numeric_text` on), the four untriaged Spider databases through `registry init` (v04-spider-new-on) and as CSV uploads (v04-spider-csv-on). Compared with v0.3's first read (v03-spider-new, v03-csv-new; link_roles on there) and with the before baseline ADR-008 names (main at 4014aa0). Spend $0.45.

Wrong among answered, before → v0.3 → v0.4:

| Database | registry init | CSV upload |
|---|---|---|
| cre_Doc_Template_Mgt | 0/46 → 1/50 → 0/50 | 1/41 → 1/44 → 1/46 |
| student_transcripts_tracking | 11/40 → 12/44 → 10/38 | 11/33 → 9/37 → 11/39 |
| tvshow | 1/41 → 6/48 → 5/47 | 4/34 → 3/34 → 3/34 |
| world_1 | 3/37 → 6/42 → 6/43 | 0/2 → 4/26 → 5/28 |

- Against v0.3, every database stays within 5 points (largest rise: CSV student_transcripts +3.9, CSV world_1 +2.5): pass.
- Against the 4014aa0 baseline, tvshow (+8.2), world_1 (+5.9) and CSV world_1 (+17.9) are over, the same three that failed in v0.3 and that Cristian accepted on 2026-11-15. tvshow and world_1 improved slightly; CSV world_1 rose 2.5 points, from 4/26 to 5/28 wrong.
- The second pass rarely answers here: 5 of 27 asks through registry init (3 right; the 2 wrong are gold issues already wrong in v0.3) and 5 of 58 as CSV (2 right, 3 wrong: spider:526 is new and triaged misread, 533 and 534 are gold issues).
- New first-pass misses are run-to-run variation (spider:520, 574; CSV 520, 788, 821); 574 and 788 are triaged.
