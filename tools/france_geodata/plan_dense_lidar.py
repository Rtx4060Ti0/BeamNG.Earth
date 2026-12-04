"""Compare source headers before queuing the denser local Saint-Etienne survey."""
import json
from pathlib import Path
import struct
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import requests
import france_geodata as g
from plan_craig import select,geometry

root=g.DEFAULT_ROOT
plan=json.loads((root/'PLAN_TELECHARGEMENTS.json').read_text(encoding='utf-8'))
zone=next(z for z in plan['regions'] if z['name']=='beaulieu')
tiles=select(root/'catalogue/CRAIG/TA_Saint-Etienne_2021_LiDAR_L93.gpkg','Semis_brut','id',zone)
listing_path=root/'catalogue/CRAIG/craig_stetienne_laz.xml'
if not listing_path.exists():
    response=g.request('PROPFIND','https://drive.opendata.craig.fr/public.php/webdav/altimetrie/2021_saint-etienne/02_Semis_brut/',headers={'Depth':'1'})
    ET.fromstring(response.content)
    listing_path.parent.mkdir(parents=True,exist_ok=True)
    temporary=listing_path.with_suffix('.xml.part');temporary.write_bytes(response.content);temporary.replace(listing_path)
    g.atomic_json(listing_path.with_suffix('.xml.source.json'),{'url':response.url,'at':g.now(),'sha256':g.sha256(listing_path)})
listing=ET.parse(listing_path).getroot()
n={'d':'DAV:'}
sizes={Path(unquote(e.findtext('d:href',namespaces=n))).name:int(e.findtext('.//d:getcontentlength','0',n)) for e in listing.findall('d:response',n)}
reports=[]
for tile in tiles:
    filename=tile['dalle']+tile['format']
    url='https://drive.opendata.craig.fr/public.php/webdav/altimetrie/2021_saint-etienne/02_Semis_brut/'+filename
    with requests.get(url,auth=('opendata',''),headers={'Range':'bytes=0-65535'},stream=True,timeout=45) as r:
        r.raise_for_status();header=r.raw.read(65536)
    if header[:4]!=b'LASF':raise ValueError('Not a LAS file')
    count=struct.unpack_from('<Q',header,247)[0] if header[25]>=4 else struct.unpack_from('<I',header,107)[0]
    extent=geometry(tile['geom']);density=count/extent.area
    meta={'provider':'CRAIG','product':'LiDAR Saint-Etienne 2021','kind':'measured','edition':'2021',
        'license':'Licence Ouverte Etalab 2.0','license_url':'https://ids.craig.fr/home/services/opendata/',
        'zone':'beaulieu','bounds':list(extent.bounds),'crs':'EPSG:2154','density_points_m2':density,
        'points':count,'point_format':header[104]&63,'classification':'not yet validated; never automatically used as ground',
        'density_method':'LAS header count / indexed tile area; spatial density can vary',
        'selection_note':'Denser local reference retained beside classified IGN HD; no claim that density alone improves absolute positional accuracy'}
    g.add_asset(root,'CRAIG_LIDAR_2021',url,'sources/CRAIG/LIDAR_SAINT_ETIENNE_2021/'+filename,meta,sizes[filename],priority=15)
    reports.append(meta)
g.atomic_json(root/'reports/dense-lidar-comparison.json',reports)
print(json.dumps({'tiles':len(reports),'bytes':sum(sizes[t['dalle']+t['format']] for t in tiles),
    'density_min':min(r['density_points_m2'] for r in reports),'density_max':max(r['density_points_m2'] for r in reports)},indent=2))
