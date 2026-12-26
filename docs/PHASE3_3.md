# Source browser and draft controls

The source browser searches only the selected run. It supports source-type
filters, attribute search and paginated results. Browsing stays open when a
source is added. Removed sources can be restored with their staged edits.
Undo restores recent draft changes, including exclusions and scope resets.
Draft changes are local to the open page and are not saved on refresh.

Name and reason are shown in the proposal panel and checked before validation
or submission. An excluded source must have a retained source of the same
kind and ID. An invalid-row placeholder is not a valid target reference.

Processor timestamp corrections remain unsupported in the case editor.
Import a corrected source and create a new run for such cases. Suggestions
are search aids and cannot establish that a source belongs to a case.

Verification included 15 SQLite regression tests, PostgreSQL source-browser
tests and Chromium tests for paging, search, restoring staged corrections,
undo, required fields and exception approval. Docker Compose and Safari on
the user's Mac were not directly tested.
