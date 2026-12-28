# Use of AI in the data and ML package

Tool: Claude Code (Claude Opus 5.6), 25, 27 and 28 December 2026. Owner of the package: Asaf.

**Written by the AI:** all code, tests and documents of `tacticlens_ml`, `tests/ml` and `reports`, following the definitions and acceptance
criteria of the project documents. The AI also ran the xG training.

**Review by the team:** to be filled in by the owner after reading the code.

## Checks on the AI's work

- Counts of passes, shots and goals were compared with a separate count of the raw StatsBomb files, and the
  computed score with the official score: equal in all 250 randomly chosen matches.
- The computed score equals the official score in all 7 IDSSE matches.
- Ratios are tested against values worked out by hand.
- The player values add up to the team values in all real matches of the network tests.
- Tracking positions were compared with the position of the player in the event data, per team and half.
- The test tournaments of the xG model were fixed in the code before the first training run.

## Mistakes and wrong assumptions that were corrected

| Problem | Correction |
|---|---|
| The first plan was to take events from kloppy. It drops Metrica's set-piece records and IDSSE's final whistles, and adds "ball out" events, so counts differ from the source. | Events are mapped from the source files. kloppy is used for metadata and file locations. |
| World Cup 2018 and La Liga 2017/18 are in both StatsBomb and Wyscout, so the external test would have contained training matches. | Both are left out of the external test. |
| One scale factor from 120 x 80 yards to 105 x 68 m puts the penalty spot at 10.5 m instead of 11 m. | Coordinates are scaled between the pitch markings. |
| Metrica records both players of a duel, so tackles would count twice in PPDA. | Only the player without the ball counts. |
| IDSSE fouls have no position, so PPDA would have ignored them. | The position comes from the duel just before the foul. |
| The first download script stopped without an error when its shell closed, and a second run hung with 3 files missing. | The missing files were found by comparing with the match list and downloaded again. |
| y = 0 was first the touchline on the right of the attack. The web client has it on the left, so shot maps would have been mirrored. | All loaders now use the definition of the web client, and its names for body parts and outcomes. |
| A Metrica test used data of one team only and failed. | The test data was corrected, not the code. |
