"""Bounded, read-only queries against published imagery/IGN GeoPackages."""
import csv
import json
from pathlib import Path
import sqlite3
import time
from pyproj import Transformer
from shapely import from_wkb
from shapely.geometry import Point, mapping
from shapely.ops import transform as transform_geom

def owned(root,path):
    p=Path(path).resolve()
    if not p.is_relative_to(Path(root).resolve()):raise ValueError('Source outside shared depot')
    return p

def gpkg_geometry(blob):
    if len(blob)<8 or blob[:2]!=b'GP' or blob[2]!=0:raise ValueError('Invalid GeoPackage header')
    flags=blob[3]
    if flags & 0x20:raise ValueError('Extended GeoPackage geometry unsupported')
    lengths={0:0,1:32,2:48,3:48,4:64}
    envelope=(flags>>1)&7
    if envelope not in lengths:raise ValueError('Invalid GeoPackage envelope')
    return from_wkb(blob[8+lengths[envelope]:])

def identifier(name):
    return '"'+name.replace('"','""')+'"'

def query_layer(path,table,x,y,radius,limit=40,candidate_limit=3000):
    """Use the producer's RTree; never silently scan the entire national DB."""
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    deadline=time.monotonic()+3
    db.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
    try:
        info=db.execute('SELECT column_name,srs_id FROM gpkg_geometry_columns WHERE table_name=?',(table,)).fetchone()
        if not info:raise ValueError('Missing GeoPackage geometry metadata')
        geom_column,crs=info
        schema=db.execute('PRAGMA table_info('+identifier(table)+')').fetchall()
        keys=[r['name'] for r in schema if r['pk']]
        if len(keys)!=1:raise ValueError('Expected single GeoPackage primary key')
        pk=keys[0];index='rtree_'+table+'_'+geom_column
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(index,)).fetchone():
            raise ValueError('Missing spatial index; full scan refused')
        to_source=Transformer.from_crs(2154,crs,always_xy=True).transform
        # Transform a densified square envelope rather than just its two corners.
        points=[to_source(x+dx*radius,y+dy*radius) for dx in (-1,0,1) for dy in (-1,0,1)]
        left,right=min(p[0] for p in points),max(p[0] for p in points)
        bottom,top=min(p[1] for p in points),max(p[1] for p in points)
        rows=db.execute('SELECT t.* FROM '+identifier(index)+' r JOIN '+identifier(table)+' t ON t.'+identifier(pk)+'=r.id WHERE r.maxx>=? AND r.minx<=? AND r.maxy>=? AND r.miny<=? LIMIT ?',
            (left,right,bottom,top,candidate_limit+1)).fetchall()
    finally:db.close()
    incomplete=len(rows)>candidate_limit
    to_xy=Transformer.from_crs(crs,2154,always_xy=True).transform
    to_ll=Transformer.from_crs(crs,4326,always_xy=True).transform
    selected=[];center=Point(x,y)
    for row in rows[:candidate_limit]:
        geom=gpkg_geometry(row[geom_column])
        if geom.is_empty:continue
        distance=transform_geom(to_xy,geom).distance(center)
        if distance>radius:continue
        properties={k:row[k] for k in row.keys() if k!=geom_column}
        selected.append((distance,str(row[pk]),geom,properties))
    selected.sort(key=lambda f:(f[0],f[1]))
    features=[{'id':pk,'layer':table,'distance_m':round(distance,3),'geometry':mapping(transform_geom(to_ll,geom)),
               'properties':props,'source_file':str(path),'kind':'documented'}
              for distance,pk,geom,props in selected[:limit]]
    return {'features':features,'matched_count':len(selected),'count_is_lower_bound':incomplete,
            'features_truncated':incomplete or len(selected)>limit,'source_file':str(path),'geometry_crs':'EPSG:4326'}

def national_topo(root,x,y,radius,limit):
    pointer=root/'runtime/national-topo.json'
    if not pointer.exists():return {'available':False,'reason':'national extraction not yet published'}
    reports=json.loads(pointer.read_text(encoding='utf-8'))
    wanted={'batiment','troncon_de_route','construction_lineaire','surface_hydrographique'}
    selected=[];counts={};errors=[];bounded=False;sources=[]
    for report in reports:
        for package in report['geopackages']:
            for geom in package['geometry_columns']:
                table=geom[0]
                if table not in wanted:continue
                path=owned(root,Path(report['directory'])/package['relative_path'])
                try:r=query_layer(path,table,x,y,radius,limit)
                except (ValueError,sqlite3.Error) as exc:
                    errors.append({'layer':table,'error':str(exc)});continue
                sources.append(str(path));selected.extend(r['features']);counts[table]=r['matched_count']
                bounded|=r['count_is_lower_bound']
    selected.sort(key=lambda f:(f['distance_m'],f['layer'],f['id']))
    for missing in sorted(wanted-set(counts)):
        if not any(e['layer']==missing for e in errors):errors.append({'layer':missing,'error':'layer absent from published national metadata'})
    return {'available':bool(sources),'sources':sources,'features':selected[:limit],'counts':counts,
        'feature_count':sum(counts.values()),'count_is_lower_bound':bounded,
        'features_truncated':bounded or sum(counts.values())>limit,'errors':errors,
        'provider':'IGN BD TOPO national archive','archive_editions':[r['archive_source'] for r in reports],'geometry_crs':'EPSG:4326'}

def land_cover(root,x,y,radius,limit=12):
    pointer=root/'reports/ocsge-extraction.json'
    if not pointer.exists():return {'available':False}
    reports=json.loads(pointer.read_text(encoding='utf-8'))
    features=[];counts={};truncated=False;errors=[]
    for report in reports:
        folder=owned(root,report['directory'])
        nomenclatures=list(folder.rglob('NomenclatureOCSGE.csv'))
        labels={}
        if nomenclatures:
            with nomenclatures[0].open(encoding='utf-8-sig',newline='') as f:
                labels={r['CODE']:r['LIBELLE'] for r in csv.DictReader(f,delimiter=';') if r.get('CODE')}
        for package in report['geopackages']:
            if Path(package['relative_path']).name!='OCCUPATION_SOL.gpkg':continue
            path=owned(root,folder/package['relative_path'])
            try:r=query_layer(path,'OCCUPATION_SOL',x,y,radius,limit,candidate_limit=1500)
            except (ValueError,sqlite3.Error) as exc:
                errors.append(str(exc));continue
            truncated|=r['features_truncated']
            for feat in r['features']:
                p=feat['properties'];code=p.get('code_cs');use=p.get('code_us')
                features.append({'id':p.get('id',feat['id']),'distance_m':feat['distance_m'],
                    'cover_code':code,'cover_label':labels.get(code,code),'use_code':use,'use_label':labels.get(use,use),
                    'year':p.get('millesime'),'kind':'documented classified land cover',
                    'source_file':str(path),'geometry':feat['geometry']})
            counts[str(path)]=r['matched_count']
    features.sort(key=lambda f:(f['distance_m'],f['id']))
    return {'available':bool(features),'provider':'IGN OCS GE','features':features[:limit],
        'counts_by_source':counts,'features_truncated':truncated or len(features)>limit,
        'geometry_crs':'EPSG:4326','errors':errors,
        'interpretation':'Land-cover/use polygons are not individual-object recognition. An unlabelled feature remains unknown.'}

def imagery(root,x,y):
    pointer=root/'runtime/imagery-current.json'
    if not pointer.exists():return {'available':False}
    p=json.loads(pointer.read_text(encoding='utf-8'))
    data=json.loads(owned(root,p['path']).read_text(encoding='utf-8'))
    candidates=[]
    for item in data['images']:
        l,b,r,t=item['bounds']
        if l<=x<r and b<=y<t:candidates.append(item)
    candidates.sort(key=lambda i:str(i['acquisition']),reverse=True)
    candidates.sort(key=lambda i:i['native_pixel_m'])
    return {'available':bool(candidates),'preferred':candidates[0] if candidates else None,
        'alternatives':candidates[1:],'revision':data['revision'],'coverage':'query point only',
        'selection':'finest native pixel first; acquisition date breaks ties',
        'game_texture_integration':'not yet enabled','pixel_size_is_not_elevation_accuracy':True}
