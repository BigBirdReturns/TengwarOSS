"""Run the synthetic camera -> image geometry -> independent evaluation path."""
import argparse, os, subprocess, sys
from pathlib import Path

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--trajectory",required=True); p.add_argument("--out",required=True)
    p.add_argument("--threads",type=int,default=4); p.add_argument("--spacing",type=float,default=6)
    a=p.parse_args(); here=Path(__file__).parent; out=Path(a.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit("Choose a new empty result directory; completed and interrupted outputs retain their identities.")
    env=os.environ.copy(); env["OMP_NUM_THREADS"]=str(a.threads); env["OPENBLAS_NUM_THREADS"]=str(a.threads)
    steps=[["render_site.py","--trajectory",a.trajectory,"--out",str(out),"--spacing",str(a.spacing)],
           ["reconstruct.py","--out",str(out),"--threads",str(a.threads)],
           ["evaluate.py","--out",str(out)]]
    for step in steps:
        print("STAGE",step[0],flush=True)
        subprocess.run([sys.executable,"-u",str(here/step[0]),*step[1:]],env=env,check=True)
    print("COMPLETE",out/"manifest.json",flush=True)
