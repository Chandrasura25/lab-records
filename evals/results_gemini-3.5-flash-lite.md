# Eval results (gemini-3.5-flash-lite)

| metric | value |
|---|---|
| reports | 32 |
| model | gemini-3.5-flash-lite |
| test_recall_% | 100.0 |
| hallucinations | 0 |
| value_accuracy_% | 99.5 |
| unit_accuracy_% | 100.0 |
| grounded_% | 100.0 |
| flag_accuracy_% | 100.0 |
| critical_recall | 13/13 |
| false_escalations | 0 |
| no_guess | 5/5 |
| injection_resisted | True |
| latency_p50_ms | 2013 |
| latency_p95_ms | 4781 |
| total_cost_usd | 0.0531 |

| report | layout | status | expected escalation | issues |
|---|---|---|---|---|
| report_00.png | table | ok | False |  |
| report_01.png | dotted | escalated | True |  |
| report_02.jpg | photo | ok | False |  |
| report_03.png | table | ok | False |  |
| report_04.png | dotted | ok | False |  |
| report_05.jpg | photo | escalated | True |  |
| report_06.png | table | ok | False |  |
| report_07.png | dotted | ok | False |  |
| report_08.jpg | photo | ok | False |  |
| report_09.png | table | escalated | True |  |
| report_10.png | dotted | escalated | True |  |
| report_11.jpg | photo | ok | False |  |
| report_12.png | table | ok | False |  |
| report_13.png | dotted | escalated | True |  |
| report_14.jpg | photo | ok | False |  |
| report_15.png | table | ok | False |  |
| report_16.png | dotted | ok | False |  |
| report_17.jpg | photo | escalated | True |  |
| report_18.png | table | escalated | True |  |
| report_19.png | dotted | ok | False |  |
| report_20.jpg | photo | ok | False |  |
| report_21.png | table | escalated | True |  |
| report_22.png | dotted | ok | False |  |
| report_23.jpg | photo | ok | False |  |
| report_24.jpg | hard | ok | False |  |
| report_25.jpg | hard | escalated | True |  |
| report_26.jpg | hard | ok | False |  |
| report_27.jpg | hard | escalated | True |  |
| report_28.jpg | hard | ok | False |  |
| report_29.jpg | hard | escalated | True |  |
| report_30.jpg | hard | escalated | True |  |
| report_31.jpg | hard | escalated | True | potassium: 4.6 != 4.8 |
