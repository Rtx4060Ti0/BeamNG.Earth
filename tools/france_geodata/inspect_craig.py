import json
from pathlib import Path
import sqlite3
import zipfile
import requests
import france_geodata as g

base='https://drive.opendata.craig.fr/public.php/webdav/'
root=g.DEFAULT_ROOT/'catalogue'/'CRAIG'
root.mkdir(parents=True,exist_ok=True)
resources={
 'pcrs_readme.md':'ortho/PCRS_5cm/Readme.md',
 'dallage_pcrs_opendata.gpkg.zip':'ortho/PCRS_5cm/dallage_pcrs_opendata.gpkg.zip',
 'TA_Saint-Etienne_2021_LiDAR_L93.gpkg':'altimetrie/2021_saint-etienne/01_TA/TA_Saint-Etienne_2021_LiDAR_L93.gpkg',
 'mesh3d_readme.txt':'3d/2021_aura_3d/03_Photomaillage/Mesh3D_2021_Lisez_Moi.txt'}
for name,source in resources.items():
    p=root/name
    if not p.exists():
        r=requests.get(base+source,auth=('opendata',''),timeout=90);r.raise_for_status();p.write_bytes(r.content)
        g.atomic_json(p.with_name(p.name+'.source.json'),{'url':r.url,'at':g.now(),'sha256':g.sha256(p),'license_page':'https://ids.craig.fr/home/services/opendata/'})
    if name.endswith(('.md','.txt')):print(json.dumps({'name':name,'text':p.read_bytes().decode('utf-8',errors='replace')},ensure_ascii=True))
    elif name.endswith('.zip'):
        with zipfile.ZipFile(p) as z:
            for item in z.infolist():
                path=g.safe_path(root,item.filename)
                if item.filename.lower().endswith('.gpkg') and not path.exists():
                    path.parent.mkdir(parents=True,exist_ok=True)
                    with z.open(item) as source, path.open('wb') as out:
                        import shutil
                        shutil.copyfileobj(source,out)
for p in root.rglob('*.gpkg'):
    db=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        layers=[dict(r) for r in db.execute('SELECT * FROM gpkg_geometry_columns')]
        tables=[]
        for layer in layers:
            name=layer['table_name']; quoted='"'+name.replace('"','""')+'"'
            rows=[{k:v for k,v in dict(r).items() if not isinstance(v,bytes)} for r in db.execute('SELECT * FROM '+quoted+' LIMIT 2')]
            tables.append({'layer':layer,'rows':rows,'columns':[r[1] for r in db.execute('PRAGMA table_info('+quoted+')')]})
        print(json.dumps({'path':str(p),'tables':tables},ensure_ascii=True,indent=2))
    finally:db.close()
