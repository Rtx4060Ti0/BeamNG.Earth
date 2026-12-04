"""Shared IGN source depot. Original files, resumable downloads, explicit provenance.

No changes to source PBFs, BeamNG caches, or Forge Neo databases. This program
downloads real source data; it does not assert game/collision validation.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import threading
import time
from urllib.parse import parse_qs, urlparse
import xml.etree.ElementTree as ET
import requests

DEFAULT_ROOT = Path(os.environ.get('FRANCE_GEODATA_ROOT',r'E:\AI\Geodata\France'))
ATOM = {'a': 'http://www.w3.org/2005/Atom'}
GPF = 'https://data.geopf.fr/annexes/ressources/xsd/gpf_dl.xsd'
API = 'https://data.geopf.fr'
VERSION = 1
_net_lock = threading.Lock()
_last_request = 0.0

def now():
    return datetime.now(timezone.utc).isoformat()

def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)

def safe_path(root, relative):
    p = (root / relative).resolve()
    if not p.is_relative_to(root.resolve()) or p == root.resolve():
        raise ValueError(f'Path outside depot: {relative}')
    return p

def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(4 * 1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def request(method, url, **kwargs):
    global _last_request
    u = urlparse(url)
    if u.scheme != 'https' or u.hostname not in ('data.geopf.fr','drive.opendata.craig.fr'):
        raise ValueError(f'Unapproved public data download host: {url}')
    if u.hostname=='drive.opendata.craig.fr':
        if not u.path.startswith('/public.php/webdav/'):
            raise ValueError('Only the documented public CRAIG WebDAV is enabled')
        kwargs['auth']=('opendata','')
    with _net_lock:
        time.sleep(max(0, .22 - (time.monotonic() - _last_request)))
        _last_request = time.monotonic()
    headers = {'User-Agent':'FranceGeodata-local/0.1', 'Accept-Encoding':'identity'}
    headers.update(kwargs.pop('headers', {}))
    r = requests.request(method, url, headers=headers, timeout=(15, 120), **kwargs)
    r.raise_for_status()
    return r

@contextmanager
def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'catalogue.sqlite3', timeout=60)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS assets (
      id TEXT PRIMARY KEY, dataset TEXT NOT NULL, url TEXT UNIQUE NOT NULL,
      relpath TEXT UNIQUE NOT NULL, size_expected INTEGER, status TEXT NOT NULL,
      bytes_done INTEGER DEFAULT 0, sha256 TEXT, metadata TEXT NOT NULL,
      error TEXT, updated_at TEXT NOT NULL, priority INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS regions(id TEXT PRIMARY KEY, metadata TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS external_sources(path TEXT PRIMARY KEY, metadata TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS asset_status ON assets(status, priority);
    ''')
    try:
        with db:
            yield db
    finally:
        db.close()

def update(root, key, **values):
    values['updated_at'] = now()
    with connect(root) as db:
        db.execute('UPDATE assets SET '+','.join(k+'=?' for k in values)+' WHERE id=?', [*values.values(),key])

def add_asset(root, dataset, url, relpath, metadata, size=None, priority=10):
    safe_path(root, relpath)
    key = hashlib.sha256(url.encode()).hexdigest()
    with connect(root) as db:
        db.execute('INSERT OR IGNORE INTO assets(id,dataset,url,relpath,size_expected,status,metadata,updated_at,priority) VALUES(?,?,?,?,?,?,?,?,?)',
                   (key,dataset,url,relpath,size,'queued',json.dumps(metadata,ensure_ascii=False),now(),priority))
    return key

def snapshot(root, url, params=None):
    r = request('GET', url, params=params)
    key = hashlib.sha256(r.url.encode()).hexdigest()
    folder = root / 'catalogue' / 'reponses_ign'
    folder.mkdir(parents=True,exist_ok=True)
    suffix = '.json' if r.headers.get('Content-Type','').find('json') >= 0 else '.xml'
    path = folder / (key+suffix)
    path.write_bytes(r.content)
    atomic_json(path.with_suffix(suffix+'.source.json'), {'url':r.url,'retrieved_at':now(),'sha256':sha256(path)})
    return r

def atom_entries(root, url, params=None):
    page=1
    while True:
        r=snapshot(root,url,{**(params or {}),'page':page,'limit':50})
        doc=ET.fromstring(r.content)
        yield from doc.findall('a:entry',ATOM)
        if page >= int(doc.get('{'+GPF+'}pagecount','1')):
            break
        page+=1

def plan_archive(root, resource, filters, include, dataset, priority):
    candidates=[]
    for entry in atom_entries(root, API+'/telechargement/resource/'+resource, filters):
        title=entry.findtext('a:title','',ATOM)
        if include(title):
            candidates.append((title[-10:],title,entry.findtext('a:id','',ATOM)))
    if not candidates:
        raise ValueError(f'No matching IGN edition: {resource} {filters}')
    edition,title,url=max(candidates)
    total=0
    for entry in atom_entries(root,url):
        for link in entry.findall('a:link',ATOM):
            if link.get('rel') not in ('section','enclosure','alternate'):
                continue
            file_url=link.get('href')
            if '/telechargement/download/' not in file_url:
                continue
            filename=Path(urlparse(file_url).path).name
            size=int(link.get('{'+GPF+'}length',link.get('length','0'))) or None
            add_asset(root,dataset,file_url,f'sources/IGN/{dataset}/{title}/{filename}',
                      {'provider':'IGN','edition':edition,'product':resource,'catalogue_url':url,
                       'license':'Licence Ouverte Etalab 2.0','kind':'documented','format':filters.get('format'),'scope':filters.get('zone')},size,priority)
            total+=size or 0
    return {'dataset':dataset,'edition':edition,'archive_bytes':total,'title':title}

def wfs(root, layer, bbox, name):
    features=[]
    start=0
    while True:
        r=snapshot(root,API+'/wfs/ows', {'service':'WFS','version':'2.0.0','request':'GetFeature',
            'typeNames':layer,'outputFormat':'application/json','srsName':'EPSG:2154',
            'bbox':','.join(map(str,bbox))+',EPSG:2154','count':1000,'startIndex':start})
        data=r.json()
        batch=data.get('features',[])
        features.extend(batch)
        matched=data.get('numberMatched')
        if not batch or (isinstance(matched,int) and len(features)>=matched) or (matched in (None,'unknown') and len(batch)<1000):
            break
        start+=len(batch)
        if start>100000:
            raise RuntimeError('Unexpected WFS size; spatial request needs review')
    data.update(features=features,numberReturned=len(features))
    path=root/'catalogue'/'zones'/name
    atomic_json(path,data)
    return data

def plan_region(root, name, lon, lat, radius=1000):
    from pyproj import Transformer
    x,y=Transformer.from_crs(4326,2154,always_xy=True).transform(lon,lat)
    bbox=(x-radius,y-radius,x+radius,y+radius)
    region={'name':name,'lon':lon,'lat':lat,'radius_m':radius,'bbox_lamb93':bbox,'created_at':now()}
    with connect(root) as db:
        db.execute('INSERT OR REPLACE INTO regions VALUES(?,?)',(name,json.dumps(region)))
    data=wfs(root,'IGNF_LIDAR-HD_METADONNEE:metadata',bbox,name+'-lidar.json')
    densities=[]
    for feature in data['features']:
        p=feature['properties']
        tile=p['coordonnees_nw']
        edition=p['date_edition'].removesuffix('Z')
        density=p['nombre_points']/1_000_000
        densities.append(density)
        # Source bounds are retained unchanged, including IGN's quarter-metre
        # offsets of raster derivatives. A request grid is not survey accuracy.
        meta={'provider':'IGN','kind':'measured','license':'Licence Ouverte Etalab 2.0',
              'zone':name,'tile':tile,'edition':edition,'crs':'EPSG:2154','vertical_crs':'IGN69',
              'density_points_m2':density,'density_method':'metadata point count / 1 km2, includes all returns',
              'footprint':feature['geometry'],'source_properties':p}
        for field,product in [('url_mnt','MNT'),('url_mns','MNS'),('url_mnh','MNH'),('url_npl','POINTS')]:
            url=p.get(field)
            if not url:
                continue
            filename=(parse_qs(urlparse(url).query).get('FILENAME') or [Path(urlparse(url).path).name])[0]
            details={**meta,'product':product}
            if product!='POINTS': details['grid_spacing_m']=.5
            add_asset(root,'LIDAR_HD_'+product,url,f'sources/IGN/LIDAR_HD/{edition}/{product}/{filename}',details,priority=10 if product!='POINTS' else 30)
    # These are complete per-layer WFS extracts, not the name-anchor-only PBF
    # index. Retain all returned original feature properties for consumers.
    for layer in ('BDTOPO_V3:batiment','BDTOPO_V3:troncon_de_route','BDTOPO_V3:construction_lineaire','BDTOPO_V3:surface_hydrographique'):
        try:
            obj=wfs(root,layer,bbox,name+'-'+layer.split(':')[1]+'.geojson')
            print(json.dumps({'zone':name,'layer':layer,'features':len(obj['features'])}),flush=True)
        except Exception as exc:
            atomic_json(root/'catalogue'/'zones'/(name+'-'+layer.split(':')[1]+'.error.json'),{'error':str(exc),'layer':layer,'at':now()})
    return {**region,'lidar_features':len(data['features']),'density_min':min(densities,default=None),'density_max':max(densities,default=None)}

def register_existing(root):
    paths=[Path(r'E:\AI\Apps\Forge Neo\extensions\forge-neo-local-recon\data\Maps\osm_latest\Pays\Europe\france-261012.osm.pbf'),
           Path(r'F:\BeamNG.drive\France-data\france-261012.sqlite')]
    with connect(root) as db:
        for p in paths:
            if p.is_file():
                s=p.stat()
                db.execute('INSERT OR REPLACE INTO external_sources VALUES(?,?)',(str(p),json.dumps({'bytes':s.st_size,'mtime_ns':s.st_mtime_ns,'access':'read_only_reference','provider':'OpenStreetMap','license':'ODbL','note':'No copy; route index is not a complete geometry or elevation database'})))

def plan(root):
    register_existing(root)
    summary={'created_at':now(),'national':[],'regions':[]}
    summary['national'].append(plan_archive(root,'BDTOPO',{'format':'GPKG','zone':'FRA'},lambda t:'TOUSTHEMES' in t,'BDTOPO',100))
    for name,lon,lat in [('beaulieu',4.41610,45.42812),('a7_laplaine',4.83305,45.47073)]:
        summary['regions'].append(plan_region(root,name,lon,lat))
    for dep in ('D042','D038'):
        summary['national'].append(plan_archive(root,'OCSGE',{'format':'GPKG','zone':dep},lambda t:'DIFF' not in t,'OCSGE',40))
    atomic_json(root/'PLAN_TELECHARGEMENTS.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))

def check_signature(path, dataset):
    with path.open('rb') as f:
        header=f.read(512)
    if path.name.endswith('.md5.part'):
        if not re.search(rb'[0-9a-fA-F]{32}',header):
            raise ValueError('Invalid provider MD5 sidecar')
        return
    if header.lstrip().startswith((b'<',b'{')):
        raise ValueError('Server returned text/XML/JSON instead of source file')
    if dataset.startswith('LIDAR_HD_'):
        if dataset.endswith('POINTS'):
            if header[:4]!=b'LASF': raise ValueError('Invalid LAS/LAZ header')
        elif header[:4] not in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'):
            raise ValueError('Invalid GeoTIFF header')
    elif path.name.endswith(('.7z.part','.7z.001.part')) and not header.startswith(b'7z\xbc\xaf\x27\x1c'):
        raise ValueError('Invalid 7z archive header')

def download_one(root, row, reserve_bytes):
    path=safe_path(root,row['relpath'])
    part=path.with_name(path.name+'.part')
    receipt=path.with_name(path.name+'.source.json')
    partial_receipt=path.with_name(path.name+'.part.source.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if receipt.exists():
            info=json.loads(receipt.read_text(encoding='utf-8'))
            if info['url']==row['url'] and info['bytes']==path.stat().st_size and sha256(path)==info['sha256']:
                update(root,row['id'],status='downloaded',bytes_done=info['bytes'],sha256=info['sha256'],error=None)
                return {'reused':row['relpath']}
        raise RuntimeError('Existing unverified target retained: '+str(path))
    for attempt in range(5):
        try:
            offset=part.stat().st_size if part.exists() else 0
            prev=json.loads(partial_receipt.read_text(encoding='utf-8')) if partial_receipt.exists() else {}
            if offset and prev.get('url')!=row['url']:
                raise RuntimeError('Partial source identity does not match; retained for inspection')
            headers={}
            if offset:
                headers['Range']=f'bytes={offset}-'
                validator=prev.get('etag') or prev.get('last_modified')
                if validator: headers['If-Range']=validator
            update(root,row['id'],status='downloading',bytes_done=offset,error=None)
            with request('GET',row['url'],headers=headers,stream=True) as r:
                if offset and r.status_code==206:
                    match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',r.headers.get('Content-Range',''))
                    if not match or int(match[1])!=offset:
                        raise ValueError('Incorrect range response; refusing to append')
                    expected=int(match[3])
                elif r.status_code==200:
                    # A changed object or a server without ranges starts afresh.
                    # The partial is not a published or user-supplied original.
                    offset=0
                    expected=int(r.headers.get('Content-Length','0')) or row['size_expected']
                else:
                    raise ValueError('Unexpected download status '+str(r.status_code))
                if row['size_expected'] and expected and row['size_expected']!=expected:
                    raise ValueError('Size differs from official catalogue')
                if shutil.disk_usage(root).free < reserve_bytes + (expected or 256*1024**2)-offset:
                    raise OSError('Free-space reserve reached; partial retained')
                info={'url':row['url'],'etag':r.headers.get('ETag'),'last_modified':r.headers.get('Last-Modified'),'expected_bytes':expected,'started_at':now()}
                atomic_json(partial_receipt,info)
                done=offset
                tick=time.monotonic()
                with part.open('ab' if offset else 'wb') as f:
                    for chunk in r.iter_content(2*1024**2):
                        if chunk:
                            f.write(chunk)
                            done+=len(chunk)
                        if time.monotonic()-tick>2:
                            if shutil.disk_usage(root).free<reserve_bytes:
                                raise OSError('Free-space reserve reached; partial retained')
                            update(root,row['id'],bytes_done=done,size_expected=expected)
                            tick=time.monotonic()
                    f.flush()
                    os.fsync(f.fileno())
            if expected and done!=expected:
                raise ValueError(f'Incomplete download: {done}/{expected}')
            check_signature(part,row['dataset'])
            digest=sha256(part)
            info.update(bytes=done,sha256=digest,completed_at=now(),validation='size, file signature, locally computed SHA-256; no provider hash supplied')
            os.replace(part,path)
            atomic_json(receipt,info)
            update(root,row['id'],status='downloaded',bytes_done=done,size_expected=done,sha256=digest,error=None)
            print(json.dumps({'downloaded':row['relpath'],'bytes':done}),flush=True)
            return info
        except Exception as exc:
            update(root,row['id'],status='retrying',error=str(exc),bytes_done=part.stat().st_size if part.exists() else 0)
            if isinstance(exc,(OSError,ValueError,RuntimeError)) and not isinstance(exc,requests.RequestException):
                raise
            if attempt==4: raise
            time.sleep(min(20,2**attempt))

@contextmanager
def worker_lock(root):
    root.mkdir(parents=True,exist_ok=True)
    f=(root/'download.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        f.close()

def status(root):
    with connect(root) as db:
        groups=[dict(x) for x in db.execute('SELECT dataset,status,count(*) AS files,sum(bytes_done) AS bytes_done,sum(size_expected) AS bytes_expected FROM assets GROUP BY dataset,status')]
        active=[dict(x) for x in db.execute("SELECT relpath,status,bytes_done,size_expected,error FROM assets WHERE status IN ('downloading','retrying','failed')")]
    return {'at':now(),'root':str(root),'groups':groups,'active':active,'free_bytes':shutil.disk_usage(root).free}

def download(root,workers=2,reserve_gib=150,dataset=None):
    with worker_lock(root):
        with connect(root) as db:
            sql="SELECT * FROM assets WHERE status!='downloaded'"
            params=[]
            if dataset: sql+=' AND dataset=?'; params.append(dataset)
            rows=[dict(x) for x in db.execute(sql+' ORDER BY priority,relpath',params)]
        failures=[]
        atomic_json(root/'download-session.json',{'pid':os.getpid(),'state':'running','started_at':now(),'files':len(rows)})
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures={pool.submit(download_one,root,row,int(reserve_gib*1024**3)):row for row in rows}
                for future in as_completed(futures):
                    row=futures[future]
                    try: future.result()
                    except Exception as exc:
                        update(root,row['id'],status='failed',error=str(exc))
                        failures.append({'file':row['relpath'],'error':str(exc)})
                        print(json.dumps({'failed':row['relpath'],'error':str(exc)}),flush=True)
                    atomic_json(root/'ETAT_TELECHARGEMENTS.json',status(root))
        finally:
            atomic_json(root/'download-session.json',{'pid':os.getpid(),'state':'failed' if failures else 'finished','ended_at':now(),'failures':failures})
        if failures: raise SystemExit(2)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=DEFAULT_ROOT)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('plan')
    sub.add_parser('status')
    region=sub.add_parser('region')
    region.add_argument('name'); region.add_argument('lon',type=float);region.add_argument('lat',type=float);region.add_argument('--radius',type=float,default=1000)
    dl=sub.add_parser('download')
    dl.add_argument('--workers',type=int,choices=(1,2),default=2)
    dl.add_argument('--reserve-gib',type=float,default=150)
    dl.add_argument('--dataset')
    args=parser.parse_args()
    if args.command=='plan': plan(args.root)
    elif args.command=='region': print(json.dumps(plan_region(args.root,args.name,args.lon,args.lat,args.radius),indent=2))
    elif args.command=='status': print(json.dumps(status(args.root),indent=2))
    else: download(args.root,args.workers,args.reserve_gib,args.dataset)

if __name__=='__main__':
    main()
