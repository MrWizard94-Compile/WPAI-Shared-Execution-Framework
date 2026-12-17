"""Build deterministic Linux add-on over the exact S3f1 candidate distribution."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import argparse
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT=Path(__file__).resolve().parent
BASE=ROOT.parents[1]/"outputs"/"wpai-exec-s3f1.zip"
BASE_SHA="aa5be0cddd58d04bfabb60b15f0f1283d5f734b139e19306a028b07e5a5511d8"
EXTRA=("linux_job.py","linux_lifecycle.py","linux_reviewed.py","readonly_gate.c","LINUX-ADDON.md")


def archive():
    raw=BASE.read_bytes()
    if sha256(raw).hexdigest()!=BASE_SHA:
        raise ValueError("S3f1 base archive digest mismatch")
    with ZipFile(BytesIO(raw)) as z:
        members={name.removeprefix("wpai-exec/"):z.read(name) for name in z.namelist()}
    manifest=members.pop("MANIFEST.sha256")
    expected="".join(f"{sha256(data).hexdigest()}  {name}\n" for name,data in sorted(members.items())).encode("ascii")
    if manifest!=expected:
        raise ValueError("S3f1 base manifest mismatch")
    for name in EXTRA:
        if name in members:
            raise ValueError("base member collision")
        members[name]=(ROOT/name).read_bytes()
    members["MANIFEST.sha256"]="".join(f"{sha256(data).hexdigest()}  {name}\n" for name,data in sorted(members.items())).encode("ascii")
    out=BytesIO()
    with ZipFile(out,"w",compression=ZIP_STORED) as z:
        for name,data in sorted(members.items()):
            info=ZipInfo("wpai-exec/"+name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    return out.getvalue()


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    data=archive()
    if data!=archive():
        raise ValueError("nonreproducible archive")
    args.output.write_bytes(data)
    print(sha256(data).hexdigest())
