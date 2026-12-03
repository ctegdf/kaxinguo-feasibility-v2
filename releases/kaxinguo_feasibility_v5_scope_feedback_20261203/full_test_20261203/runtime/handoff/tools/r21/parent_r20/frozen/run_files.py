"""Durable reporting helpers shared by paired native experiments."""
import csv
import fcntl
import io
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile, ZIP_DEFLATED

from baseline import canonical
from experiment import ARMS
from transport import atomic, digest, read, require, save

@contextmanager
def lock(root, manifest, create=False):
    if create:root.mkdir(parents=True,exist_ok=True)
    require(root.is_dir(),"Missing run directory")
    with (root/".run.lock").open("a") as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        p=root/"manifest.json"
        if p.exists():require(read(p)==manifest,"Run belongs to different kit, source fixture, endpoint, or prompt")
        else:
            require(create and all(a.name==".run.lock" for a in root.iterdir()),"Use a new or matching run directory")
            save(p,manifest)
        yield

def write_csv(path,fields,rows):
    buf=io.StringIO(newline="");w=csv.DictWriter(buf,fieldnames=fields,extrasaction="ignore");w.writeheader()
    w.writerows(rows);atomic(path,buf.getvalue().encode("utf-8-sig"))

def collect(root,dest):
    dest=dest.resolve();require(not dest.is_relative_to(root.resolve()),"Place return outside run directory")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent,delete=False) as t:tmp=Path(t.name)
    try:
        with ZipFile(tmp,"w",compression=ZIP_DEFLATED) as z:
            hashes={}
            for p in sorted(root.rglob("*")):
                rel=p.relative_to(root)
                require(not p.is_symlink(),"Unexpected evidence symlink")
                if not p.is_file() or any(n.startswith(".") for n in rel.parts):continue
                allowed=(rel.as_posix() in {"manifest.json","status.json","reviews.json"} or
                         rel.parts[0] in {"report","review_history"} or (len(rel.parts)>=3 and rel.parts[0]=="arms" and
                         rel.parts[1] in ARMS and rel.parts[2] in {"call_ledger.jsonl","wire","cases","service"}))
                if not allowed:continue
                raw=p.read_bytes();hashes[rel.as_posix()]=digest(raw);z.writestr(rel.as_posix(),raw)
            z.writestr("return_hashes.json",canonical(hashes))
        with ZipFile(tmp) as z:
            require(z.testzip() is None and set(z.namelist())==set(hashes)|{"return_hashes.json"} and
                    all(digest(z.read(n))==h for n,h in hashes.items()),"Return archive verification failed")
        os.replace(tmp,dest)
    finally:tmp.unlink(missing_ok=True)

