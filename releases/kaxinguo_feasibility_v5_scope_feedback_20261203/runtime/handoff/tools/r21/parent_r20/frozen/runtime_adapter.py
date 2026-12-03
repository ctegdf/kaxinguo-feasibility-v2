"""Expose the original S00 APIs used by the frozen harness for the R3 panel."""
from types import SimpleNamespace

from unified_legacy import LegacyEnvironment
from unified_runtime import (accept_step_output, append_completed_event, make_request,
                             make_step_input, profile_context)
from unified_schema import validate

f = SimpleNamespace(
    PROFILE="home_observation_unified_r2",
    LegacyEnvironment=LegacyEnvironment,
    accept_step_output=accept_step_output,
    append_completed_event=append_completed_event,
    make_request=make_request,
    make_step_input=make_step_input,
    profile_context=profile_context,
    validate=validate,
)
