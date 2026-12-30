# Changelog

## 0.1.1 (2026-12-30)

Wrong results:

- `5 Million`, `5 millions` and `2 dozen` were read as 5 and 2, `minus 5` and `- $5` as 5, and a 10 with a raised 3 as 10. They now count as unreadable, like `5 million` before.
- `yes or no` and `yes/no` were read as yes. They now count as unreadable.
- Open answers in curly quotes, or in the angle brackets of the answer form (`<Canberra>`), counted as different from the same answer without them. A choice given as `<A>` was unreadable.
- The report named every model with answers in the folder, also those of an earlier check. It now names the ones used in this check, and the note on missing costs follows the same rule.
- When no run of a second check in a folder succeeded, the reports of the first were replaced by empty ones. They now stay, and the reason is shown.

A check that never ended:

- For json questions, `NaN` or an infinite number in an answer made the check hang after all runs were paid, and hang again when continued. With a tolerance in percent, an infinite number stopped it with a misleading message. The answers in the folder are kept, so the same command now finishes such a check.

The README now says where the example files are, what the output folder is called, that a second check in the same folder replaces the reports, and that only punctuation around an open answer is ignored.

## 0.1.0 (2026-12-30)

First release: five answer types, seven ways of asking (repeat, rewording, option order, file order, irrelevant detail, pushback with and without a reason), a check of rewordings, many questions from a CSV, a cost limit, continuing a stopped check, and reports as text, web page, JSON and CSV.
