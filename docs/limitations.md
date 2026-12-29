# Limitations

- No live model has been used yet. Tests use scripted agent replies. How often a real model finds the right plan and script is unknown.
- Supported questions compare two periods or rank groups by revenue, sum, average or count. Forecasts, causes, profit without a profit column and free statistics are refused.
- The plan is compared with month names, column names and direction words in the question. A misunderstanding outside of these words depends on the Reviewer model.
- One CSV up to 10 MB, 200,000 rows and 60 columns. UTF-8 only. Dates such as 03/04/2026 are refused if day and month cannot be told apart.
- Without a currency sign in the price column or question, amounts are shown in the units of the file.
- Shares show where a change happened, not why.
- Unfinished analyses fail when the server restarts. They are not repeated, because that could cost money twice.
- Orange text on the cream background has a contrast of 4.23 to 1 in the workspace and report. WCAG AA asks for 4.5. It comes from the approved design. No screen reader test has been done.
- Pillow 13.0.0 has a known flaw, CVE-2026-137940, without a fixed release. It needs image arithmetic on a crafted picture. DataPilot opens no pictures from users and does not use that function.
