"""Select public native PCRS tiles by exact footprint, never by town name alone."""
import json
from pathlib import Path
import sqlite3
from urllib.parse import quote
from shapely import from_wkb
from shapely.geometry import box
import france_geodata as g

def geometry(blob):
    code=(blob[3]>>1)&7
    return from_wkb(blob[8+{0:0,1:32,2:48,3:48,4:64}[code]:])

def select(path,table,pk,zone):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    left,bottom,right,top=zone['bbox_lamb93']
    try:
        rows=db.execute(f'SELECT t.* FROM "{table}" t JOIN "rtree_{table}_geom" r ON t."{pk}"=r.id WHERE r.maxx>? AND r.minx<? AND r.maxy>? AND r.miny<?',(left,right,bottom,top)).fetchall()
        return [dict(r) for r in rows if geometry(r['geom']).intersection(box(left,bottom,right,top)).area>0]
    finally:db.close()

def main():
    root=g.DEFAULT_ROOT
    plan=json.loads((root/'PLAN_TELECHARGEMENTS.json').read_text(encoding='utf-8'))
    report=[]
    for zone in plan['regions']:
        rows=select(root/'catalogue/CRAIG/dallage_pcrs_opendata.gpkg','dallage_pcrs_opendata','fid',zone)
        selected={}
        for r in rows:
            label=r['label']
            if label not in selected or r['date_pva']>selected[label]['date_pva']:selected[label]=r
        for r in selected.values():
            url='https://drive.opendata.craig.fr/public.php/webdav/ortho/PCRS_5cm/'+quote(r['location'],safe='/')
            g.add_asset(root,'CRAIG_PCRS_5CM',url,'sources/CRAIG/PCRS_5CM/'+r['location'],
                {'provider':'CRAIG and PCRS partners','kind':'measured','license':'Licence Ouverte Etalab 2.0',
                 'license_url':'https://ids.craig.fr/home/services/opendata/','source_index':'catalogue/CRAIG/dallage_pcrs_opendata.gpkg',
                 'date_acquisition':r['date_pva'],'campaign':r['campagne'],'zone':zone['name'],
                 'grid_spacing_m':.05,'crs':'EPSG:2154','bounds':list(geometry(r['geom']).bounds)},priority=5)
        lidar=select(root/'catalogue/CRAIG/TA_Saint-Etienne_2021_LiDAR_L93.gpkg','Semis_brut','id',zone)
        entry={'zone':zone['name'],'pcrs_5cm_tiles':len(selected),'flight_dates':sorted(set(r['date_pva'] for r in selected.values())),
               'campaigns':sorted(set(r['campagne'] for r in selected.values())),
               'saint_etienne_experimental_lidar_tiles':[r['dalle'] for r in lidar],
               'policy':'Finest native source available within actual footprint; retain acquisition dates and coarser recent references.'}
        report.append(entry);print(json.dumps(entry),flush=True)
    g.atomic_json(root/'reports'/'finer-source-selection.json',report)

if __name__=='__main__':main()
