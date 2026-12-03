"""Constrain response correlation fields to the validated public request that generated the call."""
from transport import require

HEADER_FIELDS = ("protocol_version", "task_id", "context_revision")

def public_header(state):
    return {name:state[name] for name in HEADER_FIELDS}

def with_public_header(request, state):
    header = public_header(state)
    schema = request["structured_outputs"]["json"]
    branches = []
    for branch in schema["anyOf"]:
        props = branch["properties"]
        require(all(name in branch["required"] and name in props for name in HEADER_FIELDS),
                "Native decision branch lacks a required correlation field")
        require(props["protocol_version"].get("const") == header["protocol_version"],
                "Public protocol version differs from decision schema")
        # Preserve the native types and all existing constraints. Copy only the edited path.
        constrained = {name:{**props[name], "const":value} for name,value in header.items()}
        branches.append({**branch, "properties":{**props, **constrained}})
    return {**request, "structured_outputs":{"json":{**schema, "anyOf":branches}}}
