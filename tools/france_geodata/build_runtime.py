"""Publish checked MNT arrays and spatial feature indexes for both consumers."""
import hashlib
import json
from pathlib import Path
import sqlite3
import os
import numpy as np
import rasterio
from shapely.geometry import shape, mapping
from shapely.ops import transform as transform_geom
from pyproj import Transformer
import france_geodata as g

def build_terrain(root):
    out=root/'runtime'/'terrain';out.mkdir(parents=True,exist_ok=True)
    with g.connect(root) as db:
        rows=[dict(x) for x in db.execute("SELECT * FROM assets WHERE dataset='LIDAR_HD_MNT' AND status='downloaded'")]
    tiles=[];checks=[]
    for row in rows:
        p=g.safe_path(root,row['relpath']);meta=json.loads(row['metadata'])
        if g.sha256(p)!=row['sha256']:raise ValueError('Source file changed: '+str(p))
        array_name=row['sha256']+'.npy'
        with rasterio.open(p) as src:
            t=src.transform
            if src.count!=1 or src.dtypes[0]!='float32' or abs(t.a-.5)>1e-8 or abs(t.e+.5)>1e-8 or t.b!=0 or t.d!=0:
                raise ValueError('Unexpected native IGN MNT grid: '+str(p))
            # IGN WMS exports currently have an unnamed datum in their GeoTIFF
            # WKT. Keep it in the audit and use the explicitly requested EPSG:2154
            # only after checking Lambert projection parameters and raster extent.
            proj=src.crs.to_dict()
            expected={'lat_0':46.5,'lon_0':3,'lat_1':49,'lat_2':44,'x_0':700000,'y_0':6600000}
            if proj.get('proj')!='lcc' or any(abs(float(proj.get(k,1e10))-v)>1e-7 for k,v in expected.items()):
                raise ValueError('MNT projection mismatch')
            from urllib.parse import urlparse,parse_qs
            bounds=[float(x) for x in parse_qs(urlparse(row['url']).query)['BBOX'][0].split(',')]
            if not np.allclose(list(src.bounds),bounds,atol=1e-6,rtol=0):raise ValueError('MNT extent mismatch')
            a=src.read(1,masked=True).filled(np.nan)
            if not np.isfinite(a).any():raise ValueError('MNT contains no valid heights')
            if np.nanmin(a)<-500 or np.nanmax(a)>9000:raise ValueError('Implausible French ground elevation')
            if not (out/array_name).exists():
                with (out/(array_name+'.tmp')).open('wb') as f:np.save(f,a,allow_pickle=False)
                os.replace(out/(array_name+'.tmp'),out/array_name)
            tiles.append({'array':array_name,'width':src.width,'height':src.height,'first_x':t.c+t.a/2,
                'first_y':t.f+t.e/2,'resolution_m':t.a,'edition':meta['edition'],'source':row['relpath'],
                'source_sha256':row['sha256'],'source_url':row['url'],'vertical_crs':'IGN69'})
            checks.append({'file':row['relpath'],'min_m':float(np.nanmin(a)),'max_m':float(np.nanmax(a)),
                'valid_pixels':int(np.isfinite(a).sum()),'total_pixels':a.size,'original_wkt':str(src.crs),
                'crs_authority':'official IGN WMS request EPSG:2154; numeric projection and footprint checked'})
    if not tiles:raise ValueError('No verified MNT downloaded yet')
    tiles.sort(key=lambda t:t['array'])
    revision=hashlib.sha256(json.dumps(tiles,sort_keys=True).encode()).hexdigest()
    manifest={'version':1,'product':'MNT','crs':'EPSG:2154','vertical_crs':'IGN69','revision':revision,'tiles':tiles}
    path=out/(revision+'.json')
    g.atomic_json(path,manifest)
    g.atomic_json(root/'runtime'/'current.json',{'terrain_manifest':str(path),'revision':revision,'published_at':g.now()})
    g.atomic_json(root/'reports'/'mnt-validation.json',{'at':g.now(),'tiles':checks,'revision':revision})
    return {'manifest':str(path),'tiles':len(tiles),'revision':revision}

def build_features(root):
    out=root/'runtime';out.mkdir(exist_ok=True)
    with g.connect(root) as catalogue:
        regions=[json.loads(r[0]) for r in catalogue.execute('SELECT metadata FROM regions')]
    files=list((root/'catalogue'/'zones').glob('*.geojson'))
    usable=[p for p in files if 'orthophoto' not in p.name]
    revision=hashlib.sha256(''.join(sorted(g.sha256(p) for p in usable)).encode()).hexdigest()
    target=out/('features-'+revision+'.sqlite3')
    if target.exists():
        with sqlite3.connect(target.resolve().as_uri()+'?mode=ro',uri=True) as db:
            counts=dict(db.execute('SELECT layer,COUNT(*) FROM features GROUP BY layer').fetchall())
        g.atomic_json(out/'features-current.json',{'path':str(target),'revision':revision,'counts':counts,'crs':'EPSG:4326','coverage_regions':regions,'at':g.now()})
        return {'path':str(target),'reused':True}
    tmp=target.with_suffix('.partial')
    if tmp.exists():raise RuntimeError('Previous feature build retained; inspect '+str(tmp))
    db=sqlite3.connect(tmp)
    db.executescript('''CREATE TABLE features(id INTEGER PRIMARY KEY, source_id TEXT, layer TEXT, geometry TEXT, properties TEXT, source_file TEXT, UNIQUE(source_id,layer));
        CREATE VIRTUAL TABLE bounds USING rtree(id,min_lon,max_lon,min_lat,max_lat);''')
    transform=Transformer.from_crs(2154,4326,always_xy=True).transform
    counts={}
    try:
        for p in usable:
            data=json.loads(p.read_text(encoding='utf-8'))
            layer=p.stem.split('-',1)[1]
            for f in data['features']:
                geom=transform_geom(transform,shape(f['geometry']))
                if geom.is_empty:continue
                cursor=db.execute('INSERT OR IGNORE INTO features(source_id,layer,geometry,properties,source_file) VALUES(?,?,?,?,?)',
                    (f['id'],layer,json.dumps(mapping(geom)),json.dumps(f['properties'],ensure_ascii=False),str(p)))
                if not cursor.rowcount:continue
                left,bottom,right,top=geom.bounds
                db.execute('INSERT INTO bounds VALUES(?,?,?,?,?)',(cursor.lastrowid,left,right,bottom,top))
                counts[layer]=counts.get(layer,0)+1
        db.commit()
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Feature index failed integrity check')
    finally:db.close()
    os.replace(tmp,target)
    g.atomic_json(out/'features-current.json',{'path':str(target),'revision':revision,'counts':counts,'crs':'EPSG:4326','coverage_regions':regions,'coverage':'two requested test areas; original full feature geometries retained','at':g.now()})
    return {'path':str(target),'counts':counts}

if __name__=='__main__':
    print(json.dumps({'terrain':build_terrain(g.DEFAULT_ROOT),'features':build_features(g.DEFAULT_ROOT)},indent=2))
