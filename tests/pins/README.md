# Profile hash pins

The shipped and probe pins were measured by the failing assertions in this command after adding the profile key:

`<project-venv-python> -B tools/agent-workflow/test_slot.py -- <project-venv-python> -m pytest -p no:cacheprovider -q tests/apply/test_spool_retry.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py --basetemp .tmp/T-SPOOLRETRY/pytest`

Historical pins retain their earlier measurements; see the references beside `PINNED` in the profile test.
