"""The revision-2 catalog is assembled without changing authored private facts."""
from testset_s_cases import specifications as simple
from testset_a_cases import specifications as ambiguous


def specifications():
    from testset_b_cases import specifications as branching
    result = simple() + branching() + ambiguous()
    from testset_threshold_cases import specifications as thresholds
    result += thresholds()
    # Augmentations are explicit extras and never consume the 288 core quota.
    try:
        from testset_branch_extensions import specifications as extensions
    except ImportError:
        pass
    else:
        result += extensions(result)
    return result
