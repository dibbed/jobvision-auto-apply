# Start here: JobVision Auto-Apply

## Who this is for

Individuals reviewing listings using explicit filters and optional model assistance.

## Three practical use cases

1. Inspect listing filters in a preview-only workflow.
2. Test malformed model responses without a real API key.
3. Manually reconcile a pending submission against actual account history.

## First experience

Read [setup and safety notes](../README.md). Run `python jobvision_auto_apply.py --help`. Tests use Mock responses and do not send applications or contact a model provider.

## Where it fits

Preview is the default, live attempts require explicit action, and uncertain outcomes must be reconciled manually. Respect the platform rules. No open-source license is currently granted.

## Inspectable evidence

[Safety regression tests](../tests/test_safety.py).

## Feedback

[Report installation friction or a reproducible issue](https://github.com/dibbed/jobvision-auto-apply/issues/new/choose). Include OS, version, minimal reproduction and expected versus actual behavior. Never include API keys, personal data or production backups.


## Verified first step (2026-12-07)

```sh
python jobvision_auto_apply.py --help
```

Exited successfully in a fresh Python 3.12 environment. This verifies only CLI startup or the offline mock; it does not verify a real external service.
