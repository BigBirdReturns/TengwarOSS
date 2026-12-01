"""Survey footprint metadata and explicit one-metre occupancy coverage."""
import hashlib,json,math
from pathlib import Path
import numpy as np


def footprint(meta):
    origin=meta["origin"]; pts=meta.get("planned_points")
    if not pts:
        source=Path(meta["trajectory_file"])
        if hashlib.sha256(source.read_bytes()).hexdigest()!=meta["trajectory_sha256"]:
            raise ValueError("Recorded trajectory hash mismatch")
        pts=json.loads(source.read_text()).get("planned_points")
    if not pts: raise ValueError("Survey needs its planned-point footprint")
    coords=np.array([[(lon-origin["lon"])*111320*math.cos(math.radians(origin["lat"])),
                      (lat-origin["lat"])*111320] for lat,lon in pts])
    lo=coords.min(0); hi=coords.max(0)
    if np.any(hi-lo<1): raise ValueError("Survey footprint must enclose an area")
    return {"bounds_enu_m":[lo.tolist(),hi.tolist()],"area_m2":float(np.prod(hi-lo)),
            "source":"bounding rectangle of recorded survey planned_points","planned_points":pts}


def coverage(points, roi):
    xy=np.asarray(points)[:,:2]; lo,hi=np.array(roi["bounds_enu_m"])
    n=np.maximum(1,np.ceil(hi-lo-1.e-6).astype(int))
    inside=(xy>=lo).all(1)&(xy<hi).all(1)
    cells=np.floor((xy[inside]-lo)/(hi-lo)*n).astype(int)
    count=len(np.unique(cells,axis=0)); total=int(np.prod(n))
    return round(100*count/total,2),inside,{"cell_grid":n.tolist(),"occupied_cells":count,"total_cells":total,
        "metric":"fraction of approximately one-metre footprint cells containing reconstructed surface vertices"}
