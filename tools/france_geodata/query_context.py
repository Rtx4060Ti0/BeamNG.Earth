"""Read-only bounded IGN context for Forge Neo and audit tools."""
import argparse
import json
import math
import os
from pathlib import Path
import sqlite3
import numpy as np
from pyproj import Transformer
from shapely.geometry import shape, Point
from shapely.ops import transform as transform_geom
from shared_terrain import Terrain
from source_context import national_topo, land_cover, imagery

DEFAULT_ROOT=Path(os.environ.get('FRANCE_GEODATA_ROOT',r'E:\AI\Geodata\France'))

def query(lon,lat,radius=500,limit=40,root=DEFAULT_ROOT):
    if not all(map(math.isfinite,(lon,lat,radius))) or not -180<=lon<=180 or not -90<=lat<=90 or not 1<=radius<=5000:
        raise ValueError('Invalid coordinates or radius (1..5000 m)')
    result={'provider':'IGN','read_only':True,'root':str(root),'coordinates':{'lon':lon,'lat':lat},'radius_m':radius,
        'classification_policy':'Cross-check documented footprints, classified LiDAR and imagery; an unlabelled object is unknown, not automatically a rock or house.',
        'game_validation':'not_run'}
    current=root/'runtime'/'current.json'
    if current.exists():
        manifest=json.loads(current.read_text(encoding='utf-8'))
        elevation=float(Terrain(manifest['terrain_manifest']).sample(lat,lon))
        result['ground']={'available':math.isfinite(elevation),'elevation_m':elevation if math.isfinite(elevation) else None,
            'vertical_crs':'IGN69','kind':'derived from classified LiDAR MNT; bilinear interpolation','source_grid_m':.5,'revision':manifest['revision']}
    fcurrent=root/'runtime'/'features-current.json'
    if fcurrent.exists():
        info=json.loads(fcurrent.read_text(encoding='utf-8'))
        path=Path(info['path'])
        if not path.resolve().is_relative_to(root.resolve()):raise ValueError('Invalid feature index path')
        to_xy=Transformer.from_crs(4326,2154,always_xy=True).transform
        to_ll=Transformer.from_crs(2154,4326,always_xy=True).transform
        x,y=to_xy(lon,lat)
        corners=[to_ll(x+dx,y+dy) for dx in (-radius,radius) for dy in (-radius,radius)]
        bounds=(min(c[0] for c in corners),max(c[0] for c in corners),min(c[1] for c in corners),max(c[1] for c in corners))
        db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:
            rows=db.execute('SELECT f.* FROM features f JOIN bounds b ON f.id=b.id WHERE b.max_lon>=? AND b.min_lon<=? AND b.max_lat>=? AND b.min_lat<=?',bounds).fetchall()
        finally:db.close()
        selected=[];counts={}
        for r in rows:
            geometry=json.loads(r['geometry'])
            distance=transform_geom(to_xy,shape(geometry)).distance(Point(x,y))
            if distance>radius:continue
            counts[r['layer']]=counts.get(r['layer'],0)+1
            selected.append({'id':r['source_id'],'layer':r['layer'],'distance_m':round(distance,3),
                'geometry':geometry,'properties':json.loads(r['properties']),'kind':'documented','source_file':r['source_file']})
        selected.sort(key=lambda f:(f['distance_m'],f['id']))
        result.update(feature_count=len(selected),counts=counts,features=selected[:limit],features_truncated=len(selected)>limit,
            geometry_crs='EPSG:4326',revision=info['revision'])
        # Published coverage avoids opening the downloader's live WAL database.
        regions=info.get('coverage_regions',[])
        if not regions and (root/'PLAN_TELECHARGEMENTS.json').exists():
            regions=json.loads((root/'PLAN_TELECHARGEMENTS.json').read_text(encoding='utf-8')).get('regions',[])
        result['vector_coverage_complete']=any(x-radius>=r['bbox_lamb93'][0] and x+radius<=r['bbox_lamb93'][2] and y-radius>=r['bbox_lamb93'][1] and y+radius<=r['bbox_lamb93'][3] for r in regions)
    x,y=Transformer.from_crs(4326,2154,always_xy=True).transform(lon,lat)
    if not result.get('vector_coverage_complete'):
        national=national_topo(root,x,y,radius,limit)
        result['national_topo']={k:v for k,v in national.items() if k!='features'}
        if national['available']:
            result.update({k:national[k] for k in ('features','counts','feature_count','features_truncated','geometry_crs')})
            result['vector_source']='national BD TOPO archive'
            result['vector_coverage_complete']=not national['count_is_lower_bound'] and not national['errors']
    result['land_cover']=land_cover(root,x,y,radius)
    result['imagery']=imagery(root,x,y)
    result['available']=bool(result.get('ground',{}).get('available') or result.get('feature_count') or result['land_cover']['available'] or result['imagery']['available'])
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lon',type=float,required=True);p.add_argument('--lat',type=float,required=True)
    p.add_argument('--radius',type=float,default=500);p.add_argument('--limit',type=int,default=40)
    p.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    args=p.parse_args()
    print(json.dumps(query(args.lon,args.lat,args.radius,max(0,min(args.limit,200)),args.root),ensure_ascii=True,allow_nan=False))
