"""R18 on the fixed development census, with fresh R14 controls on the frozen 28-world pilot."""
from hashlib import sha256
from transport import require

VERSION="R19-frozen-ASK-development-census-v1"
BASE,CANDIDATE="bound_header","ask_guard"
ARMS=(BASE,CANDIDATE)

def rank(*parts):
    return sha256("|".join((VERSION,*parts)).encode()).hexdigest()

def select(metadata,history,pilot):
    keys={k for k,v in metadata.items() if v["scope_status"]=="IN_SCOPE" and v["split"]=="development"}
    require(len(metadata)==294 and len(keys)==152 and keys==set(history) and len(pilot)==28 and set(pilot)<=keys,
            "Fixed development population or control panel changed")
    panel=[]
    for k in sorted(keys,key=lambda k:rank("order",k)):
        src=metadata[k];rec=pilot.get(k,{})
        panel.append({"test_id":k,"set":"development","category":src["main_category"],"family":src["family"],
                      "paired_control":k in pilot,"eligible":rec.get("eligible"),"protected":rec.get("protected",False),
                      "known_unnecessary_ask":rec.get("known_unnecessary_ask",False),"control":rec.get("control")})
    return panel

def arms_for(m):
    return ARMS if m["paired_control"] else (CANDIDATE,)

def schedule_for(panel):
    schedule=[];pairs=0
    for m in panel:
        arms=arms_for(m)
        if m["paired_control"]:
            if pairs%2:arms=arms[::-1]
            pairs+=1
        schedule.extend((m["test_id"],a) for a in arms)
    return schedule
