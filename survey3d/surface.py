"""Robust surface construction from dense image stereo observations."""
import numpy as np
from scipy.spatial import Delaunay


def build_surface(dense, colors, pair_ids, cell=.45):
    ij=np.floor(dense[:,:2]/cell).astype(int)
    keys,inv=np.unique(ij,axis=0,return_inverse=True)
    order=np.argsort(inv); cuts=np.r_[0,np.cumsum(np.bincount(inv))]
    surface=[]; surf_color=[]; support=[]
    for k,key in enumerate(keys):
        ix=order[cuts[k]:cuts[k+1]]
        if len(ix)<4 or len(np.unique(pair_ids[ix]))<2: continue
        zz=dense[ix,2]; med=float(np.median(zz)); keep=ix[np.abs(zz-med)<.55]
        n_pairs=len(np.unique(pair_ids[keep]))
        # The claim applies to retained observations, after the height filter.
        if len(keep)<3 or n_pairs<2: continue
        surface.append(np.median(dense[keep],axis=0))
        surf_color.append(np.median(colors[keep],axis=0).astype(int))
        support.append(n_pairs)
    surface=np.array(surface); surf_color=np.array(surf_color); support=np.array(support,dtype=int)
    if len(surface)<1000: raise RuntimeError("Surface insufficient for mapped reconstruction")
    tri=Delaunay(surface[:,:2]).simplices; xy=surface[tri,:2]
    longest=np.max(np.linalg.norm(xy-np.roll(xy,1,axis=1),axis=2),axis=1)
    tri=tri[longest<cell*4]
    if len(tri)<1500: raise RuntimeError("Surface triangles insufficient")
    return surface,surf_color,tri,support
