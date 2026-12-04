"""Read an immutable shared MNT snapshot. No network, writes or game dependencies."""
from collections import OrderedDict
import json
from pathlib import Path
import threading
import numpy as np
from pyproj import Transformer

class Terrain:
    def __init__(self, manifest, max_open=8):
        self.manifest=Path(manifest)
        self.info=json.loads(self.manifest.read_text(encoding='utf-8'))
        if self.info['crs']!='EPSG:2154' or self.info['product']!='MNT':
            raise ValueError('Ground must use a Lambert-93 MNT, never a surface or height model')
        self.root=self.manifest.parent
        self.tiles=sorted(self.info['tiles'],key=lambda t:(t['resolution_m'],-int(t['edition'].replace('-',''))))
        self.project=Transformer.from_crs(4326,2154,always_xy=True)
        self.cache=OrderedDict()
        self.lock=threading.RLock()
        self.max_open=max_open
        self.revision=self.info['revision']

    def _array(self,tile):
        name=tile['array']
        if name in self.cache:
            self.cache.move_to_end(name)
            return self.cache[name]
        path=(self.root/name).resolve()
        if not path.is_relative_to(self.root.resolve()): raise ValueError('Invalid array path')
        a=np.load(path,mmap_mode='r',allow_pickle=False)
        if a.shape!=(tile['height'],tile['width']) or a.dtype!=np.float32:
            raise ValueError('Terrain cache shape/type does not match manifest')
        self.cache[name]=a
        if len(self.cache)>self.max_open:self.cache.popitem(last=False)
        return a

    def _nodes(self,x,y,resolution,tiles):
        out=np.full(x.shape,np.nan)
        for tile in tiles:
            col=(x-tile['first_x'])/resolution
            row=(tile['first_y']-y)/resolution
            m=(~np.isfinite(out))&(col>=-1e-5)&(row>=-1e-5)&(col<tile['width']-.5)&(row<tile['height']-.5)
            if not m.any():continue
            ci=np.rint(col[m]).astype(np.int64); ri=np.rint(row[m]).astype(np.int64)
            # Only exact grid nodes. Different grid phases must not be silently mixed.
            if np.max(np.abs(ci-col[m]))>1e-4 or np.max(np.abs(ri-row[m]))>1e-4:
                continue
            out[m]=self._array(tile)[ri,ci]
        return out

    def sample_xy(self,x,y):
        x,y=np.broadcast_arrays(np.asarray(x,dtype=float),np.asarray(y,dtype=float))
        shape=x.shape;x=x.ravel();y=y.ravel()
        result=np.full(x.shape,np.nan)
        groups={}
        for t in self.tiles:
            r=t['resolution_m']
            key=(r,round(t['first_x']%r,6),round(t['first_y']%r,6))
            groups.setdefault(key,[]).append(t)
        with self.lock:
            for start in range(0,len(x),65536):
                stop=min(start+65536,len(x));xx=x[start:stop];yy=y[start:stop]
                local=np.full(xx.shape,np.nan)
                for (r,phase_x,phase_y),tiles in groups.items():
                    x0=np.floor((xx-phase_x)/r)*r+phase_x
                    y0=np.floor((yy-phase_y)/r)*r+phase_y
                    u=(xx-x0)/r;v=(yy-y0)/r
                    weights=[(1-u)*(1-v),u*(1-v),(1-u)*v,u*v]
                    nodes=[self._nodes(x0,y0,r,tiles),self._nodes(x0+r,y0,r,tiles),
                           self._nodes(x0,y0+r,r,tiles),self._nodes(x0+r,y0+r,r,tiles)]
                    ok=~np.isfinite(local)
                    combined=np.zeros(xx.shape)
                    for w,a in zip(weights,nodes):
                        ok&=(w<1e-10)|np.isfinite(a)
                        combined+=w*np.nan_to_num(a,nan=0)
                    local[ok]=combined[ok]
                result[start:stop]=local
        return result.reshape(shape)

    def sample(self,lat,lon):
        x,y=self.project.transform(lon,lat)
        return self.sample_xy(x,y)
