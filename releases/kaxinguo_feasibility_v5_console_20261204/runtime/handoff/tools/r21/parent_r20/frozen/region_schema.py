"""Constrain only CALL/OBSERVE.scope during decoding, using the public native vocabulary."""
from copy import deepcopy

from transport import require

def view_vocabulary(shared):
    from unified_observe import REGION_ALIASES, _declared_regions, _region
    entries = {}
    for view, cap in shared["Observation_Capabilities"].items():
        declared = _declared_regions(cap)
        require(declared, f"Missing public region declaration for {view}")
        accepted = set(declared)
        if "TABLETOP" in declared:
            accepted.update(("TABLETOP_LEFT", "TABLETOP_RIGHT"))
        labels = set(accepted)
        for region in accepted:
            labels.update(REGION_ALIASES.get(region, ()))
        region_map = cap.get("regions", {})
        if isinstance(region_map, dict):
            for group in region_map.values():
                if isinstance(group, list):
                    labels.update(group)
                elif isinstance(group, dict):
                    labels.update(group.get("aliases", ()))
        entries[view] = sorted(value for value in labels
                               if isinstance(value, str) and _region(value) in accepted)
        require(entries[view], f"View has no native region encoding: {view}")
    return entries

def bounded_schema(original, vocabulary):
    from jsonschema import Draft202012Validator
    limited = deepcopy(original)
    fields = limited["$defs"]["observe_args"]["properties"]
    scope = fields["scope"]
    require(scope["required"] == ["view_id"] and scope["additionalProperties"] is False
            and scope["properties"]["region_ref"] == {"type":"string","minLength":1},
            "Native scope differs from the frozen request schema")
    views = scope["properties"]["view_id"]["enum"]
    require(set(views) == set(vocabulary) and len(set(views)) == len(views),
            "Profile and native view enums disagree")
    # Views with the same vocabulary can share one JSON-Schema branch.
    groups = {}
    for view in views:
        groups.setdefault(tuple(vocabulary[view]), []).append(view)
    branches = []
    for values, view_group in groups.items():
        branches.append({
            "type":"object",
            "properties":{
                "view_id":{"type":"string","enum":view_group},
                "region_ref":{"type":"string","enum":list(values)},
            },
            "required":["view_id"],
            "additionalProperties":False,
        })
    fields["scope"] = {"anyOf":branches}
    Draft202012Validator.check_schema(limited)
    return limited
