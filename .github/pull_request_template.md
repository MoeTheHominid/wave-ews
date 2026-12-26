## Summary

Briefly describe what this pull request changes and why.

## Related Issue

Closes #(issue number)

## Type of Change

* [ ] Bug fix (non-breaking change that fixes an issue)
* [ ] New feature (non-breaking change that adds functionality)
* [ ] New simulation scenario (`scenarios/*.json`)
* [ ] Breaking change (fix or feature that would cause existing functionality to change)
* [ ] Documentation / asset update

## Verification Checklist

* [ ] Ran `python -m wave_ews.simulate` and all JSON scenarios in `scenarios/` without errors
* [ ] Ran `ruff check .` to verify code style and linting
* [ ] Tested Telegram bot commands (`/start`, `/whereami`, `/report`, `/status`) if `bot.py` was modified
* [ ] Confirmed no `.env` file, API tokens, or personal data are included in the diff
* [ ] Placed any new diagrams or screenshots in `assets/` and updated `README.md` if needed
