"""Persist a real model response before allowing the original harness to execute its decision."""
import json
from urllib.request import ProxyHandler, build_opener

from transport import check_service,digest,read,require,response_meta,retrieve


class MissingReply(Exception):
    pass


class ServiceFailure(Exception):
    pass


class WireStore:
    def __init__(self,root,rt,*,live=False,opener=None):
        self.root,self.rt,self.live=root,rt,live
        self.arm=rt.manifest["arm"]
        self.opener=opener or build_opener(ProxyHandler({}))
        self.checked=False
        self.intents,self.receipts,self.response_ids={},{},{}
        self.all_keys=set()
        self.unresolved={}
        ledger_path=root/"call_ledger.jsonl"
        entries=[json.loads(line) for line in ledger_path.read_bytes().splitlines()] if ledger_path.exists() else []
        known=set(rt.reg["schedule"])
        verified=False
        for e in entries:
            event=e["event"]
            if event=="SERVICE_VERIFIED":
                require((e["model"],e["checkpoint"])==(rt.manifest["model"],rt.manifest["checkpoint"]),"Wrong model receipt")
                verified=True
                continue
            require(event in {"SEND_INTENT","RESPONSE_RECEIVED","SUBMISSION_UNCERTAIN"},"Unknown ledger event")
            key=e["state_id"],e["repeat"]
            require(verified and key[0] in known and type(key[1]) is int and 1<=key[1]<=rt.cfg["max_decisions"]
                    and e["arm"]==self.arm,"Unknown call key or unverified service")
            if event=="SEND_INTENT":
                require(key not in self.intents,"Duplicate submission")
                self.intents[key]=e
            else:
                require(key in self.intents and self.intents[key]["request_sha256"]==e["request_sha256"],"Unmatched receipt")
                if event=="RESPONSE_RECEIVED":
                    require(key not in self.receipts,"Duplicate response receipt")
                    self.receipts[key]=e
        if verified:
            service=read(root/"service/models.json")
            require(any(x.get("id")==rt.manifest["model"] and x.get("root")==rt.manifest["checkpoint"]
                        for x in service["data"]),"Service checkpoint mismatch")
        self.all_keys=set(self.intents)
        for p in (root/"wire").rglob("*"):
            require(not p.is_symlink(),f"Unexpected wire symlink: {p}")
            if not p.is_file() or p.name.startswith(".partial-"):
                continue
            parts=p.relative_to(root/"wire").parts
            require(len(parts)==3 and parts[0] in known and parts[1].isdigit() and 1<=int(parts[1])<=rt.cfg["max_decisions"]
                    and parts[1]==f"{int(parts[1]):02d}" and parts[2] in {"request.json","response.raw","response_meta.json"},
                    f"Unexpected wire artifact: {p}")
            key=parts[0],int(parts[1])
            require(key in self.intents or parts[2]=="request.json",f"Orphaned response: {key}")
            self.all_keys.add(key)
        numbers={}
        for cid,turn in self.all_keys:
            numbers.setdefault(cid,[]).append(turn)
        for cid,observed in numbers.items():
            require(sorted(observed)==list(range(1,max(observed)+1)),f"Recorded turn sequence has a gap: {cid}")
        for key in self.intents:
            folder=self.folder(key)
            req=folder/"request.json"
            require(req.is_file() and digest(req.read_bytes())==self.intents[key]["request_sha256"],f"Request mismatch: {key}")
            if not (folder/"response.raw").is_file() or not (folder/"response_meta.json").is_file():
                self.unresolved[key]="Submitted request lacks complete raw response and metadata"
                continue
            raw=(folder/"response.raw").read_bytes();meta=read(folder/"response_meta.json")
            require(response_meta(meta["http_status"],raw)==meta,f"Wire response/metadata mismatch: {key}")
            if key not in self.receipts:
                self.unresolved[key]="Missing response receipt"
            else:
                require(all(self.receipts[key].get(k)==v for k,v in meta.items()),f"Ledger/response mismatch: {key}")
            if meta["http_status"]!=200:
                self.unresolved[key]=f"HTTP {meta['http_status']}"
            else:
                try:self.validate_envelope(key,raw)
                except ServiceFailure as exc:self.unresolved[key]=str(exc)

    def folder(self,key):
        return self.root/"wire"/key[0]/f"{key[1]:02d}"

    def validate_envelope(self,key,raw):
        try:
            o=json.loads(raw); usage=o["usage"]; choices=o["choices"]; rid=o["id"]
            ok=(o["model"]==self.rt.manifest["model"] and not o.get("mock_notice") and isinstance(rid,str) and rid.strip()
                and isinstance(choices,list) and len(choices)==1 and choices[0]["message"]["role"]=="assistant"
                and choices[0].get("finish_reason") in {"stop","length"}
                and all(type(usage[k]) is int and usage[k]>=0 for k in ("prompt_tokens","completion_tokens","total_tokens"))
                and usage["total_tokens"]==usage["prompt_tokens"]+usage["completion_tokens"])
        except (ValueError,IndexError,KeyError,TypeError,AttributeError):
            ok=False
        if not ok:raise ServiceFailure(f"Invalid service envelope/model/usage: {key}")
        require(self.response_ids.get(rid,key)==key,f"Response ID appears on different calls: {rid}")
        self.response_ids[rid]=key

    def fetch(self,cid,turn,payload):
        key=cid,turn;folder=self.folder(key);req=folder/"request.json"
        if req.exists():
            require(req.read_bytes()==payload,f"Native step does not reconstruct recorded wire: {key}")
        if key in self.unresolved:
            reason=self.unresolved[key]
            if not (self.live and reason=="Missing response receipt"):
                raise MissingReply(f"{key}: {reason}")
        if key in self.receipts and key not in self.unresolved:
            return (folder/"response.raw").read_bytes()
        if not self.live:
            raise MissingReply(f"No confirmed response for {key}")
        if key not in self.intents and not self.checked:
            try:
                check_service(self.root,self.opener,self.rt.manifest)
            except OSError:
                # A failed read-only /models probe has not submitted any inference.
                import time
                time.sleep(1)
                check_service(self.root,self.opener,self.rt.manifest)
            self.checked=True
        row={"state_id":cid,"arm":self.arm,"repeat":turn,"request_sha256":digest(payload)}
        raw=retrieve(self.root,folder,row,payload,self.opener,self.rt.manifest)
        self.validate_envelope(key,raw)
        self.all_keys.add(key)
        return raw

    def require_no_suffix(self,cid,turns):
        require(all(k[1]<=turns for k in self.all_keys if k[0]==cid),f"Unexpected calls after native terminal: {cid}")
