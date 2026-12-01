"""Stop a trigger binding: withdraw the starts it queued, and say what still runs.

Removing a binding's Windows task stops its own fires, but not what Archon
already queued for it. A binding with overlap "queue" leaves one start request
per fire while its resource is full, and `archon trigger fire` from any other
binding drains the whole host, so those requests keep starting runs after the
trigger looks off. On 2026-11-26 four CardCleaner refine runs started that way
after the refine trigger was unscheduled.

`queued.py` finds those starts and `withdraw.py` withdraws them. A run a binding
started keeps going until it ends or is cancelled, and one parked at the
provider's usage limit continues by itself when the limit resets, so `runs.py`
lists its live runs for the person to decide on. `bindings.py` does all three.
"""
