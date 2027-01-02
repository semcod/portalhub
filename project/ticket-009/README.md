# Ticket 009: Use a temporary Chrome profile for thumbnails

- **ID**: ticket-009
- **Owner**: unresolved:human
- **Status**: IN_PROGRESS
- **Workflow state**: EDIT
- **Created**: 2027-01-02

## Goal and scope

The owner asked on 2027-01-02 to stop the source of abandoned Chrome profiles. Each
thumbnail started headless Chrome without a profile directory, and Chrome left one
directory in `~/.cache/google-chrome-headless` every time (about 2400 a day).

## Acceptance criteria

- [x] AC-01: A capture uses its own temporary profile and removes it after success and failure.
- [x] AC-02: A timeout also stops the helper processes of Chrome.

## Tracking boundary

This directory contains the minimal reviewed intent. Optional participant prose
and raw command logs are not required delivery output.

<!-- ticket-radar:start -->
## Ticket Radar

Initial planned-scope estimate; advisory only, not execution or merge approval.

| Measure | Initial assessment |
| --- | --- |
| Impact score | 52/100 |
| Complexity | M |
| Estimated effort | 51 min |
| Planning budget | 30 min |
| Split recommended | yes |

Diagnostics: RADAR-ACCEPTANCE-MISSING, RADAR-BUDGET-EXCEEDED.
<!-- ticket-radar:end -->
