"""Record exact HTTP wire bytes and reconcile interrupted submissions."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import tempfile
from urllib.error import HTTPError
from urllib.request import Request


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".partial-", delete=False) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def save(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=2).encode() + b"\n")


def ledger(root, event, **fields):
    with (root / "call_ledger.jsonl").open("ab") as stream:
        stream.write(wire(dict(at=utc_now(), event=event, **fields)) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def check_service(root, opener, manifest):
    with opener.open(manifest["endpoint"] + "/models", timeout=20) as reply:
        body = reply.read()
    atomic(root / "service/models.json", body)
    models = json.loads(body)["data"]
    require(any(m.get("id") == manifest["model"] and m.get("root") == manifest["checkpoint"] for m in models),
            "Model service lacks the registered model/checkpoint")
    ledger(root, "SERVICE_VERIFIED", model=manifest["model"], checkpoint=manifest["checkpoint"])


def response_meta(status, raw):
    meta = dict(http_status=status,response_sha256=digest(raw))
    try:
        envelope = json.loads(raw)
        if isinstance(envelope,dict) and status==200:
            meta.update(response_id=envelope.get("id"),usage=envelope.get("usage"))
    except (UnicodeDecodeError,ValueError):
        pass
    return meta


def retrieve(root, folder, row, payload, opener, manifest):
    req_path, raw_path, meta_path = folder / "request.json", folder / "response.raw", folder / "response_meta.json"
    log=root/"call_ledger.jsonl"
    entries=[json.loads(line) for line in log.read_bytes().splitlines()] if log.is_file() else []
    events=[e for e in entries if all(e.get(k)==row[k] for k in ("state_id","arm","repeat"))]
    intents=[e for e in events if e["event"]=="SEND_INTENT"]
    receipts=[e for e in events if e["event"]=="RESPONSE_RECEIVED"]
    require(len(intents)<=1 and len(receipts)<=1 and (not receipts or intents), f"{folder}: inconsistent submissions")
    previously_submitted = bool(intents)
    if previously_submitted:
        require(req_path.is_file() and req_path.read_bytes()==payload and intents[0]["request_sha256"]==digest(payload),
                f"{folder}: persisted request has changed or is absent")
        require(meta_path.is_file() and raw_path.is_file(),
                f"{folder}: submitted request has no complete persisted response. Check server records before resuming.")
    else:
        require(not (raw_path.exists() or meta_path.exists()), f"{folder}: orphaned response files")
        require(not req_path.exists() or req_path.read_bytes()==payload, f"{folder}: pre-submission bytes differ")
        atomic(req_path, payload)
        ledger(root, "SEND_INTENT", **row)
        req = Request(manifest["endpoint"] + "/chat/completions", data=payload, headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=180) as reply:
                status, raw = reply.status, reply.read()
        except HTTPError as exc:
            status, raw = exc.code, exc.read()
        except OSError as exc:
            ledger(root, "SUBMISSION_UNCERTAIN", **row, error=str(exc))
            raise
        meta=response_meta(status,raw)
        save(meta_path,meta)
        atomic(raw_path, raw)
        ledger(root, "RESPONSE_RECEIVED", **row, **meta)
    raw = raw_path.read_bytes()
    meta = read(meta_path)
    require(response_meta(meta["http_status"],raw)==meta, f"{folder}: persisted response hash/metadata mismatch")
    if previously_submitted:
        if not receipts:
            ledger(root, "RESPONSE_RECEIVED", **row, **meta, recovered_from_disk=True)
        else:
            require(all(receipts[0].get(k)==v for k,v in meta.items()) and receipts[0]["request_sha256"]==row["request_sha256"],
                    f"{folder}: recorded response mismatch")
    require(meta["http_status"] == 200, f"{folder}: HTTP {meta['http_status']}; raw body retained")
    return raw
