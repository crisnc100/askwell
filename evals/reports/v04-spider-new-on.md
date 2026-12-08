# Eval report `v04-spider-new-on`

- sql_agent baseline not run: needs a live model (multi-step tool calls can't be honestly simulated in one pass).

Gold: `spider_ids_v03.json`.

Status: complete. Spend: $0.1724.
Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.

| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted | False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |
|---|---|---|---|---|---|---|---|---|---|---|---|
| spider_cre_Doc_Template_Mgt | ledgerline | anthropic:claude-haiku-5-5 | 1 | 100.0% [93-100] (50/50) | 100.0% [93-100] (50/50) | 100.0% [93-100] (50/50) | 0.0% [0-7] (0/50) | 0.0% [0-7] (0/50) | n/a | 0.0% [0-7] (0/50) | spider_ids_v03.json |
| spider_student_transcripts_tracking | ledgerline | anthropic:claude-haiku-5-5 | 1 | 76.0% [63-86] (38/50) | 56.0% [42-69] (28/50) | 73.7% [58-85] (28/38) | 24.0% [14-37] (12/50) | 26.3% [15-42] (10/38) | n/a | 0.0% [0-7] (0/50) | spider_ids_v03.json |
| spider_tvshow | ledgerline | anthropic:claude-haiku-5-5 | 1 | 94.0% [84-98] (47/50) | 84.0% [71-92] (42/50) | 89.4% [77-95] (42/47) | 6.0% [2-16] (3/50) | 10.6% [5-23] (5/47) | n/a | 0.0% [0-7] (0/50) | spider_ids_v03.json |
| spider_world_1 | ledgerline | anthropic:claude-haiku-5-5 | 1 | 86.0% [74-93] (43/50) | 74.0% [60-84] (37/50) | 86.0% [73-93] (37/43) | 14.0% [7-26] (7/50) | 14.0% [7-27] (6/43) | n/a | 0.0% [0-7] (0/50) | spider_ids_v03.json |

## Second pass: why it did not answer

Every ask that went to the second pass, refusal questions included.

| Schema | System | Model | Gold | Ran | Answered | Not answered, by reason |
|---|---|---|---|---|---|---|
| spider_student_transcripts_tracking | ledgerline | anthropic:claude-haiku-5-5 | spider_ids_v03.json | 15 | 3 | the model refused: 9, the two fills disagreed: 3 |
| spider_tvshow | ledgerline | anthropic:claude-haiku-5-5 | spider_ids_v03.json | 3 | 0 | the model refused: 2, the two fills disagreed: 1 |
| spider_world_1 | ledgerline | anthropic:claude-haiku-5-5 | spider_ids_v03.json | 9 | 2 | the model refused: 7 |

## Ledgerline misses

- `spider:520` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Before: wrong, counting distinct program ids where the gold counts distinct summary names. After: right.
- `spider:525` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the two fills disagreed (fills: valid, valid). Tag: **misread**. Both refused, saying a grouped count would drop courses with no sections; the gold is that grouped count (an inner join), so counting from the sections side answers it. Before: Askwell right, CSV refused.
- `spider:526` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the two fills disagreed (fills: valid, valid). Tag: **misread**. Both refused (Askwell after fan_out): counting sections grouped by course answers it, as the gold does. Before: both refused.
- `spider:531` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Both wrong: the substring kept a leading word of the question, where the gold matches only the key word. Before: both wrong.
- `spider:533` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Askwell grouped enrolments by student and semester, as the question says; the gold counts a student's enrolments across all semesters. Before: both systems wrong, grouped the same way.
- `spider:534` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Askwell and the CSV path grouped by student and semester, as the question says; the gold ignores the semester. Before: both wrong.
- `spider:536` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — has_link. Tag: **grammar_gap**. Same as spider:535: the gold needs distinct rows. Before: both wrong.
- `spider:541` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Two students tie for the most enrolments; the gold's single row is one of the tie, by table order. Before: both wrong.
- `spider:547` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Several courses tie for the most enrolments; the gold's single row is one of the tie. Before: both right (the tie fell the gold's way).
- `spider:548` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Same tie as spider:547. Before: both right.
- `spider:549` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **validator_false_reject**. Askwell right with a named link and has none. CSV path refused: the current-address column does not follow the <name>_id rule, so no link to addresses is drawn. Before: both refused.
- `spider:550` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (ambiguous_path); second pass: the model refused (fills: refused, refused). Tag: **validator_false_reject**. Same as spider:549. Before: both refused.
- `spider:557` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **misread**. Both refused, reading the question as asking for a status the data lacks; the gold reads it as the earliest leaving date. Before: both refused.
- `spider:563` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **grammar_gap**. The gold averages a datetime column (SQLite returns a number); the intent averages numeric fields only. Before: both refused.
- `spider:567` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **misread**. Both refused because no field marks a transcript as released; the gold counts every transcript. Before: both refused.
- `spider:574` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. v04-spider-new-on: wrong. It grouped by transcript and its date and sorted the counts ascending with a limit of one, where the question asks for the transcript with the most results; first pass, run-to-run variation.
- `spider:575` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **misread**. Both refused as a set intersection; two has filters on semesters, as spider:379's CSV answer did, could likely express it. Before: both wrong.
- `spider:578` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (ambiguous_path); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Askwell listed the addresses that have students (the question asks which ones); the gold returns only their count. CSV path refused: the address links are not drawn from the files. Before: both refused.
- `spider:579` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Both ordered by last name and selected every column; the gold sorts and returns the one free-text details column. Before: both wrong.
- `spider:581` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the two fills disagreed (fills: valid, valid). Tag: **misread**. Askwell right. CSV path refused, saying no section was named. Before: both refused.
- `spider:583` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Askwell compared the country as written in the data; the gold compares a lowercased value that matches no row, so only the phone match remains. CSV path refused: no address link drawn. Before: both refused.
- `spider:584` (spider_student_transcripts_tracking, spider_ids_v03.json, trial 1): refused — first pass: refused (ambiguous_path); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Same as spider:583. Before: both refused.
- `spider:613` (spider_tvshow, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Askwell wrong: it sorted by rating descending where the question asks plain sorted (ascending); the CSV path sorted ascending and is right. Before: Askwell right (the text sort matched), CSV wrong.
- `spider:615` (spider_tvshow, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Same rows and values as the gold; the gold returns the rating as the stored text ('5.8') and both systems return the number, which the scorer counts as different. Askwell reads it as a number through numeric_text; the CSV path through the upload. Before: Askwell right, CSV wrong.
- `spider:616` (spider_tvshow, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Same as spider:615: right values, the gold keeps the rating as text. Before: Askwell right, CSV wrong.
- `spider:620` (spider_tvshow, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the two fills disagreed (fills: valid, valid). Tag: **misread**. v04-spider-new-on: refused. The first pass refused; the second pass's two fills were both valid but returned different rows, so it did not answer.
- `spider:635` (spider_tvshow, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Askwell wrong (has none): it listed channels without such a cartoon, where the gold keeps countries none of whose channels play one. CSV path refused: no channel link drawn. Before: both refused.
- `spider:636` (spider_tvshow, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Same as spider:635, counted per country. CSV path refused: no channel link. Before: both refused.
- `spider:641` (spider_tvshow, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Both refused: it filters channels by a per-country count applied back to each row. The gold groups by country and returns one arbitrary id per country. Before: both refused.
- `spider:642` (spider_tvshow, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Same gold as spider:641, with a question that reads as channels containing channels. Before: both refused.
- `spider:705` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Both wrong: they counted every government form that includes the key word; the gold counts only the form that is exactly that word. A defensible reading the gold does not take. Before: Askwell wrong, CSV refused (files did not load).
- `spider:724` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Both wrong: every government form including the key word counted, where the gold takes only the exact form, as in spider:705. Before: Askwell wrong, CSV refused.
- `spider:740` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Several countries tie for the most languages; the gold's single row is one of the tie. CSV path refused: no country link drawn. Before: Askwell right (the tie fell the gold's way), CSV refused.
- `spider:741` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **gold_issue**. Same tie as spider:740. Before: Askwell right, CSV refused.
- `spider:758` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Askwell wrong: every government form including the key word counted, as in spider:705, where the gold takes the exact form. CSV path refused: no country link drawn. Before: Askwell wrong, CSV refused.
- `spider:759` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **misread**. Both refused, reasoning that the count must be taken before the government-form filter; the gold filters first, then counts. Before: both refused.
- `spider:773` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **grammar_gap**. Both refused: it compares with an aggregate over a different set of rows (another continent), which compare-with-an-aggregate refuses by design. Before: both refused.
- `spider:774` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **grammar_gap**. Same as spider:773. Before: both refused.
- `spider:775` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **grammar_gap**. Same as spider:773. Before: both refused.
- `spider:777` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **grammar_gap**. Same as spider:773. Before: both refused.
- `spider:783` (spider_world_1, spider_ids_v03.json, trial 1): wrong — rows differ. Tag: **misread**. Askwell wrong: the has none part is right, but it excluded every government form including the key word where the gold excludes only the exact form, as in spider:705. CSV path refused: no country link drawn. Before: both refused.
- `spider:818` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, refused). Tag: **gold_issue**. Both refused (a rank within groups); the gold returns a count of one per country that speaks the language, not the countries where it leads. Before: both refused.
- `spider:821` (spider_world_1, spider_ids_v03.json, trial 1): refused — first pass: refused (unanswerable); second pass: the model refused (fills: refused, valid). Tag: **gold_issue**. Both refused (a rank within groups); the gold returns every country where the language is spoken, not where it leads. Before: both refused.

## Where a baseline beat Ledgerline

None.

## Spider registries (generated by `registry init`, unedited, draft)

- spider_cre_Doc_Template_Mgt: `5f0220514fd4e8bf8bce7782302566866c6277388c1c7f002e91dd9b8b245b43`
- spider_student_transcripts_tracking: `f973380b3c4463106ed5ff1bfa59aa4fc83a0d0c88105637450f8d326cccb564`
- spider_tvshow: `264e1f54d8850297743f065cec48416db0640b66618368b0859618d2a230463f`
- spider_world_1: `05455671c743c6a3793eaf2480c30acb697c0b024bc085f4ea30b4d0eb09cd6b`
